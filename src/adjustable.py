"""Adjustable crank-rocker: R-P-R-R-R, independent editable AB and a formula-driven GSD path.

The slider changes the effective pin spacing without invalidating cached assembly constraints.
The geometric path is computed entirely by CATIA Knowledgeware after its initial construction.
The DMU solver and in-context SPA measurements are independent acceptance checks.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
import uuid

import b32_native as n
import geometry as g
import joints
import linkage_fixture as fx
import native_dmu as dmu
import rigs
import study_models as models
import trace_shapes
from session import checked_folder, container, sha

MIN_AB, NOMINAL, MAX_AB = 32., 35., 44.
ROLES = ('Frame', 'Sleeve', 'Slide', 'Coupler', 'Rocker')
PIVOTS = ((0, 1, 'A'), (1, 2, 'P'), (2, 3, 'B'), (3, 4, 'C'), (0, 4, 'D'))
TOL = 2.e-4


def check_length(mm):
    return dmu.bounded(mm, MIN_AB, MAX_AB, 'Crank_AB (mm)')


def check_count(count):
    if type(count) is not int or not 24 <= count <= 120 or count % 4:
        raise ValueError('Choose 24..120 path samples in multiples of four')
    return count


def marker_position(length, angle):
    """Positive intersection of circles about B and D. BC=105, CD=80, AD=120 mm."""
    a = math.radians(angle)
    x, y = check_length(length)*math.cos(a), length*math.sin(a)
    u, v = 120.-x, -y
    q = u*u+v*v
    t = .5*(1.+4625./q)
    h = math.sqrt(11025./q-t*t)
    dx, dy = t*u-h*v, t*v+h*u
    # The marker is 4 mm to the left of the midpoint of the directed coupler BC.
    return [x+dx*.5-dy*4./105., y+dy*.5+dx*4./105., 19.]


def dimension(owner, name, mm):
    value = owner.Parameters.CreateDimension(name, 'LENGTH', 0.)
    value.ValuateFromString(f'{dmu.number(mm)}mm')
    return value


def crank_piece(app, folder, tag, slide):
    role = 'Slide' if slide else 'Sleeve'
    doc = app.Documents.Add('Part')
    doc.Product.PartNumber = role+'_'+tag
    p = doc.Part
    f = p.HybridShapeFactory
    axes = p.HybridBodies.Add()
    axes.Name = 'Axes'
    ref = p.CreateReferenceFromObject

    def put(shape, key):
        axes.AppendHybridShape(shape)
        shape.Name = key
        p.UpdateObject(shape)
        return shape

    def level(z, name):
        return put(f.AddNewPlaneOffset(p.OriginElements.PlaneXY, z, False), name)

    def point(x, z, name):
        return put(f.AddNewPointCoord(x, 0., z), name)

    key, x = ('B', NOMINAL) if slide else ('A', 0.)
    a, b = point(x, 0., key+'0'), point(x, 30., key+'1')
    axis = put(f.AddNewLinePtPt(ref(a), ref(b)), 'Axis'+key)
    seat = level(15. if slide else 7., 'Seat'+key)
    head, tip = point(0., 11., 'P0'), point(60., 11., 'P1')
    line = put(f.AddNewLinePtPt(ref(head), ref(tip)), 'Guide')
    plane = level(11., 'GuidePlane')
    models._publish(doc, [('Axis'+key, axis), ('Seat'+key, seat), ('Guide', line),
                          ('GuidePlane', plane), ('Tracer', point(x, 11., 'Tracer'))])
    if slide:
        rigs.pad(p, 'Slider', ref(level(8., 'Level')), 6.,
                 polygon=models._outline(14., -4., 41., 4., 1.5), circles=[(35., 0., 2.2)])
        rigs.pad(p, 'PivotB', ref(level(14., 'Top')), 8., circles=[(35., 0., 3.)])
    else:
        fork = [(-8., -6.), (-5., -9.), (26., -9.), (26., -4.5), (10., -4.5),
                (10., 4.5), (26., 4.5), (26., 9.), (-5., 9.), (-8., 6.)]
        rigs.pad(p, 'Fork', ref(level(8., 'Level')), 6., polygon=fork, circles=[(0., 0., 3.25)])
    rigs.style(doc, axes, hidden=True)
    rigs.style(doc, p.MainBody, (215, 70, 60) if slide else (230, 144, 32))
    n.same_doc(app, doc)
    n.save_new(doc, folder/(doc.Product.PartNumber+'.CATPart'))
    return doc


def path_part(app, folder, uid, count):
    doc = app.Documents.Add('Part')
    doc.Product.PartNumber = 'Trajectory_'+uid
    p = doc.Part
    factory = p.HybridShapeFactory
    group = p.HybridBodies.Add()
    group.Name = 'Path'
    samples = group.HybridBodies.Add()
    samples.Name = 'Samples'
    params = p.Parameters
    length = params.GetNameToUseInRelation(dimension(p, 'LinkInput', NOMINAL))

    def attach(target, key, expression):
        name = 'MCP_'+key
        relation = p.Relations.CreateFormula(name, 'Four-bar circle intersection', target, expression)
        if relation.Name != name:
            raise RuntimeError('Unexpected CATIA relation name')
        return params.GetNameToUseInRelation(target)

    points = []
    for k in range(check_count(count)):
        angle = 360.*k/count
        c = dmu.number(math.cos(math.radians(angle)))
        s = dmu.number(math.sin(math.radians(angle)))
        x, y = f'({length} * ({c}))', f'({length} * ({s}))'
        u, v = f'(120mm - {x})', f'(-1 * {y})'
        # Dimensionless arithmetic for the length ratios, coordinates remain CATIA LENGTH.
        q = f'(({u} / 1mm) * ({u} / 1mm) + ({y} / 1mm) * ({y} / 1mm))'
        suffix = f'{k:03d}'
        t = attach(params.CreateReal('Ratio'+suffix, .7), 'T'+suffix, f'(1 + 4625 / {q}) * 0.5')
        h = attach(params.CreateReal('Height'+suffix, .8), 'H'+suffix, f'sqrt(11025 / {q} - {t} * {t})')
        dx, dy = f'({t} * {u} - {h} * {v})', f'({t} * {v} + {h} * {u})'
        pt = factory.AddNewPointCoord(*marker_position(NOMINAL, angle))
        samples.AppendHybridShape(pt)
        pt.Name = 'M_'+suffix
        p.UpdateObject(pt)
        attach(pt.X, 'X'+suffix, f'{x} + {dx} * 0.5 - {dy} * 4 / 105')
        attach(pt.Y, 'Y'+suffix, f'{y} + {dy} * 0.5 + {dx} * 4 / 105')
        points.append(pt)
    p.Update()
    shape = factory.AddNewSpline()
    for pt in points:
        shape.AddPoint(p.CreateReferenceFromObject(pt))
    shape.SetClosing(1)
    group.AppendHybridShape(shape)
    shape.Name = 'CouplerPath'
    p.Update()
    rigs.style(doc, samples, hidden=True)
    rigs.style(doc, shape, (16, 195, 220), width=5)
    n.same_doc(app, doc)
    n.save_new(doc, folder/(doc.Product.PartNumber+'.CATPart'))
    return doc


def make(app, folder, tag, uid, count):
    parts = [fx._part(app, folder, tag, 'Frame', 'AD', 0., (66, 112, 154)),
             crank_piece(app, folder, tag, False), crank_piece(app, folder, tag, True),
             fx._part(app, folder, tag, 'Coupler', 'BC', 16., (32, 158, 137)),
             fx._part(app, folder, tag, 'Rocker', 'DC', 8., (165, 90, 175)),
             path_part(app, folder, uid, count)]
    children = [Path(child.FullName).resolve() for child in parts]
    path = models.new_assembly(app, folder, tag, parts, [n.IDENTITY]*6)
    return path, children


def mechanism(doc, items):
    root = doc.Product
    m = root.GetTechnologicalObject('Mechanisms').Add()
    m.Name = 'Kinematics_Adjustable4R'
    m.FixedPart = items[0].instance
    types = []
    for i, j, tag in PIVOTS:
        slide = tag == 'P'
        typ = 'CATKinPrismaticJoint' if slide else 'CATKinRevoluteJoint'
        types.append(typ)
        names = ('Guide', 'GuidePlane') if slide else ('Axis'+tag, 'Seat'+tag)
        refs = [g.resolve(doc, items[k], 'pub:'+key) for key in names for k in (i, j)]
        g.check_axes('prismatic' if slide else 'revolute', *(v.row['world'] for v in refs))
        m.AddJoint(typ, tuple(v.ref for v in refs))
        m.Joints.Item(m.NbJoints).Name = 'Joint_'+tag
    m.AddCommand('CATKinAngleCmd', m.Joints.Item(1)).Name = 'Rotation_deg'
    m.AddCommand('CATKinLengthCmd', m.Joints.Item(2)).Name = 'Stroke_mm'
    root.Update()
    m.Update()
    info = n.mechanism_info(m)
    if (info['joint_types'] != types or info['nb_dof'] != 2 or info['products'] != 5 or
            info['command_types'] != ['CATKinAngleCmd', 'CATKinLengthCmd']):
        raise RuntimeError('Unexpected adjustable mechanism topology')
    return dict(kind='adjustable', info=info, unit=['deg', 'mm'], home_commands=[0., 0.],
                links=[v.path for v in items[:5]], home_placements={v.path:v.pose for v in items},
                length_mm=NOMINAL)


def wire(doc, duration):
    """One named root parameter drives both the slide command and an external path input."""
    root = doc.Product
    master = dimension(root, 'Crank_AB', NOMINAL)
    master.RangeMin, master.RangeMax = MIN_AB, MAX_AB
    master.RangeMinValidity = master.RangeMaxValidity = 1
    name = root.Parameters.GetNameToUseInRelation(master)
    m = n.get_mechanism(doc)
    clock = dmu.clock_parameter(root, m)
    clock.RangeMax = duration
    clock_name = root.Parameters.GetNameToUseInRelation(clock)
    unit_time = f'({clock_name} / {dmu.number(duration)}s)'
    expressions = [f'360deg * {unit_time}', f'{name} - 35mm + 0mm * {unit_time}']
    formulas = []
    for i, (p, expr) in enumerate(zip(dmu.native_command_parameters(root, m), expressions, strict=True), 1):
        if p.OptionalRelation is not None:
            raise PermissionError('Already driven')
        law = root.Relations.CreateFormula('MCP_TimeLaw_0'+str(i), '', p, expr)
        formulas.append(dict(name=law.Name, expression=str(law.Value), target=p.Name))
    value = root.Products.Item(6).ReferenceProduct.Parent.Part.Parameters.Item('LinkInput')
    root.Relations.CreateFormula('MCP_LinkToTrajectory', '', value, name)
    root.Update()
    return dict(clock=clock_name, duration_s=duration, start=[0., 0.], end=[360., 0.],
                formulas=formulas, profile='linear', unit=['deg', 'mm'],
                native='KINTime rotation and Crank_AB controlled slide')


def check_shape(doc, meta, *, full=False):
    child = doc.Product.Products.Item(6).ReferenceProduct.Parent
    p = child.Part
    length = meta['length_mm']
    feed = p.Parameters.Item('LinkInput')
    n.near([doc.Product.Parameters.Item('Crank_AB').Value, feed.Value], [length, length])
    if feed.OptionalRelation is None or feed.OptionalRelation.Name != 'MCP_LinkToTrajectory':
        raise RuntimeError('Missing product-to-trajectory relation')
    group = p.HybridBodies.Item('Path')
    coll = group.HybridBodies.Item('Samples').HybridShapes
    shape = group.HybridShapes.Item('CouplerPath')
    count = meta['path_points']
    if (not p.IsUpToDate(shape) or int(shape.GetNbControlPoint()) != count or not shape.GetClosure()
            or coll.Count != count or p.Relations.Count != 4*count):
        raise RuntimeError('Path structure or update state changed')
    spa = child.GetWorkbench('SPAWorkbench')
    ref = p.CreateReferenceFromObject(shape)
    arc = float(spa.GetMeasurable(ref).Length)
    if not math.isfinite(arc) or arc <= 0.:
        raise RuntimeError('Invalid native path length')
    indices = range(count) if full else (0, count//4, count//2, 3*count//4)
    errors = [trace_shapes._distance(p, spa, coll.Item(f'M_{k:03d}'), ref,
                                     marker_position(length, 360.*k/count)) for k in indices]
    if max(errors) > TOL:
        raise RuntimeError('Native path does not match the expected branch or geometry')
    return dict(parameter_mm=length, path_length_mm=arc, checked_points=len(errors),
                path_error_mm=max(errors), formulas=int(p.Relations.Count),
                feature=shape.Name, closed=True, up_to_date=True)


def verify_current(doc, m, meta, target):
    """Check both ends of every pivot and the actual stroke, without setting any placement."""
    n.near(n.values(m), target, 1.e-5)
    angles = [float(m.Joints.Item(i).CurrentValue1) for i in range(1, 6)]
    if not all(map(math.isfinite, angles)):
        raise RuntimeError('Non-finite joint readback')
    n.near([math.remainder(angles[0]-target[0], 360.), angles[1]], [0., target[1]], 1.e-4)
    parts = doc.Product.Products
    poses = [g.check_rigid(n.placement(parts.Item(i))) for i in range(1, 7)]
    n.near(poses[0], n.IDENTITY)
    n.near(poses[5], n.IDENTITY)
    pts = fx.layout()
    centers = []
    gaps = []
    for i, j, key in PIVOTS:
        if key == 'P':
            n.near(poses[j], g.compose(poses[i], n.IDENTITY[:9]+[target[1], 0., 0.]), TOL)
            continue
        pair = [g.point(poses[k], [*pts[key], 0.]) for k in (i, j)]
        gaps.append(math.dist(*pair))
        centers.append(pair[0])
    length = math.dist(*centers[:2])
    n.near([length, max(gaps)], [meta['length_mm'], 0.], TOL)
    expected = marker_position(length if MIN_AB <= length <= MAX_AB else meta['length_mm'], target[0])
    marker = g.point(poses[3], marker_position(NOMINAL, 0.))
    n.near(marker, expected, TOL)
    return dict(commands=n.values(m), joint_values=angles, length_mm=length, centers_mm=centers,
                placements=dict(zip(meta['links'][1:], poses[1:5], strict=True)), marker_mm=marker,
                max_closure_error_mm=max(gaps))


def witness(doc, items):
    """Bind live SPA references once, then remeasure moving points at every requested pose."""
    spa = doc.GetWorkbench('SPAWorkbench')
    def bind(idx, label):
        part = items[idx].document.Part
        obj = part.HybridBodies.Item('Axes').HybridShapes.Item(label)
        return part.CreateReferenceFromObject(obj), items[idx].instance
    pairs = [[bind(k, key+'0') for k in (i, j)] for i, j, key in PIVOTS if key != 'P']
    tracer = bind(3, 'Tracer')
    p = items[5].document.Part
    ref = p.CreateReferenceFromObject(p.HybridBodies.Item('Path').HybridShapes.Item('CouplerPath'))

    def compare(row):
        pairs_now = [[n.output(spa.GetMeasurableInContext(*pair), 'GetPoint', 3) for pair in r]
                     for r in pairs]
        gap = max(math.dist(*v) for v in pairs_now)
        for actual, calculated in zip(pairs_now, row['centers_mm'], strict=True):
            for pt in actual:
                n.near(pt, calculated, TOL)
        mark = spa.GetMeasurableInContext(*tracer)
        xyz = n.output(mark, 'GetPoint', 3)
        error = math.dist(xyz, row['marker_mm'])
        dist = float(mark.GetMinimumDistanceInContext(ref, items[5].instance))
        length = math.dist(pairs_now[0][0], pairs_now[1][0])
        if not math.isfinite(dist) or dist < 0:
            raise RuntimeError('Invalid in-context point-to-curve distance')
        n.near([gap, error, length], [0., 0., row['length_mm']], TOL)
        return dict(measured_AB_mm=length, spa_closure_mm=gap, marker_error_mm=error,
                    spa_marker_mm=xyz, distance_to_curve_mm=dist)
    return compare


def verify_travel(app, doc, sp, items, detailed):
    meta = sp['joint']
    jump = dmu.simulator(doc, sp)
    compare = witness(doc, items)
    duration = sp['law']['duration_s']
    count = meta['path_points'] if detailed else 4
    stride = 2 if detailed else 1
    rows = []
    try:
        for i, t in enumerate(dmu.timeline(duration, count*stride+1)):
            n.same_doc(app, doc)
            pose = jump(t)
            rows.append(dict(time_s=t, angle_deg=pose['commands'][0], stroke_mm=pose['commands'][1],
                             midpoint=bool(i % stride), **compare(pose)))
    finally:
        n.same_doc(app, doc)
        jump(0.)
        dmu.require_home(doc, meta)
    gap = max(row['distance_to_curve_mm'] for row in rows if not row['midpoint'])
    if gap > TOL:
        raise RuntimeError('Solved marker and formula-driven spline disagree at a sample')
    path = checked_folder(sp['folder'])/('link_check_'+uuid.uuid4().hex[:10]+'.json')
    result = dict(poses=len(rows), max_spa_closure_mm=max(x['spa_closure_mm'] for x in rows),
                  max_marker_error_mm=max(x['marker_error_mm'] for x in rows),
                  measured_AB_mm=rows[0]['measured_AB_mm'], max_sample_gap_mm=gap,
                  max_midpoint_gap_mm=max((x['distance_to_curve_mm'] for x in rows if x['midpoint']),
                                          default=None), report=str(path))
    with path.open('x', encoding='utf8') as out:
        json.dump(dict(result, samples=rows), out, indent=2, allow_nan=False)
    return result


def save_path(session, sp):
    child = session.doc.Product.Products.Item(6).ReferenceProduct.Parent
    path = sp['children'][5]
    n.same_doc(session.app, session.doc)
    session._verify_files(sp)
    if Path(child.FullName).resolve() != path or child.Name != path.name:
        raise PermissionError('Unexpected trajectory document')
    if not child.Saved:
        child.Save()
    if not child.Saved:
        raise RuntimeError('Could not save the linked component')
    sp['files'][path.name] = sha(path)


def create(session, duration, count):
    duration, count = dmu.seconds(duration), check_count(count)
    if session.current is not None:
        raise RuntimeError('Finish the current study first')
    app = n.attach()
    auth = n.environment(app)['authorized']
    if not auth.get('KIN.prd') or not auth.get('SPA.prd'):
        raise PermissionError('KIN and SPA are required')
    session.app = app
    session.previous = app.ActiveWindow if app.Windows.Count else None
    tag, uid = uuid.uuid4().hex[:10], uuid.uuid4().hex[:12]
    folder = container('study_'+tag)
    path, children = make(app, folder, tag, uid, count)
    files = {x.name:sha(x) for x in [path, *children]}
    sp = dict(study=True, folder=folder, path=path, children=children, name=path.name, files=files,
              lease=uuid.uuid4().hex, joint=None, example='adjustable', publications=[])
    items = session._open_study(sp)
    doc = session.doc
    sp['paths'] = [v.path for v in items]
    sp['overlays'] = {uid:dict(trace_id=uid, instance=items[5].path, part=str(children[5]),
                               associative=True, visible=True, external_component=True)}
    sp['joint'] = mechanism(doc, items)
    sp['joint']['path_points'] = count
    sp['law'] = wire(doc, duration)
    sp['program'] = dmu.create_program(doc, sp['law'])
    curve = check_shape(doc, sp['joint'], full=True)
    travel = verify_travel(app, doc, sp, items, False)
    save_path(session, sp)
    session._save_study(sp)
    session.current = sp
    result = dict(document=path.name, assembly=str(path), mechanism=sp['joint']['info'], trace_id=uid,
                  path=sp['overlays'][uid], law=sp['law'], simulation=sp['program'], curve=curve,
                  check=travel, parameter='Crank_AB', range_mm=[MIN_AB, MAX_AB],
                  model='4 revolute joints + adjustable prismatic crank. BC=105, CD=80, AD=120 mm.')
    with (folder/'adjustable.json').open('x', encoding='utf8') as dst:
        json.dump(result, dst, ensure_ascii=False, indent=2, allow_nan=False)
    return dict(result, lease=sp['lease'])


def set_length(session, lease, value, detailed):
    length = check_length(value)
    sp, items = session._study(lease)
    meta = sp['joint']
    if meta['kind'] != 'adjustable':
        raise ValueError('Use the dedicated adjustable crank assembly')
    if sp.get('replay'):
        raise PermissionError('Replay is a static recording. Do not change a recorded study.')
    doc = session.doc
    dmu.require_home(doc, meta)
    master = doc.Product.Parameters.Item('Crank_AB')
    if master.ReadOnly or master.OptionalRelation is not None:
        raise PermissionError('The input parameter is no longer independent')
    before = check_shape(doc, meta)
    p = items[5].document.Part
    def feature():
        return p.HybridBodies.Item('Path').HybridShapes.Item('CouplerPath')
    original = feature()
    previous = float(master.Value)

    def adjust(target):
        n.same_doc(session.app, doc)
        master.ValuateFromString(dmu.number(target)+'mm')
        doc.Product.Update()
        meta['length_mm'] = target
        meta['home_commands'][1] = target-NOMINAL
        sp['law']['start'][1] = sp['law']['end'][1] = target-NOMINAL
        # Prove the original path changed from Product.Update alone, before any solver jumps.
        curve = check_shape(doc, meta, full=detailed)
        if original._oleobj_ != feature()._oleobj_:
            raise RuntimeError('The original spline was replaced')
        # PlayJump at unchanged KINTime can be a no-op. Advance, then return to obtain the new pose.
        jump = dmu.simulator(doc, sp)
        jump(sp['law']['duration_s']/100.)
        home = jump(0.)
        meta['home_placements'].update(home['placements'])
        dmu.require_home(doc, meta)
        return curve
    try:
        curve = adjust(length)
        travel = verify_travel(session.app, doc, sp, items, detailed)
    except Exception:
        adjust(previous)
        save_path(session, sp)
        session._save_study(sp)
        raise
    save_path(session, sp)
    session._save_study(sp)
    return dict(parameter='Crank_AB', before=before, after=curve, same_native_spline=True,
                geometry_update='Product.Update before simulation', check=travel, saved=True)
