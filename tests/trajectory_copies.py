"""End-to-end input-copy tests. COM builds a tilted source fixture only, all solving uses Codex."""
from __future__ import annotations

import cmath
from contextlib import contextmanager
import math
from pathlib import Path
from uuid import uuid4

from live_mcp import require
from nested_source import R,world,_product
import b32_native as n
import linkage_fixture
from session import container,sha
from trajectory_live import validate_files,expected


@contextmanager
def fixture(loop):
    app=n.attach()
    previous=app.ActiveWindow if app.Windows.Count else None
    key=uuid4().hex[:10]
    folder=container('input_'+key)
    inputs=[]
    try:
        parts=[('Frame','AD',0.,0.)]
        if loop:
            parts+=[('Crank','AB',8.,0.),('Coupler','BC',16.,0.),('Rocker','DC',8.,0.)]
        else:
            parts += [('Arm'+str(i+1),'AB',8.*(i+1),35.*i) for i in range(6)]
        children=[]
        for i,(role,ends,z,x) in enumerate(parts):
            p=linkage_fixture._part(app,folder,key,role,ends,z,[(66,112,154),(230,141,35),(32,158,137)][i%3])
            inputs.append(p)
            children.append((p,R+world(x,0.,0.)))
        inputs.append(_product(app,folder,'Tilted_'+key,children))
        files={Path(d.FullName):sha(Path(d.FullName)) for d in inputs}
        require(all(d.Saved for d in inputs),'Input fixture unexpectedly dirty')
        result=dict(document=inputs[-1].Name,folder=str(folder),files={k.name:v for k,v in files.items()})
        yield result
        n.same_doc(app,inputs[-1])
        require(all(d.Saved for d in inputs) and all(sha(f)==s for f,s in files.items()),'Source changed')
        result.update(hashes_unchanged=True,source_reactivated=True)
    finally:
        for d in reversed(inputs):
            if Path(d.FullName).parent==folder and d.Saved:
                d.Close()
        if previous is not None:
            previous.Activate()


def independent(kind,values):
    if kind=='four_bar':
        return [world(*expected(kind,values)[1])]
    point,angle=0j,0.
    for i,theta in enumerate(values):
        angle+=math.radians(theta)
        point+=cmath.rect(17.5 if i==len(values)-1 else 35.,angle)
    return [world(point.real,point.imag,8.*len(values)+3.)]


def exercise_copy(tool,doc,paths,loop):
    log={}
    study=tool('kin_prepare_assembly',document=doc,components=list(reversed(paths)))
    lease=study.pop('lease')
    log['study']=study
    try:
        mapping={item['source']:item['copy'] for item in study['source_map']}
        links=[mapping[p] for p in paths]
        if loop:
            kind='four_bar'
            pairs=[(0,1,'A','A'),(1,2,'B','B'),(2,3,'C','C'),(0,3,'D','D')]
            commands=[[0],[75]]
        else:
            count=len(links)-1
            kind='serial_'+str(count)+'r'
            pairs=[(i,i+1,'B' if i else 'A','A') for i in range(count)]
            commands=[[0.]*count,[30.,-12.,18.,-8.,6.,-4.][:count]]
        edges=[dict(kind='revolute',first=links[a],second=links[b],first_axis='pub:Axis'+k,
                    second_axis='pub:Axis'+l,first_plane='pub:Seat'+(k if loop else 'A'),
                    second_plane='pub:Seat'+l,driven=not loop or k=='A') for a,b,k,l in pairs]
        mech=log['mechanism']=tool('kin_create_linkage',lease=lease,fixed=links[0],joints=edges)
        require(mech['info']['nb_dof']==len(commands[0]),'Wrong DOF')
        drives=[v/3 for v in commands[1]]
        log['pose']=tool('kin_drive_linkage',lease=lease,values=drives)
        trace=log['trace']=tool('kin_trace_points',lease=lease,commands=commands,max_step=3,
                               markers=[dict(component=links[2 if loop else -1],element='pub:Tracer')])
        require(math.dist(trace['restored'],drives)<1.e-5,'Wrong restore on a copied linkage')
        curve=log['curve']=tool('kin_create_trajectory_curve',lease=lease,trace_id=trace['trace_id'],
                                check_midpoints=True)
        log['independent_error_mm']=validate_files(trace,curve,kind,'spline',independent)
        print('Tilted copy',kind,'poses',trace['poses'],'oracle error mm',log['independent_error_mm'],flush=True)
    finally:
        log['finished']=tool('kin_finish_study',lease=lease)
    require(log['finished']['reopened'] and log['finished']['mechanism_verified'],'Copied study did not reopen')
    return log


def run(tool):
    results={}
    for loop in (True,False):
        with fixture(loop) as setup:
            doc=setup['document']
            results['source_'+('4r' if loop else 'serial')]=setup
            inventory=tool('kin_components',document=doc)
            paths=[i['path'] for i in inventory['items']]
            require(len(paths)==(4 if loop else 7) and inventory['unresolved']==0,'Source not loaded')
            for length in ([4] if loop else range(3,8)):
                key='four_bar' if loop else f'serial_{length-1}r'
                results[key]=exercise_copy(tool,doc,paths[:length],loop)
                require(tool('kin_components',document=doc)==inventory,'Source inventory changed')
    return results
