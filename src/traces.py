"""Native mechanism samples with independently measured assembly points, no synthetic rates."""
from __future__ import annotations

import csv
import hashlib
import json
import math
import uuid

import b32_native as n
import geometry as g
import joints
import linkages
from session import checked_folder, sha
from sweeps import csv_text

MAX_MARKERS = 8
MAX_POSES = 361
MAX_READINGS = 1444
POINT_TOL = 2.e-5


def home_commands(meta):
    return meta['home_commands'] if meta['kind'] in ('linkage','adjustable') else [meta['home_command']]


def validate_commands(meta, values):
    if meta['kind']=='linkage':
        return linkages.vector(meta,values)
    if not isinstance(values, (list,tuple)) or len(values)!=1:
        raise ValueError('Use a one-element list per pose for a single drive')
    return [joints.scalar(values[0],meta['kind'])]


def grid(meta, commands, max_step):
    """Preserve command waypoints and interpolate all drives together."""
    if not 2<=len(commands)<=MAX_POSES:
        raise ValueError('Use 2..361 command vectors')
    if not math.isfinite(max_step) or max_step<=0 or max_step>30:
        raise ValueError('Use a step greater than zero and at most 30 degrees or mm')
    rows=[validate_commands(meta,commands[0])]
    for x in commands[1:]:
        target=validate_commands(meta,x)
        start=rows[-1]
        distance=max(abs(b-a) for a,b in zip(start,target,strict=True))
        if not distance:
            raise ValueError('Adjacent command vectors must differ')
        if distance/max_step>MAX_POSES:
            raise ValueError('Trace exceeds the sample budget')
        steps=max(1,math.ceil(distance/max_step))
        if len(rows)+steps>MAX_POSES:
            raise ValueError('Limit 361 poses. Shorten the trace or increase max_step.')
        for k in range(1,steps):
            rows.append([a+(b-a)*k/steps for a,b in zip(start,target,strict=True)])
        rows.append(target)
    return rows


def read_pose(app,doc,meta,values):
    if meta['kind']=='linkage':
        return linkages.solve(app,doc,meta,values)
    row=joints.sample(app,doc,meta,values[0])
    return dict(commands=[row['command']],unit=row['unit'],
                placements={meta['moving']:row['placement']},max_closure_error_mm=None)


def restore(app,doc,meta,values,items):
    result=read_pose(app,doc,meta,values)
    n.near(result['commands'],values,1.e-5)
    for item in items:
        n.near(n.placement(item.instance),item.pose,joints.POSE_TOL)
    return result


def resolve_markers(doc,items,meta,markers):
    if not 1<=len(markers)<=MAX_MARKERS:
        raise ValueError('Request 1..8 moving point selectors')
    moving=set(meta['links'][1:]) if meta['kind']=='linkage' else {meta['moving']}
    seen=set()
    out=[]
    for entry in markers:
        if entry['component'] not in moving:
            raise ValueError('A trace point must belong to a moving member')
        comp=g.choose(items,entry['component'])
        ref=g.resolve(doc,comp,entry['element'],'point')
        if ref.row['resolved'] in seen:
            raise ValueError('Each marker must be unique')
        seen.add(ref.row['resolved'])
        out.append((comp,ref))
    return out


def save_data(directory,report):
    path=directory/'trace.json'
    with path.open('x',encoding='utf8') as file:
        json.dump(report,file,ensure_ascii=False,allow_nan=False,indent=2)
    with (directory/'trace.csv').open('x',encoding='utf-8-sig',newline='') as file:
        writer=csv.writer(file)
        header=[f'drive_{i+1}_{report["unit"]}' for i in range(len(report['initial']))]
        writer.writerow(['step',*header,'marker','component','element','x_mm','y_mm','z_mm',
                         'marker_error_mm','max_hinge_closure_error_mm'])
        for k,row in enumerate(report['samples']):
            for i,(mark,pt) in enumerate(zip(report['markers'],row['points'],strict=True),1):
                writer.writerow([k,*row['commands'],i,csv_text(mark['component']),csv_text(mark['element']),
                                 *pt['xyz_mm'],pt['error_mm'],row['max_closure_error_mm']])
    return path


def midpoints(rows):
    """Independent validation poses between recorded commands, never interpolated XYZ points."""
    return [[(x+y)*.5 for x,y in zip(a['commands'],b['commands'],strict=True)]
            for a,b in zip(rows,rows[1:])]


def observe(app,doc,meta,items,markers,series):
    if not 1<=len(series)<=MAX_POSES or len(markers)*len(series)>MAX_READINGS:
        raise ValueError('Limit 1444 marker readings. Reduce the point or pose count.')
    targets=resolve_markers(doc,items,meta,markers)
    n.same_doc(app,doc)
    before=validate_commands(meta,n.values(n.get_mechanism(doc)))
    spa=doc.GetWorkbench('SPAWorkbench')
    rows=[]
    worst_marker=0.
    worst_closure=None
    try:
        for values in series:
            pose=read_pose(app,doc,meta,values)
            hits=[]
            for comp,ref in targets:
                measure=spa.GetMeasurableInContext(ref.ref,comp.instance)
                xyz=n.output(measure,'GetPoint',3)
                predicted=g.point(pose['placements'][comp.path],ref.row['local']['origin_mm'])
                error=math.dist(xyz,predicted)
                if not math.isfinite(error) or error>POINT_TOL:
                    raise RuntimeError('SPA marker disagrees with the solved placement')
                worst_marker=max(worst_marker,error)
                hits.append(dict(xyz_mm=xyz,error_mm=error))
            if pose['max_closure_error_mm'] is not None:
                worst_closure=max(worst_closure or 0.,pose['max_closure_error_mm'])
            rows.append(dict(pose,points=hits))
    finally:
        restored=restore(app,doc,meta,before,items)
    return rows,dict(initial=before,restored=restored['commands'],poses=len(rows),
                     max_marker_error_mm=worst_marker,max_hinge_closure_error_mm=worst_closure),[
                         ref.row for _,ref in targets]


def record(app,doc,sp,items,markers,commands,max_step):
    meta=sp['joint']
    series=grid(meta,commands,max_step)
    rows,stats,references=observe(app,doc,meta,items,markers,series)
    uid=uuid.uuid4().hex[:12]
    summaries=[]
    for j,mark in enumerate(markers):
        pts=[r['points'][j]['xyz_mm'] for r in rows]
        summaries.append(dict(**mark,first_mm=pts[0],last_mm=pts[-1],
                             polygonal_length_mm=sum(math.dist(a,b) for a,b in zip(pts,pts[1:]))))
    directory=checked_folder(sp['folder'])/('trace_'+uid)
    directory.mkdir(exist_ok=False)
    checked_folder(directory)
    result=dict(trace_id=uid,source_study=doc.Name,kind=meta['kind'],form=meta.get('form'),
                unit=meta['unit'],max_step=max_step,markers=markers,summary=summaries,**stats,
                coordinates='Assembly frame in mm. Drive values, not elapsed time.')
    path=save_data(directory,dict(result,samples=rows,references=references))
    sp.setdefault('traces',{})[uid]=(path,sha(path))
    return dict(result,directory=str(directory),csv=str(directory/'trace.csv'),json=str(path))


def load_owned(sp,uid):
    """Lookup only traces produced in this exact live study. No caller-supplied paths."""
    record=sp.get('traces',{}).get(uid)
    if not record:
        raise PermissionError('Unknown trace for this study. Run kin_trace_points first.')
    path,digest=record
    if checked_folder(path.parent).parent!=sp['folder'] or sha(path)!=digest:
        raise PermissionError('The selected trace changed. No CAD output created.')
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=digest:
        raise PermissionError('Trace changed during read')
    data=json.loads(raw)
    if data['source_study']!=sp['name'] or data['trace_id']!=uid:
        raise PermissionError('Trace and study identity mismatch')
    return path.parent,data
