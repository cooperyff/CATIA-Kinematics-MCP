"""Generic single-command B32 joints, with measured motion and datum checks."""
from __future__ import annotations

import math

import b32_native as n
import geometry as g

TYPES={
    'revolute': ('CATKinRevoluteJoint','CATKinAngleCmd','deg'),
    'prismatic': ('CATKinPrismaticJoint','CATKinLengthCmd','mm')
}
POSE_TOL=2e-5


def scalar(value,kind):
    if kind not in TYPES or type(value) not in (int,float) or not math.isfinite(value):
        raise ValueError('A finite scalar command is required')
    limit=360. if kind=='revolute' else 100000.
    if abs(value)>limit:
        raise ValueError('Command exceeds ±'+str(limit)+' '+TYPES[kind][2])
    return float(value)


def validate(doc,kind,spec):
    if kind not in TYPES:
        raise ValueError('Expected revolute or prismatic')
    items,issues=g.walk(doc)
    if issues:
        raise ValueError('Unresolved component links in the study')
    a,b=[g.choose(items,spec[k]) for k in ('fixed','moving')]
    if a.path==b.path:
        raise ValueError('Fixed and moving must be different')
    refs=[g.resolve(doc,comp,spec[label],expected) for comp,label,expected in (
        (a,'fixed_axis','line'),(b,'moving_axis','line'),
        (a,'fixed_plane','plane'),(b,'moving_plane','plane'))]
    g.check_axes(kind,*(ref.row['world'] for ref in refs))
    marker=g.resolve(doc,b,spec['marker'],'point') if spec.get('marker') else None
    meta=dict(kind=kind,unit=TYPES[kind][2],fixed=a.path,moving=b.path,
              references=[ref.row for ref in refs],marker=marker.row if marker else None,
              home_placements={c.path:c.pose for c in items},selectors=spec)
    return a,b,refs,meta


def create(app,doc,kind,spec):
    """No arbitrary late types. Ref array order matches CAAKiiMechanismCreation."""
    n.same_doc(app,doc)
    r=doc.Product
    collection=r.GetTechnologicalObject('Mechanisms')
    if collection.Count:
        raise ValueError('This study already has a mechanism; start a new selection')
    a,b,refs,meta=validate(doc,kind,spec)
    expected,command,_=TYPES[kind]
    n.same_doc(app,doc)
    m=collection.Add()
    try:
        m.Name='Kinematics_'+kind
        m.FixedPart=a.instance
        m.AddJoint(expected,tuple(item.ref for item in refs))
        if m.NbJoints!=1:
            raise RuntimeError('No native joint was created')
        joint=m.Joints.Item(1)
        joint.Name='Joint_'+kind
        m.AddCommand(command,joint).Name='Rotation_deg' if kind=='revolute' else 'Slide_mm'
        r.Update()
        m.Update()
        info=n.mechanism_info(m)
        if (info['joint_types']!=[expected] or info['command_types']!=[command] or info['nb_dof']!=1
                or info['fixed']!=a.path or set(info['members'])!={a.path,b.path}):
            raise RuntimeError('Unexpected native mechanism')
        home=scalar(n.values(m)[0],kind)
        meta.update(info=info,home_command=home,positive_sign=None)
        sample(app,doc,meta,home)
        return meta
    except Exception:
        if collection.Count==1 and collection.Item(1)._oleobj_==m._oleobj_:
            collection.Remove(1)
        raise


def actual_displacement(home,current,axis,kind):
    if kind=='prismatic':
        return g.dot(g.sub(current[9:],home[9:]),axis)
    initial=[home[i:i+3] for i in (0,3,6)]
    k=min(range(3),key=lambda i:abs(g.dot(axis,initial[i])))
    def projected(vec):
        return g.unit(g.sub(vec,g.times(g.dot(axis,vec),axis)))
    u,v=projected(initial[k]),projected(current[3*k:3*k+3])
    return math.degrees(math.atan2(g.dot(axis,g.cross(u,v)),g.dot(u,v)))


def sample(app,doc,meta,value):
    kind=meta['kind']
    value=scalar(value,kind)
    n.same_doc(app,doc)
    m=n.get_mechanism(doc)
    if n.mechanism_info(m)!=meta['info']:
        raise RuntimeError('The mechanism changed')
    m.PutCommandValues((value,))
    return verify_current(doc,m,meta,value)


def verify_current(doc,m,meta,value,*,check_motion=True):
    """Validate a solved pose without overriding a native motion law."""
    kind=meta['kind']
    mover=n.moving_member(m)
    read=n.values(m)
    n.near(read,[value],1e-5)
    pose=g.check_rigid(n.placement(mover))
    native=g.check_rigid(n.motion(m,mover)) if check_motion else None
    home=meta['home_placements'][meta['moving']]
    geom=meta['references'][0]['world']
    axis,origin=geom['axis'],geom['origin_mm']
    delta=value-meta['home_command']
    angle_or_travel=actual_displacement(home,pose,axis,kind)
    # B32 follows the joint orientation. Validate the actual pose and keep a consistent sign.
    signs=[meta['positive_sign']] if meta['positive_sign'] else [1,-1]
    expected={s:g.expected_pose(home,kind,origin,axis,s*delta) for s in signs}
    sign=min(signs,key=lambda s:math.dist(expected[s],pose))
    n.near(pose,expected[sign],POSE_TOL)
    if len(signs)>1 and math.dist(expected[1],expected[-1])>1e-4:
        meta['positive_sign']=sign
    if check_motion:
        n.near(native,pose,POSE_TOL)
    for i in range(1,doc.Product.Products.Count+1):
        comp=doc.Product.Products.Item(i)
        if comp.Name!=meta['moving']:
            n.near(n.placement(comp),meta['home_placements'][comp.Name],POSE_TOL)
    row=dict(command=read[0],unit=meta['unit'],placement=pose,motion=native,
             measured_delta=angle_or_travel,command_sign_in_axis=meta['positive_sign'],
             max_pose_component_error=max(abs(x-y) for x,y in zip(pose,expected[sign],strict=True)))
    if meta['marker']:
        mark=meta['marker']
        ref=doc.Product.CreateReferenceFromName(mark['resolved'])
        spa=doc.GetWorkbench('SPAWorkbench').GetMeasurableInContext(ref,mover)
        actual=n.output(spa,'GetPoint',3)
        target=g.point(expected[sign],mark['local']['origin_mm'])
        n.near(actual,target,POSE_TOL)
        row.update(marker_mm=actual,expected_marker_mm=target,marker_error_mm=math.dist(actual,target))
    return row
