"""An in-memory lease permits writes only to a server-created, still-owned assembly."""
from __future__ import annotations

import csv
import hashlib
import json
import math
from pathlib import Path
import uuid

import pywintypes

import b32_native as n
import frames
import rigs

BASE = Path(__file__).resolve().parents[1]
ROOT = BASE/'workspace'


def checked_folder(path):
    path = Path(path)
    if (path.is_symlink() or path.is_junction() or path.resolve() != path or
            not path.is_dir() or not path.is_relative_to(ROOT)):
        raise PermissionError('Test workspace must be a real, local subfolder')
    return path


def container(subfolder):
    ROOT.mkdir(exist_ok=True)
    checked_folder(ROOT)
    path = ROOT/subfolder
    if path.parent != ROOT:
        raise PermissionError("Folder outside workspace")
    path.mkdir(exist_ok=False)
    return checked_folder(path)


def sha(path):
    if path.is_symlink() or path.resolve() != path or path.stat().st_nlink != 1:
        raise PermissionError('Unexpected file link')
    with path.open('rb') as source:
        return hashlib.file_digest(source,'sha256').hexdigest()


def validate_target(kind, angle, stroke):
    if (isinstance(angle, bool) or isinstance(stroke, bool) or not math.isfinite(angle)
            or not math.isfinite(stroke) or not -90 <= angle <= 90):
        raise ValueError("The test rig requires a finite angle from -90 to 90 degrees")
    if kind == 'hinge':
        if stroke != 0:
            raise ValueError('A revolute joint accepts no stroke')
        return [float(angle)]
    if kind != 'cylinder' or not 0 <= stroke <= 12:
        raise ValueError('A cylinder requires 0 to 12 mm of stroke')
    return [float(stroke), float(angle)]


def export_rows(folder, output):
    rows = output['samples']
    with (folder/'measures.json').open('x',encoding='utf8') as f:
        json.dump(output,f,ensure_ascii=False,indent=2,allow_nan=False)
    with (folder/'measures.csv').open('x',encoding='utf-8-sig',newline='') as f:
        w = csv.writer(f)
        w.writerow(['target_deg','angle_deg','stroke_mm','x_mm','y_mm','z_mm','error_mm','frame'])
        for r in rows:
            w.writerow([r['target_deg'],r['actual_deg'],r['stroke_mm'],*r['spa_mm'],r['error_mm'],r.get('frame','')])


def sample(app, doc, spec, angle, stroke):
    """Deliberately use the solver. Never set placements directly."""
    target = validate_target(spec['kind'],angle,stroke)
    n.same_doc(app,doc)
    m = n.get_mechanism(doc)
    mover = n.moving_member(m)
    m.PutCommandValues(tuple(target))
    actual = n.values(m)
    pose = n.placement(mover)
    transform = n.motion(m,mover)
    fixed = n.placement(m.FixedPart)
    observed = n.read_point(doc,mover,'Tip')
    r = math.radians(angle)
    c,s = math.cos(r),math.sin(r)
    ideal = [c,s,0., -s,c,0., 0.,0.,1., 0.,0.,stroke]
    distance,z = (spec['lever_mm'],13.) if spec['kind']=='hinge' else (5.,28.)
    ideal_tip = [c*distance,s*distance,z+stroke]
    n.near(actual,target)
    n.near(pose,ideal)
    n.near(transform,ideal)
    n.near(fixed,n.IDENTITY)
    n.near(observed,ideal_tip,1e-5)
    return dict(target_deg=angle,actual_deg=math.degrees(math.atan2(pose[1],pose[0])),
                stroke_mm=pose[11],native_commands=actual,spa_mm=observed,expected_mm=ideal_tip,
                error_mm=math.dist(observed,ideal_tip),motion=transform,placement=pose,fixed=fixed)


def check_spec(doc, spec):
    if doc.Name != spec['name'] or Path(doc.FullName).resolve() != spec['path']:
        raise PermissionError('Unexpected document')
    root = doc.Product
    if root.Products.Count != 2 or root.GetTechnologicalObject('Mechanisms').Count != 1:
        raise RuntimeError('Fixture structure changed')
    linked = []
    for i in (1,2):
        child = root.Products.Item(i).ReferenceProduct.Parent
        linked.append(Path(child.FullName).resolve())
        if not child.Saved:
            raise PermissionError('A part has been edited. Leaving it untouched.')
    if linked != spec['children']:
        raise PermissionError('Unexpected component links')
    m = n.get_mechanism(doc)
    info = n.mechanism_info(m)
    if info != spec['info']:
        raise RuntimeError('Fixture mechanism changed')
    return info


class Session:
    def __init__(self):
        self.current = None
        self.app = self.doc = self.previous = None

    def capabilities(self):
        app = n.attach()
        state = n.environment(app)
        return dict(catia=state,workspace=str(ROOT),attach_only=True,
                    writes='server-created fixtures only',kinds=['hinge','cylinder'],
                    active_demo=None if self.current is None else self.current['name'],
                    other_assemblies='explicit active name, inspection only')

    def listing(self, document):
        doc = n.product_document(n.attach(),document)
        group = doc.Product.GetTechnologicalObject('Mechanisms')
        return dict(document=doc.Name,count=group.Count,
                    mechanisms=[dict(index=i,name=group.Item(i).Name) for i in range(1,min(64,group.Count)+1)],
                    truncated=group.Count>64)

    def inspect(self, document, index):
        doc = n.product_document(n.attach(),document)
        m = n.get_mechanism(doc,index)
        return dict(document=doc.Name,mechanism=n.mechanism_info(m),values=n.values(m))

    def pose(self, document, index, member):
        doc = n.product_document(n.attach(),document)
        m = n.get_mechanism(doc,index)
        if member < 1 or member > m.NbProducts:
            raise ValueError('Invalid member index')
        prod = m.GetProduct(member)
        answer = dict(name=prod.Name,placement=n.placement(prod),fixed=prod.Name==m.FixedPart.Name)
        try:
            answer['motion'] = n.motion(m,prod)
        except pywintypes.com_error:
            answer.update(motion=None,note='Motion unavailable, e.g. before the first solve. No solve was requested.')
        return answer

    def _open(self):
        sp = self.current
        for i in range(1,self.app.Documents.Count+1):
            if self.app.Documents.Item(i).Name in sp['files']:
                raise RuntimeError('A document with that name is already open')
        self.app.Documents.Open(str(sp['path']))
        self.doc = self.app.ActiveDocument
        info = check_spec(self.doc,sp)
        m = n.get_mechanism(self.doc)
        n.near(n.values(m),[0.]*m.NbCommands)
        n.near(n.placement(n.moving_member(m)),n.IDENTITY)
        n.near(n.placement(m.FixedPart),n.IDENTITY)
        tip = n.read_point(self.doc,n.moving_member(m),'Tip')
        n.near(tip,[sp['lever_mm'],0.,13.] if sp['kind']=='hinge' else [5.,0.,28.],1e-5)
        return info

    def create(self, kind, lever_mm):
        if self.current is not None:
            raise RuntimeError('One live fixture per session. Finish that fixture first.')
        if kind not in ('hinge','cylinder') or not 80. <= lever_mm <= 180.:
            raise ValueError("Bad fixture specification")
        if kind == 'cylinder' and lever_mm != 100.:
            raise ValueError('lever_mm applies only to hinge')
        self.app = n.attach()
        auth = n.environment(self.app)['authorized']
        if not auth.get('KIN.prd') or not auth.get('SPA.prd'):
            raise PermissionError("This measured fixture requires KIN.prd and SPA.prd")
        self.previous = self.app.ActiveWindow if self.app.Windows.Count else None
        token = uuid.uuid4().hex[:12]
        folder = container('rig_'+token)
        path,volumes,info = rigs.build(self.app,folder,token,kind,lever_mm)
        links = [folder/(p+token+'.CATPart') for p in ('Fixed_','Moving_')]
        files = {p.name:sha(p) for p in [path,*links]}
        self.current = dict(name=path.name,kind=kind,lever_mm=lever_mm if kind=='hinge' else None,
                            path=path,children=links,info=info,files=files,
                            lease=uuid.uuid4().hex,folder=folder)
        try:
            self._open()
            initial = self._move(0.,0.)
        except Exception:
            self.current = self.doc = None
            raise
        return dict(lease=self.current['lease'],document=path.name,assembly=str(path),kind=kind,
                    lever_mm=self.current['lever_mm'],volume_mm3=volumes,mechanism=info,
                    initial_spa_mm=initial['spa_mm'],reopened=True)

    def _require(self, lease):
        sp = self.current
        if not sp or lease != sp['lease']:
            raise PermissionError('Unknown or expired test lease')
        checked_folder(ROOT)
        checked_folder(sp['folder'])
        if self.doc is None:
            raise RuntimeError('No owned product is open')
        n.same_doc(self.app,self.doc)
        check_spec(self.doc,sp)
        for name,digest in sp['files'].items():
            if sha(sp['folder']/name) != digest:
                raise PermissionError('A test file changed on disk. No automatic save.')
        return sp

    def _move(self,angle,stroke):
        return sample(self.app,self.doc,self.current,angle,stroke)

    def drive(self,lease,angle,stroke):
        sp = self._require(lease)
        validate_target(sp['kind'],angle,stroke)
        before = n.values(n.get_mechanism(self.doc))
        validate_target(sp['kind'],before[-1],before[0] if len(before)>1 else 0.)
        try:
            return self._move(angle,stroke)
        except Exception:
            self._move(before[-1],before[0] if len(before)>1 else 0.)
            raise

    def sweep(self,lease,angles,stroke,capture):
        sp = self._require(lease)
        if len(angles)<2 or len(angles)>91 or (capture and len(angles)>46):
            raise ValueError('2..91 steps allowed, up to 46 with frames')
        for a in angles:
            validate_target(sp['kind'],a,stroke)
        before = n.values(n.get_mechanism(self.doc))
        validate_target(sp['kind'],before[-1],before[0] if len(before)>1 else 0.)
        folder = sp['folder']/('sweep_'+uuid.uuid4().hex[:10])
        folder.mkdir(exist_ok=False)
        checked_folder(folder)
        output = dict(document=sp['name'],kind=sp['kind'],lever_mm=sp['lever_mm'],
                      pre_sweep=before,mechanism=sp['info'],samples=[])
        view = frames.fixed_camera(self.app,self.doc,sp['kind'],sp['lever_mm'],angles,stroke) if capture else None
        try:
            for i,angle in enumerate(angles):
                row = self._move(angle,stroke)
                if capture:
                    row['frame'] = frames.capture(self.app,self.doc,view,checked_folder(folder),i)
                output['samples'].append(row)
        finally:
            # Restore the input pose, not a redefined command zero.
            output['restored'] = self._move(before[-1],before[0] if len(before)>1 else 0.)
            n.near(output['restored']['native_commands'],before)
        export_rows(checked_folder(folder), output)
        return dict(count=len(angles),directory=str(folder),frames=bool(capture),
                    restore_commands=output['restored']['native_commands'],
                    max_error_mm=max(row['error_mm'] for row in output['samples']),
                    first_spa_mm=output['samples'][0]['spa_mm'],last_spa_mm=output['samples'][-1]['spa_mm'])

    def finish(self,lease):
        sp = self._require(lease)
        home = self._move(0.,0.)
        self._require(lease)
        self.doc.Save()
        if not self.doc.Saved:
            raise RuntimeError('Save failed')
        sp['files'][sp['name']] = sha(sp['path'])
        n.same_doc(self.app,self.doc)
        self.doc.Close()
        self.doc = None
        result = self._open()
        n.same_doc(self.app,self.doc)
        if not self.doc.Saved:
            raise RuntimeError('Reopened fixture unexpectedly dirty, left open')
        self.doc.Close()
        self.doc = None
        self.current = None
        restored = False
        if self.previous is not None:
            try:
                self.previous.Activate()
                restored = True
            except pywintypes.com_error:
                pass
        self.previous = self.app = None
        return dict(assembly=str(sp['path']),reopened=True,checked_zero=True,closed=True,
                    previous_window_restored=restored,home_tip_mm=home['spa_mm'],mechanism=result)
