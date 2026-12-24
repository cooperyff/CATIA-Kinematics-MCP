"""Discrete path checks, optional gap-crossing bisection, and evidence files."""
from __future__ import annotations

from collections import Counter
import csv
import json
import math
import uuid

import b32_native as n
import clashes as cl
import frames
import joints

DEFAULT_STEP = 2.0  # degrees for a hinge, mm for a slide


def requested_grid(values,kind,max_step):
    if not 2<=len(values)<=361:
        raise ValueError('Provide 2 to 361 command values')
    if max_step is None:
        max_step=DEFAULT_STEP
    if not math.isfinite(max_step) or max_step<=0:
        raise ValueError('max_step must be positive')
    grid=[joints.scalar(values[0],kind)]
    for target in values[1:]:
        x=joints.scalar(target,kind)
        prev=grid[-1]
        if x==prev:
            raise ValueError('Consecutive commands must be different')
        ratio=abs(x-prev)/max_step
        if ratio>360:
            raise ValueError('Too many interpolated commands. Maximum 361.')
        count=max(1,math.ceil(ratio))
        if len(grid)+count>361:
            raise ValueError('Too many interpolated commands. Maximum 361.')
        grid.extend(prev+(x-prev)*i/count for i in range(1,count))
        grid.append(x)
    return grid


def csv_text(s):
    """Keep a CSV field that could be a spreadsheet formula as plain text."""
    return "'"+s if s.lstrip().startswith(('=','+','-','@')) else s


def write_files(folder,report):
    with (folder/'scan.json').open('x',encoding='utf8') as f:
        json.dump(report,f,ensure_ascii=False,indent=2,allow_nan=False)
    with (folder/'scan.csv').open('x',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f)
        w.writerow(['step','command','unit','measured_delta','moving','against','gap_mm',
                    'state','native_types','native_values_mm','marker_x','marker_y','marker_z','frame','warning'])
        for i,row in enumerate(report['samples']):
            for event in row['pairs']:
                w.writerow([i,row['command'],row['unit'],row['measured_delta'],
                            csv_text(event['first']),csv_text(event['second']),event['gap_mm'],
                            event['state'],'|'.join(c['type'] for c in event['native']),
                            '|'.join(str(c['raw_value_mm']) for c in event['native']),
                            *row.get('marker_mm',['','','']),row.get('frame',''),event.get('warning','')])


def summarize(rows,idx):
    hits=[row['pairs'][idx] for row in rows]
    lowest=min(range(len(rows)),key=lambda i:hits[i]['gap_mm'])
    def first(predicate):
        return next((r['command'] for r,h in zip(rows,hits,strict=True) if predicate(h)),None)
    return dict(first=hits[0]['first'],second=hits[0]['second'],
                counts=dict(Counter(h['state'] for h in hits)),
                warnings=dict(Counter(h['warning'] for h in hits if h.get('warning'))),
                minimum_sampled_gap_mm=hits[lowest]['gap_mm'],min_at=rows[lowest]['command'],
                first_not_clear=first(lambda h:h['state']!='clear'),
                first_zero_gap=first(lambda h:h['gap_mm']<=cl.GAP_EPS),
                first_native_clash=first(lambda h:h['state']=='clash'))


def refine(rows,threshold,resolution,evaluate,budget=96):
    """Bisect only observed threshold changes. Endpoint equality never certifies a swept volume."""
    if not math.isfinite(resolution) or resolution<=0:
        raise ValueError('Resolution must be finite and positive')
    probes={}
    brackets=[]
    limits=[('zero_gap',lambda hit:hit['gap_mm']<=cl.GAP_EPS),
            ('native_clash',lambda hit:hit['state']=='clash')]
    if threshold>cl.GAP_EPS:
        limits.append(('clearance',lambda hit:hit['gap_mm']<threshold))
    for left,right in zip(rows,rows[1:]):
        for j,(aa,bb) in enumerate(zip(left['pairs'],right['pairs'],strict=True)):
            for label,criterion in limits:
                a,b=left,right
                inside=criterion(aa)
                if inside==criterion(bb):
                    continue
                while abs(a['command']-b['command'])>resolution:
                    mid=(a['command']+b['command'])/2.
                    if mid in (a['command'],b['command']):
                        break
                    if mid not in probes:
                        if len(probes)>=budget:
                            break
                        probes[mid]=evaluate(mid)
                    point=probes[mid]
                    if criterion(point['pairs'][j])==inside:
                        a=point
                    else:
                        b=point
                brackets.append(dict(against=aa['second'],event=label,transition='exit' if inside else 'entry',
                                     commands=[a['command'],b['command']],
                                     gap_mm=[a['pairs'][j]['gap_mm'],b['pairs'][j]['gap_mm']],
                                     states=[a['pairs'][j]['state'],b['pairs'][j]['state']],
                                     resolved=abs(a['command']-b['command'])<=resolution))
    return brackets,list(probes.values())


def scan(app,doc,meta,folder,components,values,clearance,max_step,resolution,capture):
    kind=meta['kind']
    commands=requested_grid(values,kind,max_step)
    if capture and len(commands)>61:
        raise ValueError('At most 61 frames per captured scan')
    if len(commands)*len(components)>1250:
        raise ValueError('Use fewer pairs or a coarser grid')
    if resolution is not None and (not math.isfinite(resolution) or resolution<=0):
        raise ValueError('Invalid refinement resolution')
    n.same_doc(app,doc)
    saved=n.values(n.get_mechanism(doc))[0]
    joints.scalar(saved,kind)
    directory=folder/('scan_'+uuid.uuid4().hex[:10])
    directory.mkdir(exist_ok=False)
    view=None
    result=dict(document=doc.Name,kind=kind,unit=meta['unit'],input_values=values,
                max_step=max_step if max_step is not None else DEFAULT_STEP,
                maximum_grid_interval=max(abs(a-b) for a,b in zip(commands,commands[1:])),
                initial=saved,clearance_mm=clearance,requested_resolution=resolution,
                gap_epsilon_mm=cl.GAP_EPS,
                interpretation='Discrete samples. SPA zero gap includes overlap. Native DMU clash values are approximate.',
                samples=[],thresholds=[],extra_samples=[])
    try:
        with cl.checking(app,doc,components,clearance) as checks:
            def evaluate(x):
                row=joints.sample(app,doc,meta,x)
                row['pairs']=[test.check() for test in checks]
                row['state']=max((v['state'] for v in row['pairs']),key=cl.RANK.get)
                return row
            if capture:
                view=app.ActiveWindow.ActiveViewer
                if min(view.Width,view.Height)<440:
                    raise RuntimeError('Enlarge or restore the CATIA window to capture usable viewer frames')
                view.RenderingMode=1
                view.Reframe()
                if meta.get('example')==kind:
                    frames.example_camera(view,kind,commands)
                view.Update()
            for i,x in enumerate(commands):
                row=evaluate(x)
                if capture:
                    if directory.resolve()!=directory:
                        raise PermissionError("Invalid output directory")
                    row['frame']=frames.capture(app,doc,view,directory,i)
                result['samples'].append(row)
            if resolution is not None:
                result['thresholds'],result['extra_samples']=refine(
                    result['samples'],clearance,resolution,evaluate,budget=min(144,512//len(components)))
    finally:
        result['restored']=joints.sample(app,doc,meta,saved)
        n.near([result['restored']['command']],[saved])
    result['summary']=[summarize(result['samples'],i) for i in range(len(components))]
    if directory.resolve()!=directory:
        raise PermissionError('Output folder changed')
    write_files(directory,result)
    return dict(directory=str(directory),samples=len(commands),extra_samples=len(result['extra_samples']),
                maximum_grid_interval=result['maximum_grid_interval'],
                summary=result['summary'],unit=meta['unit'],restored=result['restored']['command'],
                thresholds=result['thresholds'][:24],threshold_count=len(result['thresholds']),
                all_thresholds_refined=(all(t['resolved'] for t in result['thresholds'])
                                        if resolution and result['thresholds'] else None),
                note='Main grid counts only. Check scan.json for refinement probes. This is not a continuous collision guarantee.')
