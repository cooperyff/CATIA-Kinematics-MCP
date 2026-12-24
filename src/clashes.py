"""Native DMU pair checks, plus independent SPA measurements in product context."""
from __future__ import annotations

from contextlib import contextmanager, ExitStack
from itertools import product
import math
import pywintypes

import b32_native as n

# B32 / V5Automation.chm / SpaceAnalysisInterfaces
CODES = {0: 'clash', 1: 'contact', 2: 'clearance'}
INSIDE_ONE = 1
CONTACT = 0
CLEARANCE = 1
RANK = {'clear':0,'clearance':1,'contact':2,'unresolved':3,'clash':4}
GAP_EPS = 1e-6


def classify(native_codes, gap, threshold):
    """Keep the native result even when the independent B-rep distance disagrees."""
    if not math.isfinite(gap) or gap < 0:
        raise ValueError('Invalid SPA distance')
    if not math.isfinite(threshold) or not 0 <= threshold <= 10000:
        raise ValueError('Bad clearance threshold')
    if any(k not in CODES for k in native_codes):
        raise ValueError('Unknown conflict type')
    if 0 in native_codes:
        return 'clash'
    if 1 in native_codes:
        return 'contact'
    if gap <= GAP_EPS:
        return 'unresolved'
    if 2 in native_codes or gap < threshold:
        return 'clearance'
    return 'clear'


def solids(component):
    p = component.document.Part
    bodies = p.Bodies
    result=[]
    for i in range(1,int(bodies.Count)+1):
        body=bodies.Item(i)
        if not body.InBooleanOperation and body.Shapes.Count:
            result.append(p.CreateReferenceFromObject(body))
    if not result:
        raise ValueError(f'{component.path} has no supported solid body. No clear result issued.')
    return result


def gap_mm(spa, a, b, pairs):
    distances=[]
    for ref1,ref2 in pairs:
        measurable = spa.GetMeasurableInContext(ref1,a.instance)
        v = float(measurable.GetMinimumDistanceInContext(ref2,b.instance))
        if not math.isfinite(v) or v<0:
            raise ValueError('Invalid SPA body-to-body distance')
        distances.append(v)
    return min(distances)


def conflict_row(c):
    code=int(c.Type)
    val=float(c.Value)
    if not math.isfinite(val):
        raise ValueError('Non-finite conflict value')
    item=dict(type=CODES[code],first=c.FirstProduct.Name,second=c.SecondProduct.Name,
              raw_value_mm=val)
    # B32 may return two (0,0,0) points for contact. Suppress such placeholders.
    if code!=1:
        try:
            points=[n.output(c,'GetFirstPointCoordinates',3),n.output(c,'GetSecondPointCoordinates',3)]
            if any(v for p in points for v in p):
                item['native_points_mm']=points
        except pywintypes.com_error:
            pass
    return item


class Pair:
    def __init__(self,app,doc,a,b,clearance):
        if a.path==b.path or '/' in a.path or '/' in b.path:
            raise ValueError('Choose two different leaf instances of the prepared study')
        if not math.isfinite(clearance) or not 0 <= clearance <= 10000:
            raise ValueError('Clearance out of range')
        self.app,self.doc,self.a,self.b,self.clearance=app,doc,a,b,clearance
        self.spa=doc.GetWorkbench('SPAWorkbench')
        left,right=solids(a),solids(b)
        if len(left)*len(right)>256:
            raise ValueError('Use a smaller selection for SPA distance checks')
        self.bodies=list(product(left,right))
        self.group=doc.Product.GetTechnologicalObject('Clashes')
        self.obj=None

    def _remove(self):
        if self.obj is None:
            return
        # Only remove our own temporary clash; never remove by "last item".
        for i in range(int(self.group.Count),0,-1):
            if self.group.Item(i)._oleobj_==self.obj._oleobj_:
                self.group.Remove(i)
                self.obj=None
                return
        raise RuntimeError('Temporary clash identity changed. Study left open.')

    def __enter__(self):
        n.same_doc(self.app,self.doc)
        s=self.doc.Selection
        if s.Count2:
            raise RuntimeError('Clear the study selection before scanning')
        try:
            try:
                for component in (self.a,self.b):
                    s.Add(component.instance)
                if int(s.Count2)!=2:
                    raise RuntimeError('Both selected components are required')
                self.obj=self.group.AddFromSel()
            finally:
                s.Clear()
            self.obj.ComputationType=INSIDE_ONE
            mode=CLEARANCE if self.clearance>0 else CONTACT
            self.obj.InterferenceType=mode
            if mode==CLEARANCE:
                self.obj.Clearance=float(self.clearance)
                n.near([self.obj.Clearance],[self.clearance],max(1e-6,1e-6*self.clearance))
            if self.obj.ComputationType!=INSIDE_ONE or self.obj.InterferenceType!=mode:
                raise RuntimeError('CATIA rejected the requested pair or interference mode')
        except Exception:
            self._remove()
            raise
        return self

    def __exit__(self,*exc):
        self._remove()

    def check(self):
        n.same_doc(self.app,self.doc)
        self.obj.Compute()
        conflicts=self.obj.Conflicts
        native=[]; codes=[]
        for j in range(1,int(conflicts.Count)+1):
            c=conflicts.Item(j)
            hit=conflict_row(c)
            if {hit['first'],hit['second']}!={self.a.path,self.b.path}:
                raise ValueError('CATIA returned an unexpected component pair')
            native.append(hit)
            codes.append(int(c.Type))
        gap=gap_mm(self.spa,self.a,self.b,self.bodies)
        state=classify(codes,gap,self.clearance)
        result=dict(first=self.a.path,second=self.b.path,threshold_mm=self.clearance,
                    gap_mm=gap,state=state,native=native,spa_body_pairs=len(self.bodies))
        if state=='unresolved':
            result['warning']='SPA returned zero with no DMU contact or clash. Inspect geometry.'
        if state=='contact':
            result['warning']='DMU contact includes its tolerance band; shallow overlap is possible.'
        if state in ('contact','clash') and gap>GAP_EPS:
            result['warning']='Native conflict with positive SPA separation. Check DMU approximation.'
        return result


@contextmanager
def checking(app,doc,pairs,clearance):
    if not pairs or len(pairs)>17:
        raise ValueError('Select between 1 and 17 pairs')
    count=doc.Product.GetTechnologicalObject('Clashes').Count
    with ExitStack() as stack:
        yield [stack.enter_context(Pair(app,doc,a,b,clearance)) for a,b in pairs]
    if doc.Product.GetTechnologicalObject('Clashes').Count!=count:
        raise RuntimeError('Unexpected residual DMU analysis objects')
