"""Assembly-safe reference discovery and geometry checks for CATIA V5 B32."""
from __future__ import annotations

from dataclasses import dataclass
import math

import pywintypes
import b32_native as n

AXIS_TOL = 1e-6
DIST_TOL = 1e-4
GEOMETRIES = {7: 'plane', 10: 'line', 11: 'point'}


def dot(a,b):
    return sum(x*y for x,y in zip(a,b,strict=True))


def sub(a,b):
    return [x-y for x,y in zip(a,b,strict=True)]


def plus(a,b):
    return [x+y for x,y in zip(a,b,strict=True)]


def times(f,a):
    return [f*x for x in a]


def unit(v):
    length=math.hypot(*v)
    if not math.isfinite(length) or length<1e-10:
        raise ValueError('Degenerate geometry')
    return times(1.0/length,v)


def cross(a,b):
    return [a[(i+1)%3]*b[(i+2)%3]-a[(i+2)%3]*b[(i+1)%3] for i in range(3)]


def direction(pose, vector):
    return [sum(pose[3*j+i]*vector[j] for j in range(3)) for i in range(3)]


def point(pose, v):
    return plus(direction(pose,v),pose[9:])


def compose(a,b):
    return sum([direction(a,b[j:j+3]) for j in (0,3,6)],[])+point(a,b[9:])


def rotation(v,axis,r):
    c,s=math.cos(r),math.sin(r)
    return plus(plus(times(c,v),times(s,cross(axis,v))),times((1-c)*dot(axis,v),axis))


def expected_pose(pose,kind,origin,axis,value):
    if kind=='prismatic':
        return pose[:9]+plus(pose[9:],times(value,axis))
    if kind!='revolute':
        raise ValueError("Unknown joint")
    r=math.radians(value)
    basis=sum([rotation(pose[j:j+3],axis,r) for j in (0,3,6)],[])
    return basis+plus(origin,rotation(sub(pose[9:],origin),axis,r))


def check_rigid(pose):
    if len(pose)!=12 or not all(math.isfinite(x) for x in pose):
        raise ValueError('Invalid component transform')
    a,b,c=pose[:3],pose[3:6],pose[6:9]
    n.near([dot(t,t) for t in (a,b,c)]+[dot(a,b),dot(a,c),dot(b,c)], [1,1,1,0,0,0])
    n.near(cross(a,b),c)
    return pose


def name_token(s):
    if (not isinstance(s,str) or not s.strip() or s in ('.','..') or
            any(c in s for c in ('!','/','\\','\0','\r','\n'))):
        raise ValueError("Unsupported CATIA path token")
    return s


@dataclass
class Component:
    path: str
    instance: object
    pose: list
    document: object
    part_number: str

    def row(self):
        return dict(path=self.path,part_number=self.part_number,document=self.document.Name,
                    saved=bool(self.document.Saved),placement=self.pose)


def walk(doc, limit=1024):
    """Return leaf CATParts and world transforms. Never activate/load a source document."""
    leaves=[]
    problems=[]
    count=0
    def visit(container,prefix,parent,depth):
        nonlocal count
        if depth>32:
            raise ValueError('Subassembly nesting limit exceeded')
        items=container.Products
        for i in range(1,int(items.Count)+1):
            count+=1
            if count>limit:
                raise ValueError('Assembly larger than this bounded query')
            child=items.Item(i)
            path=prefix+str(child.Name)
            try:
                name_token(child.Name)
                current=check_rigid(compose(parent,n.placement(child)))
                if child.Products.Count:
                    visit(child,path+'/',current,depth+1)
                else:
                    part_doc=child.ReferenceProduct.Parent
                    if not str(part_doc.Name).lower().endswith('.catpart'):
                        raise ValueError('Not a loaded CATPart')
                    if part_doc.Part is None:
                        raise ValueError('Unloaded CATPart')
                    leaves.append(Component(path,child,current,part_doc,str(child.PartNumber)))
            except (pywintypes.com_error, AttributeError, ValueError) as exc:
                problems.append({'path':path,'reason':str(exc)[:140]})
    visit(doc.Product,'',n.IDENTITY,0)
    return leaves,problems


def choose(items,path):
    found=[item for item in items if item.path==path]
    if len(found)!=1:
        raise ValueError('Expected exactly one full instance path: '+path)
    return found[0]


def component(doc,path):
    return choose(walk(doc)[0],path)


def inventory(doc,offset,limit):
    leaves,issues=walk(doc)
    return dict(document=doc.Name,root=doc.Product.PartNumber,total=len(leaves),
                items=[c.row() for c in leaves[offset:offset+limit]],issues=issues[:16],
                unresolved=len(issues),next_offset=offset+limit if offset+limit<len(leaves) else None)


def publications(comp):
    return comp.document.Product.Publications


def root_publication(doc,key):
    """Return the selected occurrence and its local named geometry, never a raw BRep string."""
    if not key.startswith('root_pub:'):
        raise ValueError('Expected root_pub:Name')
    name=name_token(key[len('root_pub:'):])
    root=doc.Product
    pub=root.Publications.Item(name)
    if pub.Name!=name:
        raise ValueError('Root publication name not exact')
    return _published_target(root,pub)


def _published_target(root,pub):
    ref=pub.Valuation
    stem,sep,tail=ref.DisplayName.partition('/!')
    title,slash,inst=stem.partition('/')
    if (not sep or not slash or title not in (root.PartNumber,root.Name) or
            any(t in tail for t in ('(',')',';'))):
        raise ValueError('Expected a root publication pointing to standalone named geometry')
    instance='/'.join(name_token(k) for k in inst.split('/'))
    return instance,'/'.join(name_token(k) for k in tail.split('/')),ref


def catalog_entries(doc,comp):
    root=doc.Product
    pubs=root.Publications
    if pubs.Count>6000:
        raise ValueError('Too many root publications. Resolve a known name directly.')
    for i in range(1,pubs.Count+1):
        try:
            pub=pubs.Item(i)
            path,_,ref=_published_target(root,pub)
            if path==comp.path:
                yield ('root_pub:'+name_token(pub.Name),'assembly_publication',ref)
        except (ValueError,AttributeError,pywintypes.com_error):
            continue
    yield from candidates(comp)


def _origin(part,key):
    key=key.upper()
    if key=='XZ':
        key='ZX'
    if key not in ('XY','YZ','ZX'):
        raise ValueError('Use origin:XY, origin:YZ or origin:ZX')
    return getattr(part.OriginElements,'Plane'+key)


def candidates(comp,cap=6000):
    """Enumerate structural names; do not resolve arbitrary caller-supplied COM strings."""
    p=comp.document.Part
    for key in ('XY','YZ','ZX'):
        yield ('origin:'+key,'origin',_origin(p,key))
    pubs=publications(comp)
    if int(pubs.Count)>cap:
        raise ValueError('Publication count exceeds the query limit')
    for i in range(1,int(pubs.Count)+1):
        pub=pubs.Item(i)
        yield ('pub:'+pub.Name,'publication',pub)
    visited=0
    def elements(owner,base,depth=0):
        nonlocal visited
        if depth>28:
            raise ValueError('Geometrical set nesting limit exceeded')
        groups=owner.HybridBodies
        if groups is None:
            return
        for i in range(1,int(groups.Count)+1):
            group=groups.Item(i)
            label=base+group.Name+'/'
            shapes=group.HybridShapes
            for j in range(1,int(shapes.Count)+1):
                visited+=1
                if visited>cap:
                    raise ValueError('More than 6,000 wireframe elements. Use publications.')
                obj=shapes.Item(j)
                yield (label+obj.Name,'wireframe',obj)
            yield from elements(group,label,depth+1)
    yield from elements(p,'')
    bodies=p.Bodies
    for i in range(1,int(bodies.Count)+1):
        body=bodies.Item(i)
        if body.HybridBodies is not None and body.HybridBodies.Count:
            yield from elements(body,body.Name+'/')


def catalog(doc,path,offset,limit):
    comp=component(doc,path)
    p=comp.document.Part
    spa=doc.GetWorkbench('SPAWorkbench')
    items=[]
    more=False
    for i,(key,source,obj) in enumerate(catalog_entries(doc,comp)):
        if i<offset:
            continue
        if len(items)>=limit:
            more=True
            break
        row=dict(element=key,source=source)
        try:
            if source in ('publication','assembly_publication'):
                ref=obj.Valuation if source=='publication' else obj
                row['target']=ref.DisplayName
            else:
                ref=p.CreateReferenceFromObject(obj)
                if source=='origin':
                    row['local_name']=obj.Name
            kind=int(spa.GetMeasurable(ref).GeometryName)
            row['geometry']=GEOMETRIES.get(kind,'other')
        except (pywintypes.com_error,AttributeError):
            row['geometry']='unresolved'
        items.append(row)
    return dict(document=doc.Name,component=comp.path,items=items,next_offset=offset+limit if more else None)


def local_element(comp,element):
    """Resolve aliases to real B32 names, especially Chinese default plane labels."""
    if not element or element.startswith('/') or len(element)>512:
        raise ValueError('Bad reference. Use a catalog element.')
    p=comp.document.Part
    if element.startswith('origin:'):
        return name_token(_origin(p,element[7:]).Name),'origin'
    if element.startswith('pub:'):
        name=name_token(element[4:])
        pub=publications(comp).Item(name)
        if pub.Name!=name:
            raise ValueError('Publication name not exact')
        display=pub.Valuation.DisplayName
        root,sep,tail=display.partition('/!')
        if (not sep or root not in (comp.document.Product.PartNumber,comp.document.Product.Name)
                or any(x in tail for x in ('(',')',';'))):
            raise ValueError('Only a publication local to this CATPart is supported')
        return '/'.join(name_token(s) for s in tail.split('/')),'publication'
    if any(s=='' for s in element.split('/')):
        raise ValueError('Empty geometry path segment')
    for seg in element.split('/'):
        name_token(seg)
    matches=[]
    for key,source,obj in candidates(comp):
        if source!='wireframe':
            continue
        if key==element or ('/' not in element and obj.Name==element):
            matches.append(key)
    if len(matches)!=1:
        raise ValueError(f'{element} matched {len(matches)} elements. Select a unique path or pub:name.')
    return matches[0],'wireframe'


@dataclass
class Resolved:
    ref: object
    row: dict


def describe(measurable):
    kind=int(measurable.GeometryName)
    if kind==10:
        points=n.output(measurable,'GetPointsOnCurve',9)
        return dict(geometry='line',origin_mm=points[:3],end_mm=points[6:9],
                    axis=unit(n.output(measurable,'GetDirection',3)))
    if kind==7:
        data=n.output(measurable,'GetPlane',9)
        return dict(geometry='plane',origin_mm=data[:3],normal=unit(cross(data[3:6],data[6:9])))
    if kind==11:
        return dict(geometry='point',origin_mm=n.output(measurable,'GetPoint',3))
    raise ValueError('Choose a standalone line, plane or point. Measurable type '+str(kind))


def resolve(doc,comp,element,expected=None):
    if element.startswith('root_pub:'):
        owner,tail,_=root_publication(doc,element)
        if comp.path!=owner:
            raise ValueError('Root publication belongs to a different occurrence')
        source='assembly_publication'
    else:
        tail,source=local_element(comp,element)
    root=doc.Product
    expr=f'{name_token(root.PartNumber)}/{comp.path}/!{tail}'
    ref=root.CreateReferenceFromName(expr)
    if ref is None:
        raise ValueError('CATIA could not resolve '+expr)
    spa=doc.GetWorkbench('SPAWorkbench')
    raw=describe(spa.GetMeasurable(ref))
    if expected and raw['geometry']!=expected:
        raise ValueError(f"Expected {expected}, got {raw['geometry']} for {element}")
    world={**raw,'origin_mm':point(comp.pose,raw['origin_mm'])}
    if 'end_mm' in raw:
        world['end_mm']=point(comp.pose,raw['end_mm'])
    for field in ('axis','normal'):
        if field in raw:
            world[field]=unit(direction(comp.pose,raw[field]))
    if '/' not in comp.path:
        measured=describe(spa.GetMeasurableInContext(ref,comp.instance))
        for k,v in world.items():
            if k!='geometry':
                n.near(measured[k],v,1.e-5)
        world=measured
    return Resolved(ref,dict(component=comp.path,element=element,source=source,
                             resolved=ref.DisplayName,local=raw,world=world))


def check_axes(kind,a,b,pa,pb):
    """All units in mm. Accept pre-aligned geometry, never silently reposition a source."""
    if kind not in ('prismatic','revolute'):
        raise ValueError("Invalid joint type")
    for line,plane in ((a,pa),(b,pb)):
        d=dot(line['axis'],plane['normal'])
        if kind=='revolute' and math.hypot(*cross(line['axis'],plane['normal']))>AXIS_TOL:
            raise ValueError('Each revolute axis must be perpendicular to its datum plane')
        if kind=='prismatic':
            if abs(d)>AXIS_TOL or abs(dot(sub(line['origin_mm'],plane['origin_mm']),plane['normal']))>DIST_TOL:
                raise ValueError('Each prismatic datum plane must contain its guide line')
    if math.hypot(*cross(a['axis'],b['axis']))>AXIS_TOL:
        raise ValueError('Joint axes are not parallel')
    if math.hypot(*cross(a['axis'],sub(b['origin_mm'],a['origin_mm'])))>DIST_TOL:
        raise ValueError('Joint axes are not coaxial in assembly coordinates')
    if math.hypot(*cross(pa['normal'],pb['normal']))>AXIS_TOL:
        raise ValueError('Initial datum planes must be parallel')
