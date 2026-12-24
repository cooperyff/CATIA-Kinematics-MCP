"""Build fresh study assemblies. Existing source files are only read via the active CATIA document."""
from __future__ import annotations

from pathlib import Path
import b32_native as n
import geometry as g
import rigs


def _datum(part, fixed, slide):
    grp=part.HybridBodies.Add()
    grp.Name='Frame' if fixed else 'Datums'
    hsf=part.HybridShapeFactory
    ref=part.CreateReferenceFromObject
    def add(obj,label):
        grp.AppendHybridShape(obj)
        obj.Name=label
        part.UpdateObject(obj)
        return obj
    def mark(pos,label):
        return add(hsf.AddNewPointCoord(*pos),label)
    start=mark((0.,0.,0.),'Start')
    end=mark((100.,0.,0.) if slide else (0.,0.,40.),'End')
    axis=add(hsf.AddNewLinePtPt(ref(start),ref(end)), 'RailAxis' if fixed else 'FollowAxis')
    plane=add(hsf.AddNewPlaneOffset(part.OriginElements.PlaneXY,0. if slide else 7.5,False),
              'Bearing' if fixed else 'ShoePlane')
    if not fixed:
        mark((12. if slide else 85.,0.,15.),'Tracer')
    return axis,plane,grp,add


def _publish(doc,pairs):
    root=doc.Product
    pubs=root.Publications
    for label,item in pairs:
        pubs.Add(label)
        ref=root.CreateReferenceFromName(root.Name+'/!'+item.Name)
        pubs.SetDirect(label,ref)
        if not pubs.Item(label).Valuation.DisplayName.endswith('/'+item.Name):
            raise RuntimeError('Could not verify published element '+label)


def _outline(x1,y1,x2,y2,c):
    return [(x1+c,y1),(x2-c,y1),(x2,y1+c),(x2,y2-c),
            (x2-c,y2),(x1+c,y2),(x1,y2-c),(x1,y1+c)]


def _rect(x1,y1,x2,y2):
    return [(x1,y1),(x2,y1),(x2,y2),(x1,y2)]


def _sample_part(app,folder,tag,slide,role):
    doc=app.Documents.Add('Part')
    doc.Product.PartNumber=role+'_'+tag
    p=doc.Part
    xy=p.OriginElements.PlaneXY
    ref=p.CreateReferenceFromObject
    f=p.HybridShapeFactory
    if role!='Stop':
        line,pl,grp,add=_datum(p,role=='Base',slide)
        _publish(doc,[('Axis',line),('Datum',pl)])
    else:
        grp=p.HybridBodies.Add()
        grp.Name='Support'
        def add(obj,label):
            grp.AppendHybridShape(obj)
            obj.Name=label
            p.UpdateObject(obj)
            return obj

    def level(z):
        return ref(add(f.AddNewPlaneOffset(xy,float(z),False),'Seat_'+str(z)))
    if role=='Base':
        if slide:
            holes=[(x,y,3.) for x in (-26.,18.,55.,95.) for y in (-20.,20.)]
            rigs.pad(p,'GuidePlate',xy,6.,polygon=_outline(-36.,-28.,109.,28.,5.),circles=holes)
        else:
            holes=[(x,y,3.2) for x in (-22.,22.) for y in (-19.,19.)]
            rigs.pad(p,'Mount',xy,6.,polygon=_outline(-32.,-28.,32.,28.,7.),circles=holes)
            rigs.pad(p,'Pin',level(6),20.,circles=[(0.,0.,5.)])
        rgb=(51,105,154)
    elif role=='Moving':
        if slide:
            holes=[(x,y,2.) for x in (-6.,6.) for y in (-6.,6.)]
            rigs.pad(p,'Carriage',level(8),14.,polygon=_outline(-12.,-12.,12.,12.,2.),circles=holes)
        else:
            # Straight sides at y=+/-10 support an independent first-touch calculation.
            holes=[(0.,0.,5.5),(21.,0.,4.),(39.,0.,4.),(85.,0.,3.)]
            rigs.pad(p,'Lever',level(8),14.,polygon=_outline(-10.,-10.,94.,10.,6.),circles=holes)
        rgb=(235,153,29)
    else:
        shape=_rect(62.,-9.,76.,9.) if slide else _rect(43.,43.,52.,52.)
        rigs.pad(p,'Obstacle',level(9),23.,polygon=shape)
        rgb=(196,55,74)
    rigs.style(doc,grp,hidden=True)
    rigs.style(doc,p.MainBody,rgb)
    p.Update()
    n.same_doc(app,doc)
    n.save_new(doc,folder/(doc.Product.PartNumber+'.CATPart'))
    return doc


def new_assembly(app,folder,tag,parts,placements,publications=()):
    doc=app.Documents.Add('Product')
    root=doc.Product
    root.PartNumber='Study_'+tag
    root.ApplyWorkMode(2)
    for child,pose in zip(parts,placements,strict=True):
        instance=root.Products.AddExternalComponent(child)
        if instance is None:
            raise RuntimeError('Missing component after insertion')
        # SetComponents is used only at assembly creation to preserve the original location.
        instance.Position.SetComponents(tuple(g.check_rigid(pose)))
    root.Update()
    n.same_doc(app,doc)
    items,issues=g.walk(doc)
    if issues or len(items)!=len(parts):
        raise RuntimeError('Failed to load one or more test components')
    for actual,expected in zip(items,placements,strict=True):
        n.near(actual.pose,expected,1e-5)
    for pub in publications:
        item=items[pub['index']]
        name=pub['key'][len('root_pub:'):]
        ref=root.CreateReferenceFromName(f'{root.PartNumber}/{item.path}/!{pub["tail"]}')
        root.Publications.Add(name)
        root.Publications.SetDirect(name,ref)
    if publications:
        root.Update()
        verify_publications(doc,items,publications)
    view=app.ActiveWindow.ActiveViewer
    view.RenderingMode=1
    vp=view.Viewpoint3D
    vp.ProjectionMode=1
    vp.PutSightDirection((-.28,.48,-1.))
    vp.PutUpDirection((0.,1.,0.))
    view.Viewpoint3D=vp
    view.Reframe()
    view.Update()
    path=folder/(root.PartNumber+'.CATProduct')
    n.save_new(doc,path)
    if not all(child.Saved for child in parts):
        raise RuntimeError('Unexpected unsaved part. No implicit close.')
    doc.Close()
    for child in reversed(parts):
        child.Close()
    return path


def make_example(app,folder,tag,kind):
    if kind not in ('revolute','prismatic'):
        raise ValueError('Choose revolute or prismatic')
    parts=[_sample_part(app,folder,tag,kind=='prismatic',role)
           for role in ('Base','Moving','Stop')]
    path=new_assembly(app,folder,tag,parts,[n.IDENTITY]*3)
    return path,[]


def source_plan(doc,paths):
    """Select only explicit CATPart instances in the active assembly, never caller-supplied files."""
    if not 2<=len(paths)<=18 or len(set(paths))!=len(paths):
        raise ValueError('Select 2 to 18 distinct CATPart instance paths')
    leaves,_=g.walk(doc)
    chosen=[g.choose(leaves,name) for name in paths]
    for c in chosen:
        p=Path(c.document.FullName)
        if (not c.document.Saved or not p.is_absolute() or p.suffix.lower()!='.catpart'
                or str(p).startswith('\\\\') or not p.is_file() or p.is_symlink()):
            raise PermissionError(f'{c.path} must be a loaded and saved local CATPart')
    return chosen


def publication_plan(doc,plan,keys):
    if len(set(keys))!=len(keys) or len(keys)>64:
        raise ValueError('Use up to 64 different root publication selectors')
    out=[]
    for key in keys:
        who,tail,_=g.root_publication(doc,key)
        selected=g.choose(plan,who)
        row=g.resolve(doc,selected,key).row
        out.append(dict(index=next(i for i,c in enumerate(plan) if c.path==who),key=key,
                        tail=tail,source=who,world=row['world']))
    return out


def verify_publications(doc,items,settings):
    for setting in settings:
        c=items[setting['index']]
        measured=g.resolve(doc,c,setting['key']).row['world']
        for key,val in setting['world'].items():
            if key=='geometry':
                if measured[key]!=val:
                    raise ValueError('Root publication changed geometric type')
            else:
                n.near(measured[key],val,1.e-5)


def copy_selection(app,source,folder,tag,plan,publications):
    """CATIA NewFrom creates independent part documents, avoiding same-name collisions."""
    n.same_doc(app,source)
    parts=[]
    mapping=[]
    for i,c in enumerate(plan,1):
        src=c.document
        if not src.Saved:
            raise PermissionError('The input part became unsaved')
        old_names={app.Documents.Item(k).Name.casefold() for k in range(1,app.Documents.Count+1)}
        made=app.Documents.NewFrom(src.FullName)
        clone=app.ActiveDocument
        if (clone._oleobj_==src._oleobj_ or clone._oleobj_!=made._oleobj_
                or clone.Name.casefold() in old_names or Path(clone.FullName).is_absolute()
                or not clone.Name.lower().endswith('.catpart')):
            raise RuntimeError('NewFrom did not produce an independent part')
        title=f'C{i:02d}_{tag}'
        clone.Product.PartNumber=title
        n.same_doc(app,clone)
        n.save_new(clone,folder/(title+'.CATPart'))
        parts.append(clone)
        mapping.append(dict(source=c.path,source_part_number=c.part_number,source_pose=c.pose))
    path=new_assembly(app,folder,tag,parts,[c.pose for c in plan],publications)
    if not all(c.document.Saved for c in plan):
        raise RuntimeError('Source state changed during copy')
    return path,mapping
