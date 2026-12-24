"""Build input geometry only. Never create or drive mechanisms from the test harness."""
from contextlib import contextmanager
from pathlib import Path
import sys
from uuid import uuid4

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
import b32_native as n
import rigs
from session import container,sha
from study_models import _publish

R=[.8,.6,0.,0.,0.,-1.,-.6,.8,0.]
POS=[245.,110.,8.]
OFFSET=[14.,-6.,20.]


def world(x,y,z):
    x+=OFFSET[0]
    y+=OFFSET[1]
    z+=OFFSET[2]
    return [245.+.8*x-.6*z,110.+.6*x+.8*z,8.-y]


def _make_part(app,folder,key,role,slide,dx,dy):
    part_doc=app.Documents.Add('Part')
    title=role+'_'+key
    part_doc.Product.PartNumber=title
    p=part_doc.Part
    f=p.HybridShapeFactory
    ref=p.CreateReferenceFromObject
    sets=p.HybridBodies.Add()
    sets.Name={'Mount':'PinSupport','Link':'PivotFeatures','Block':'Barrier'}[role]
    def item(obj,label):
        sets.AppendHybridShape(obj)
        obj.Name=label
        p.UpdateObject(obj)
        return obj
    def mark(label,x,y,z):
        return item(f.AddNewPointCoord(float(x+dx),float(y+dy),float(z)),label)
    def plane(label,z):
        return item(f.AddNewPlaneOffset(p.OriginElements.PlaneXY,float(z),False),label)
    def rect(x1,y1,x2,y2):
        return [(dx+x,dy+y) for x,y in ((x1,y1),(x2,y1),(x2,y2),(x1,y2))]
    if role!='Block':
        head=mark('From',0,0,0)
        end=mark('To',*( (100,0,0) if slide else (0,0,40) ))
        axis=item(f.AddNewLinePtPt(ref(head),ref(end)), 'PinLine' if role=='Mount' else 'BoreLine')
        pl=plane('ReferenceFace' if role=='Mount' else 'BearingSeat',0. if slide else 7.5)
        _publish(part_doc,[('BaseDirection' if role=='Mount' else 'Follower',axis),('Mate',pl)])
        if role=='Link':
            mark('Witness',12 if slide else 85,0,15)
    if role=='Mount':
        rigs.pad(p,'Foundation',p.OriginElements.PlaneXY,6.,polygon=rect(-30,-22,108 if slide else 30,22),
                 circles=[(dx+x,dy+y,3.) for x in (-20,18) for y in (-15,15)])
        color=(50,112,150)
    elif role=='Link':
        shape=rect(-12,-12,12,12) if slide else rect(-10,-10,90,10)
        rigs.pad(p,'Traversing',ref(plane('Sill',8)),14.,polygon=shape,circles=[(dx,dy,5.)])
        color=(227,151,38)
    else:
        shape=rect(62,-9,76,9) if slide else rect(43,43,52,52)
        rigs.pad(p,'HardStop',ref(plane('Floor',9)),22.,polygon=shape)
        color=(196,55,74)
    rigs.style(part_doc,sets,hidden=True)
    rigs.style(part_doc,p.MainBody,color)
    p.Update()
    n.same_doc(app,part_doc)
    n.save_new(part_doc,folder/(title+'.CATPart'))
    return part_doc


def _product(app,folder,title,children,expose=False):
    doc=app.Documents.Add('Product')
    prod=doc.Product
    prod.PartNumber=title
    prod.ApplyWorkMode(2)
    for child,pose in children:
        instance=prod.Products.AddExternalComponent(child)
        instance.Position.SetComponents(tuple(pose))
    prod.Update()
    if expose:
        module=prod.Products.Item(1)
        for i,label,feature in ((1,'HousingAxis','PinSupport/PinLine'),(2,'WingPoint','PivotFeatures/Witness')):
            component=module.Products.Item(i)
            path=prod.PartNumber+'/'+module.Name+'/'+component.Name+'/!'+feature
            ref=prod.CreateReferenceFromName(path)
            prod.Publications.Add(label)
            prod.Publications.SetDirect(label,ref)
        prod.Update()
    n.same_doc(app,doc)
    app.ActiveWindow.ActiveViewer.Reframe()
    n.save_new(doc,folder/(title+'.CATProduct'))
    return doc


@contextmanager
def source(kind):
    """Distinct datums, 2-level assembly, tilted mount and eccentric pivot. Close only owned files."""
    app=n.attach()
    original=app.ActiveWindow if app.Windows.Count else None
    key=uuid4().hex[:10]
    folder=container('input_'+key)
    inputs=[]
    try:
        offsets=[(20.,5.),(-7.,11.),(0.,0.)]
        for role,(dx,dy) in zip(('Mount','Link','Block'),offsets,strict=True):
            inputs.append(_make_part(app,folder,key,role,kind=='prismatic',dx,dy))
        sub=[]
        for doc,(dx,dy) in zip(inputs[:2],offsets[:2],strict=True):
            sub.append((doc,n.IDENTITY[:9]+[OFFSET[0]-dx,OFFSET[1]-dy,OFFSET[2]]))
        inputs.append(_product(app,folder,'Module_'+key,sub))
        inputs.append(_product(app,folder,'Bench_'+key,[(inputs[3],R+POS),(inputs[2],R+world(0.,0.,0.))],True))
        files={Path(d.FullName):sha(Path(d.FullName)) for d in inputs}
        if not all(d.Saved for d in inputs):
            raise RuntimeError('Input document unexpectedly dirty before test')
        result=dict(source=inputs[-1].Name,folder=str(folder),files={f.name:h for f,h in files.items()})
        yield result
        n.same_doc(app,inputs[-1])
        if not all(d.Saved for d in inputs) or any(sha(f)!=s for f,s in files.items()):
            raise RuntimeError('Input assembly files changed')
        result.update(hashes_unchanged=True,source_reactivated=True)
    finally:
        for d in reversed(inputs):
            if Path(d.FullName).parent==folder and d.Saved:
                d.Close()
        if original is not None:
            original.Activate()
