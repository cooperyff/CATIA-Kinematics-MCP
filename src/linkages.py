"""Native planar R chains and four-bars. Never synthesize or set a solved placement."""
from __future__ import annotations

import math

import b32_native as n
import geometry as g
import joints

CLOSURE_MM = 2.e-4
RIGID_TOL = 1.e-5
MAX_JOINTS = 6


def topology(fixed, edges):
    """Only connected rooted serial R chains or one oriented 4R cycle."""
    if not 2 <= len(edges) <= MAX_JOINTS:
        raise ValueError('Provide two to six revolute connections')
    if any(e['kind'] != 'revolute' or type(e['driven']) is not bool for e in edges):
        raise ValueError('Only revolute links with explicit boolean driven flags are accepted')
    links = [fixed]
    for i, e in enumerate(edges):
        if (i == 3 and len(edges) == 4 and e['first'] == fixed
                and e['second'] == links[-1]):
            if [v['driven'] for v in edges] != [True, False, False, False]:
                raise ValueError('For A-B-C-D-A drive the first hinge only')
            return 'four_bar', links
        if e['first'] != links[-1] or e['second'] in links:
            raise ValueError('Expected a serial path from the frame, or an ordered 4R loop')
        links.append(e['second'])
    if not all(e['driven'] for e in edges):
        raise ValueError('Each open-chain revolute joint needs one independent command')
    return 'serial', links


def residual(vector, axis):
    return math.hypot(*g.cross(vector, axis))


def branch(points, axis):
    """Signed normalized triangle area. Zero means an ambiguous assembly mode."""
    _, b, c, d = points
    first, second = g.sub(d, b), g.sub(c, b)
    return g.dot(g.cross(g.unit(first), g.unit(second)), axis)


def validate(doc, spec):
    edges = spec['joints']
    form, links = topology(spec['fixed'], edges)
    items, issues = g.walk(doc)
    if issues:
        raise ValueError('Unresolved study component')
    selected = {path:g.choose(items, path) for path in links}
    refs, world, anchors = [], [], []
    main_axis = None
    for i, edge in enumerate(edges):
        arr = [g.resolve(doc, selected[edge[role]], edge[role+'_'+key], prop)
               for key, prop in [('axis', 'line'), ('plane', 'plane')]
               for role in ('first', 'second')]
        g.check_axes('revolute', *(k.row['world'] for k in arr))
        line = arr[0].row['world']
        if main_axis is None:
            main_axis = line['axis']
        if residual(line['axis'], main_axis) > g.AXIS_TOL:
            raise ValueError('This release requires parallel planar linkage axes')
        # Put all axis witnesses on one world plane, even if the line origins differ along Z.
        pt = line['origin_mm']
        p = g.sub(pt, g.times(g.dot(pt, main_axis), main_axis))
        if i and math.dist(p, world[-1]) < .01:
            raise ValueError('Adjacent hinge axes must be distinct')
        refs.append(arr)
        world.append(p)
        local = []
        for role in ('first','second'):
            pose = selected[edge[role]].pose
            local.append([g.dot(g.sub(p,pose[9:]),pose[j:j+3]) for j in (0,3,6)])
        anchors.append(local)
    orient = None
    if form == 'four_bar':
        if math.dist(world[-1], world[0]) < .01:
            raise ValueError('Ground hinge axes must be distinct')
        orient = branch(world, main_axis)
        if abs(orient) < 1.e-4:
            raise ValueError('The initial four-bar pose is at or near a toggle')
    meta = dict(kind='linkage', form=form, fixed=links[0], links=links, axis=main_axis, selectors=spec,
                home_placements={k.path:k.pose for k in items}, witness=anchors, branch=orient,
                home_centers_mm=world, references=[v.row for a in refs for v in a],
                driven=[i+1 for i,e in enumerate(edges) if e['driven']], unit='deg')
    return selected, refs, meta


def vector(meta, values):
    if not isinstance(values,(list,tuple)) or len(values)!=len(meta['driven']):
        raise ValueError(f"Expected {len(meta['driven'])} absolute command angles in degrees")
    return [joints.scalar(x,'revolute') for x in values]


def verify_pose(meta, poses):
    """Read both halves of every hinge independently. Check closure and assembly branch."""
    worst = 0.
    points = []
    for i,edge in enumerate(meta['selectors']['joints']):
        pair = []
        for j,role in enumerate(('first','second')):
            now = poses[edge[role]]
            position = g.point(now, meta['witness'][i][j])
            pair.append(position)
            local_axis=meta['references'][4*i+j]['local']['axis']
            if residual(g.direction(now,local_axis), meta['axis'])>RIGID_TOL:
                raise RuntimeError('Solver returned an out-of-plane orientation')
        worst = max(worst, math.dist(*pair))
        points.append(pair[0])
    if worst>CLOSURE_MM:
        raise RuntimeError(f'Inconsistent hinge closure, max residual {worst:.7g} mm')
    if meta['form']=='four_bar':
        sign = branch(points, meta['axis'])
        if abs(sign)<1.e-5 or sign * meta['branch'] <= 0:
            raise RuntimeError('Four-bar toggle or assembly-branch change. Reduce the range.')
    return worst, points


def solve(app, doc, meta, values):
    values = vector(meta, values)
    n.same_doc(app,doc)
    mech = n.get_mechanism(doc)
    if n.mechanism_info(mech) != meta['info']:
        raise RuntimeError('The native linkage has changed')
    mech.PutCommandValues(tuple(values))
    return verify_current(doc, mech, meta, values)


def verify_current(doc, mech, meta, values, *, check_motion=True):
    """Read the native state without issuing a new solve (also used after SimulationPlayer)."""
    actual = n.values(mech)
    n.near(actual,values,1.e-5)
    poses = {}
    for i in range(1,doc.Product.Products.Count+1):
        part = doc.Product.Products.Item(i)
        key = part.Name
        pose = g.check_rigid(n.placement(part))
        if key in meta['links'][1:]:
            if check_motion:
                n.near(n.motion(mech,part),pose,joints.POSE_TOL)
        else:
            n.near(pose,meta['home_placements'][key],joints.POSE_TOL)
        poses[key] = pose
    error, centers = verify_pose(meta,poses)
    rotations = [float(mech.Joints.Item(i+1).CurrentValue1)
                 for i in range(len(meta['selectors']['joints']))]
    if not all(math.isfinite(q) for q in rotations):
        raise ValueError('A native joint reading is invalid')
    for index, target in zip(meta['driven'],actual,strict=True):
        if abs(math.remainder(rotations[index-1]-target,360.))>1.e-4:
            raise RuntimeError('Joint reading did not follow the command')
    return dict(commands=actual, unit='deg', joint_values_deg=rotations, placements=poses,
                centers_mm=centers, max_closure_error_mm=error)


def create(app, doc, spec):
    n.same_doc(app, doc)
    root = doc.Product
    group = root.GetTechnologicalObject('Mechanisms')
    if group.Count:
        raise ValueError('Only an unjointed owned study is allowed')
    selected, refs, meta = validate(doc, spec)
    n.same_doc(app, doc)
    m = group.Add()
    try:
        m.Name = 'Kinematics_'+meta['form']
        m.FixedPart = selected[spec['fixed']].instance
        for i, arr in enumerate(refs, 1):
            m.AddJoint('CATKinRevoluteJoint',tuple(r.ref for r in arr))
            if int(m.NbJoints)!=i:
                raise RuntimeError('Joint creation failed at hinge '+str(i))
            m.Joints.Item(i).Name = f'Hinge_{i}'
        for i in meta['driven']:
            m.AddCommand('CATKinAngleCmd',m.Joints.Item(i)).Name = f'Drive_{i}_deg'
        root.Update()
        m.Update()
        info=n.mechanism_info(m)
        if (info['nb_dof']!=len(meta['driven']) or info['fixed']!=meta['fixed']
                or set(info['members'])!=set(meta['links'])
                or info['joint_types']!=['CATKinRevoluteJoint']*len(refs)
                or info['command_types']!=['CATKinAngleCmd']*len(meta['driven'])):
            raise RuntimeError('CATIA did not return the requested mechanism or DOF')
        meta.update(info=info,home_commands=vector(meta,n.values(m)))
        home=solve(app,doc,meta,meta['home_commands'])
        for key,pose in meta['home_placements'].items():
            n.near(home['placements'][key],pose,joints.POSE_TOL)
        return meta
    except Exception:
        n.same_doc(app,doc)
        if group.Count==1 and group.Item(1)._oleobj_==m._oleobj_:
            group.Remove(1)
        raise
