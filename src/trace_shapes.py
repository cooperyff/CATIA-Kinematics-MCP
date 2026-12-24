"""Editable GSD features from an owned trace. No modification or link to its source product."""
from __future__ import annotations

import json
import math
from pathlib import Path
import uuid

import b32_native as n
import geometry as g
import rigs
import traces
from session import checked_folder, sha

TOL_MM = 2.e-4
COLORS = [(33,184,214),(255,146,49),(16,159,97),(155,91,194),
          (215,70,95),(67,95,210),(128,133,24),(34,164,164)]


def plan(meta, data, index, mode):
    """Select native geometry and reject ambiguous paths before opening a part."""
    if mode not in ('auto','spline'):
        raise ValueError('Use auto or spline')
    rows = data['samples']
    pts = [r['points'][index]['xyz_mm'] for r in rows]
    if len(pts)<2 or any(len(p)!=3 or not all(map(math.isfinite,p)) for p in pts):
        raise ValueError('Invalid measured path')
    drives = [r['commands'] for r in rows]
    if len(drives[0])==1:
        sign = drives[-1][0]-drives[0][0]
        if any(sign*(b[0]-a[0])<=0 for a,b in zip(drives,drives[1:])):
            raise ValueError('Split a reversing drive into separate monotonic traces')
        if data['unit']=='deg' and abs(sign)>360.000001:
            raise ValueError('Use at most one revolution per curve')
    closed = math.dist(pts[0],pts[-1])<=TOL_MM
    points = pts[:-1] if closed else pts
    if len(points)<2 or any(math.dist(p,q)<=TOL_MM for i,p in enumerate(points) for q in points[:i]):
        raise ValueError('Stationary or repeated points. Split the trace or change the marker or step.')
    kind, expected, radius = 'spline', None, None
    if mode=='auto' and meta['kind']=='prismatic':
        kind, expected = 'line', abs(sign)
        if closed:
            raise ValueError('A prismatic trace must have distinct endpoints')
    if mode=='auto' and meta['kind']=='revolute':
        kind = 'circle' if closed else 'arc'
        if closed and not math.isclose(abs(sign),360.,abs_tol=1.e-6):
            raise ValueError('Near-coincident arc endpoints. Use a different interval.')
        line = meta['references'][0]['world']
        radius = math.hypot(*g.cross(g.sub(pts[0],line['origin_mm']),line['axis']))
        expected = radius*math.radians(abs(sign))
        if radius<TOL_MM:
            raise ValueError('Point on the axis has no usable travel')
    if kind!='line' and len(points)<3:
        raise ValueError('Use at least three distinct samples. Reduce max_step.')
    if kind=='spline':
        segments = [points+points[:2] if closed else points]
        if len(drives[0])>1:
            segments.append(drives)
        for seq in segments:
            for a,b,c in zip(seq,seq[1:],seq[2:]):
                if g.dot(g.unit(g.sub(b,a)),g.unit(g.sub(c,b)))<-.999:
                    raise ValueError('A sharp reversal was detected. Split the path into separate curves.')
    return dict(kind=kind,points=points,closed=closed,expected=expected,radius=radius,
                group=f'Marker_{index+1:02d}',name=f'Trace_{index+1:02d}_'+kind,
                source=data['markers'][index],sample_count=len(pts),last_sample=pts[-1],checks=[])


def _build(doc, plans):
    p = doc.Part
    f = p.HybridShapeFactory
    ref = p.CreateReferenceFromObject
    for i, item in enumerate(plans):
        group = p.HybridBodies.Add()
        group.Name = item['group']
        samples = group.HybridBodies.Add()
        samples.Name = 'Samples'
        inputs = []
        for j, xyz in enumerate(item['points'],1):
            point = f.AddNewPointCoord(*xyz)
            samples.AppendHybridShape(point)
            point.Name = f'P{j:04d}'
            inputs.append(point)
        p.Update()
        pts = [ref(o) for o in inputs]
        k = item['kind']
        if k=='line':
            shape = f.AddNewLinePtPt(pts[0],pts[-1])
        elif k in ('arc','circle'):
            a,b = (len(pts)//3,2*len(pts)//3) if k=='circle' else (len(pts)//2,len(pts)-1)
            shape = f.AddNewCircle3Points(pts[0],pts[a],pts[b])
            shape.SetLimitation(1 if k=='circle' else 2)
        else:
            shape = f.AddNewSpline()
            for pt in pts:
                shape.AddPoint(pt)
            shape.SetClosing(int(item['closed']))
        group.AppendHybridShape(shape)
        shape.Name = item['name']
        p.UpdateObject(shape)
        rigs.style(doc,samples,hidden=True)
        rigs.style(doc,shape,COLORS[i],width=4)
        if item['checks']:
            # These points are intentionally never added to the spline or used by a line/circle.
            checks = group.HybridBodies.Add()
            checks.Name = 'MidpointChecks'
            for j,xyz in enumerate(item['checks'],1):
                mark = f.AddNewPointCoord(*xyz)
                checks.AppendHybridShape(mark)
                mark.Name = f'M{j:04d}'
            p.Update()
            rigs.style(doc,checks,hidden=True)
    p.Update()


def _distance(p,spa,point,ref,xyz):
    mark = spa.GetMeasurable(p.CreateReferenceFromObject(point))
    stored = n.output(mark,'GetPoint',3)
    d = float(mark.GetMinimumDistance(ref))
    if not math.isfinite(d) or d<0.:
        raise RuntimeError('Invalid point-to-curve distance')
    return d+math.dist(stored,xyz)


def _verify(doc, plans):
    p = doc.Part
    spa = doc.GetWorkbench('SPAWorkbench')
    result = []
    for item in plans:
        group = p.HybridBodies.Item(item['group'])
        points = group.HybridBodies.Item('Samples').HybridShapes
        feature = group.HybridShapes.Item(item['name'])
        size = len(item['points'])
        if int(points.Count)!=size or not p.IsUpToDate(feature):
            raise RuntimeError('Unexpected sample count or stale curve')
        if item['kind']=='spline' and (int(feature.GetNbControlPoint())!=size
                                      or bool(feature.GetClosure())!=item['closed']):
            raise RuntimeError('Unexpected spline point count or closure')
        ref = p.CreateReferenceFromObject(feature)
        curve = spa.GetMeasurable(ref)
        length = float(curve.Length)
        if not math.isfinite(length) or length<=0:
            raise RuntimeError('Invalid native length')
        if item['expected'] is not None:
            n.near([length],[item['expected']],max(TOL_MM,1.e-7*length))
        ends = n.output(curve,'GetPointsOnCurve',9)
        if not item['closed']:
            a,b = item['points'][0],item['points'][-1]
            err = min(max(math.dist(ends[:3],x),math.dist(ends[-3:],y)) for x,y in ((a,b),(b,a)))
            if err>TOL_MM:
                raise RuntimeError('Curve endpoints disagree with the trace')
        elif math.dist(ends[:3],ends[-3:])>TOL_MM:
            raise RuntimeError('Closed curve has an open seam')
        worst = 0.
        for j,xyz in enumerate(item['points'],1):
            point = points.Item(f'P{j:04d}')
            worst = max(worst,_distance(p,spa,point,ref,xyz))
            if j==1 and item['closed']:
                # The repeated endpoint shares the first CAD point. Include the measured seam gap.
                worst = max(worst,_distance(p,spa,point,ref,item['last_sample']))
        if worst>TOL_MM:
            raise RuntimeError(f'Native curve misses its measured points by up to {worst} mm')
        gaps = []
        if item['checks']:
            checks = group.HybridBodies.Item('MidpointChecks').HybridShapes
            if int(checks.Count)!=item['sample_count']-1:
                raise RuntimeError('Validation point count mismatch')
            gaps = [_distance(p,spa,checks.Item(f'M{j:04d}'),ref,xyz)
                    for j,xyz in enumerate(item['checks'],1)]
            if item['expected'] is not None and max(gaps)>TOL_MM:
                raise RuntimeError('Analytic curve missed a validation point')
        item['gaps'] = gaps
        result.append(dict(marker=item['source'],feature=item['name'],kind=item['kind'],
                           closed=item['closed'],sample_count=item['sample_count'],stored_points=size,
                           length_mm=length,expected_mm=item['expected'],radius_mm=item['radius'],
                           midpoint_count=len(gaps),max_midpoint_gap_mm=max(gaps,default=None),
                           worst_interval_1based=gaps.index(max(gaps))+1 if gaps else None,
                           max_sample_error_mm=worst,up_to_date=True))
    return result


def viewing_axes(meta):
    """Face the plane of motion. A slide's datum plane contains its line of travel."""
    if meta['kind']=='linkage':
        normal = meta['axis']
    elif meta['kind']=='prismatic':
        normal = meta['references'][2]['world']['normal']
    else:
        normal = meta['references'][0]['world']['axis']
    normal = g.unit(normal)
    guide = [0.,1.,0.] if abs(normal[1])<.95 else [0.,0.,1.]
    up = g.unit(g.sub(guide,g.times(g.dot(guide,normal),normal)))
    return g.times(-1.,normal),up


def export(app, doc, sp, items, trace_id, mode, check_midpoints):
    directory,data = traces.load_owned(sp,trace_id)
    plans = [plan(sp['joint'],data,i,mode) for i in range(len(data['markers']))]
    name = 'Trajectory_'+uuid.uuid4().hex[:12]
    path = checked_folder(directory)/(name+'.CATPart')
    n.same_doc(app,doc)
    before = n.values(n.get_mechanism(doc,sp.get('mechanism_index',1)))
    if check_midpoints:
        rows,stats,_ = traces.observe(app,doc,sp['joint'],items,data['markers'],traces.midpoints(data['samples']))
        for i,item in enumerate(plans):
            item['checks'] = [r['points'][i]['xyz_mm'] for r in rows]
        n.same_doc(app,doc)
        n.near(n.values(n.get_mechanism(doc,sp.get('mechanism_index',1))),before,1.e-5)
    prior = app.ActiveWindow
    try:
        created = app.Documents.Add('Part')
        n.same_doc(app,created)
        created.Product.PartNumber = name
        _build(created,plans)
        n.same_doc(app,created)
        first = _verify(created,plans)
        n.same_doc(app,created)
        view = app.ActiveWindow.ActiveViewer
        sight,up = viewing_axes(sp['joint'])
        camera = view.Viewpoint3D
        camera.ProjectionMode = 1
        camera.PutSightDirection(tuple(sight))
        camera.PutUpDirection(tuple(up))
        view.Viewpoint3D = camera
        view.Reframe()
        view.Update()
        checked_folder(directory)
        n.save_new(created,path)
        digest = sha(path)
        n.same_doc(app,created)
        created.Close()
        if sha(path)!=digest:
            raise PermissionError('Curve part changed before reopen')
        opened = app.Documents.Open(str(path))
        n.same_doc(app,opened)
        if Path(opened.FullName).resolve()!=path or opened.Product.PartNumber!=name:
            raise RuntimeError('Unexpected trajectory document after reopen')
        verified = _verify(opened,plans)
        n.near([r['length_mm'] for r in verified],[r['length_mm'] for r in first],TOL_MM)
        n.same_doc(app,opened)
        if not opened.Saved:
            raise RuntimeError('Reopened part unexpectedly dirty. Left open.')
        opened.Close()
    finally:
        prior.Activate()
    n.same_doc(app,doc)
    n.near(n.values(n.get_mechanism(doc,sp.get('mechanism_index',1))),before,1.e-5)
    proof = checked_folder(directory)/(name+'.json')
    details = None
    if check_midpoints:
        evidence = checked_folder(directory)/(name+'_midpoints.json')
        checks = [dict(commands=row['commands'],points=row['points'],
                       gap_mm=[item['gaps'][k] for item in plans]) for k,row in enumerate(rows)]
        with evidence.open('x',encoding='utf8') as dst:
            json.dump(dict(trace_id=trace_id,markers=data['markers'],unit=data['unit'],samples=checks,**stats),
                      dst,ensure_ascii=False,indent=2,allow_nan=False)
        details = str(evidence)
    result = dict(trace_id=trace_id,part=str(path),report=str(proof),sha256=digest,curves=verified,
                  reopened=True,study_pose_unchanged=True,associative_to_mechanism=False,
                  midpoint_report=details,
                  max_midpoint_gap_mm=max(x['max_midpoint_gap_mm'] for x in verified) if details else None,
                  max_error_mm=max(x['max_sample_error_mm'] for x in verified),
                  note='Independent GSD geometry. Point checks do not bound the full continuous curve.')
    with proof.open('x',encoding='utf8') as dst:
        json.dump(result,dst,ensure_ascii=False,indent=2,allow_nan=False)
    return result
