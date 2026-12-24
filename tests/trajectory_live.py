"""Registered Codex tests. Analytic curves here are independent oracles, never solver inputs."""
from __future__ import annotations

import cmath
import csv
import hashlib
import json
import math
from pathlib import Path

from live_mcp import ROOT, require


def expected(kind,values):
    """Evaluate published test fixture dimensions independently of the server and CATIA."""
    a = math.radians(values[0])
    if kind=='prismatic':
        return [[12.+values[0],0.,15.]]
    if kind=='revolute':
        return [[85.*math.cos(a),85.*math.sin(a),15.]]
    crank = cmath.rect(35.,a)
    if kind=='four_bar':
        bd = 120.-crank
        phi = cmath.phase(bd)+math.acos((105.**2+abs(bd)**2-80.**2)/(210.*abs(bd)))
    else:
        phi = math.acos((105.**2+85.**2-80.**2)/(210.*85.))+a+math.radians(values[1])
    tracer = crank+complex(52.5,4.)*cmath.exp(1j*phi)
    return [[crank.real/2,crank.imag/2,11.],[tracer.real,tracer.imag,19.]]


def reject(tool,log,case,key,**args):
    try:
        tool(key,**args)
    except ValueError:
        log.append(case)
        return
    raise AssertionError('Expected rejection: '+case)


def validate_files(trace,curve,kind,curvetype,oracle=expected,max_gap=.1):
    def existing(path):
        out=Path(path).resolve()
        require(out.is_relative_to(ROOT/'workspace') and out.is_file(),'Missing workspace evidence')
        return out
    evidence=json.loads(existing(trace['json']).read_text('utf8'))
    with existing(trace['csv']).open(encoding='utf-8-sig',newline='') as stream:
        rows=list(csv.DictReader(stream))
    samples=evidence['samples']
    count=len(trace['markers'])
    require(len(samples)==trace['poses'] and len(rows)==len(samples)*count,'Sample count')
    maximum=0.
    for k,s in enumerate(samples):
        calculated=oracle(kind,s['commands'])
        for j,(want,measured) in enumerate(zip(calculated,s['points'],strict=True)):
            actual=measured['xyz_mm']
            csvpoint=[float(rows[k*count+j][d+'_mm']) for d in 'xyz']
            require(actual==csvpoint,'CSV disagrees with JSON')
            maximum=max(maximum,math.dist(want,actual))
    require(maximum<=1.e-5,'Independent marker error '+str(maximum))
    if curve['midpoint_report']:
        checks=json.loads(existing(curve['midpoint_report']).read_text('utf8'))
        require(len(checks['samples'])==len(samples)-1,'Midpoint count')
        for a,b,c in zip(samples[:-1],samples[1:],checks['samples'],strict=True):
            half=[(lo+hi)/2. for lo,hi in zip(a['commands'],b['commands'],strict=True)]
            require(math.dist(half,c['commands'])<1.e-5,'Wrong half-step commands')
            for want,pt in zip(oracle(kind,half),c['points'],strict=True):
                require(math.dist(want,pt['xyz_mm'])<1.e-5,'Independent midpoint mismatch')
        measured=max(max(q['gap_mm']) for q in checks['samples'])
        require(measured==curve['max_midpoint_gap_mm'] and measured<max_gap,'Unexpected test fixture midpoint gap')
    else:
        require(curve['max_midpoint_gap_mm'] is None,'Missing midpoint evidence')
    require(curve['reopened'] and curve['study_pose_unchanged'],'Reopen check')
    require(not curve['associative_to_mechanism'],'Unexpected link to study')
    require(len(curve['curves'])==count and curve['max_error_mm']<2.e-4,'Curve verification')
    require(json.loads(existing(curve['report']).read_text('utf8'))==curve,'Curve report mismatch')
    require(hashlib.sha256(existing(curve['part']).read_bytes()).hexdigest()==curve['sha256'],
            'Saved part digest mismatch')
    for item in curve['curves']:
        require(item['kind']==curvetype and item['up_to_date'],'Unexpected native geometry')
        require(item['sample_count']==len(samples),'Point count mismatch')
        require(item['stored_points']==len(samples)-int(item['closed']),'Unexpected closure point')
        if curvetype in ('line','arc','circle'):
            delta=abs(samples[-1]['commands'][0]-samples[0]['commands'][0])
            length=delta if curvetype=='line' else 85.*math.radians(delta)
            require(abs(item['length_mm']-length)<1.e-5,'Native length vs analytic')
    return maximum


def exercise(tool,kind):
    multi=kind in ('four_bar','serial_2r')
    serial=kind=='serial_2r'
    study=tool('kin_create_study_example',kind=kind)
    lease=study.pop('lease')
    document=study['document']
    log=[]
    case=dict(study=study,rejections=log)
    fixed,moving=[it['path'] for it in study['components'][:2]]
    print('Registered study',kind,document,flush=True)
    try:
        if multi:
            spec=study['linkage_spec']
            bad=[dict(item) for item in spec['joints']]
            bad[1]['driven']=not bad[1]['driven']
            reject(tool,log,'wrong driving pattern','kin_create_linkage',lease=lease,fixed=fixed,joints=bad)
            bad=[dict(item) for item in spec['joints']]
            bad[1]['first_axis']='pub:AxisA'
            reject(tool,log,'misaligned axes','kin_create_linkage',lease=lease,fixed=fixed,joints=bad)
            require(tool('kin_list_mechanisms',document=document)['count']==0,'Rejected input changed product')
            case['mechanism']=tool('kin_create_linkage',lease=lease,**spec)
            require(tool('kin_create_linkage',lease=lease,**spec)['already_created'],'Unexpected duplicate')
            info=case['mechanism']['info']
            require((info['joints'],info['nb_dof'],info['commands'])==
                    ((2,2,2) if serial else (4,1,1)),'Wrong topology or degrees of freedom')
            reject(tool,log,'wrong drive count','kin_drive_linkage',lease=lease,values=[0,0,0])
            reject(tool,log,'wrong drive tool','kin_drive_joint',lease=lease,value=0)
            home=[14.,-8.] if serial else [15.]
            case['driven']=tool('kin_drive_linkage',lease=lease,values=home)
            markers=study['markers'][:2]
            commands=[[0,0],[60,30]] if serial else [[0],[360]]
            step=2 if serial else 3
            shape='spline'
        else:
            case['mechanism']=tool('kin_create_'+kind+'_joint',lease=lease,fixed=fixed,moving=moving,
                                   fixed_axis='pub:Axis',moving_axis='pub:Axis',
                                   fixed_plane='pub:Datum',moving_plane='pub:Datum')
            home=[15.]
            case['driven']=tool('kin_drive_joint',lease=lease,value=home[0])
            markers=[dict(component=moving,element='Datums/Tracer')]
            commands=[[0],[100 if kind=='prismatic' else 90]]
            step=2 if kind=='prismatic' else 3
            shape='line' if kind=='prismatic' else 'arc'
        args=dict(lease=lease,markers=markers,commands=commands,max_step=step)
        reject(tool,log,'stationary component','kin_trace_points',**{**args,'markers':[
            dict(component=fixed,element='pub:Tracer')]})
        reject(tool,log,'duplicate point','kin_trace_points',**{**args,'markers':[markers[0]]*2})
        reject(tool,log,'invalid vector','kin_trace_points',**{**args,'commands':[[0]*3,[1]*3]})
        reject(tool,log,'oversize trajectory','kin_trace_points',**{**args,'max_step':.0001})
        reject(tool,log,'unknown trace','kin_create_trajectory_curve',lease=lease,trace_id='0'*12)
        trace=case['trace']=tool('kin_trace_points',**args)
        require(trace['poses']==1+int(commands[-1][0]/step),'Wrong main series')
        require(math.dist(trace['initial'],home)<1e-5 and math.dist(trace['restored'],home)<1e-5,
                'Nonzero pose not restored')
        if multi:
            require(trace['max_hinge_closure_error_mm']<1.e-5,'Open hinge')
        curve=case['curve']=tool('kin_create_trajectory_curve',lease=lease,trace_id=trace['trace_id'],
                                 check_midpoints=True)
        require(curve['midpoint_report'],'Expected additional native measurements')
        require(all(q['closed']==(kind=='four_bar') for q in curve['curves']),'Wrong closure')
        case['independent_error_mm']=validate_files(trace,curve,kind,shape)
        if serial:
            # Deliberately undersample the same path. A point only at each end and one in the
            # middle should produce a measurable gap at validation poses on this example.
            coarse=tool('kin_trace_points',**{**args,'max_step':30})
            out=tool('kin_create_trajectory_curve',lease=lease,trace_id=coarse['trace_id'],check_midpoints=True)
            case['coarse']=dict(trace=coarse,curve=out,
                                independent_error_mm=validate_files(coarse,out,kind,shape,max_gap=20.))
            print('Coarse vs fine midpoint gap mm',out['max_midpoint_gap_mm'],curve['max_midpoint_gap_mm'])
            require(out['max_midpoint_gap_mm']>curve['max_midpoint_gap_mm']+.001,'Midpoint check lacks sensitivity')
        if kind=='revolute':
            for key,end,expected_type in [('reverse_major',-270,'arc'),('full_circle',360,'circle')]:
                other=tool('kin_trace_points',lease=lease,markers=markers,commands=[[0],[end]],max_step=10)
                out=tool('kin_create_trajectory_curve',lease=lease,trace_id=other['trace_id'])
                case[key]=dict(trace=other,curve=out,independent_error_mm=validate_files(other,out,kind,expected_type))
            back=tool('kin_trace_points',lease=lease,markers=markers,commands=[[0],[8],[0]])
            reject(tool,log,'reversing drive','kin_create_trajectory_curve',lease=lease,trace_id=back['trace_id'])
        values=tool('kin_inspect',document=document)['values']
        require(math.dist(values,home)<1.e-5,'Nonzero pose changed during export')
        case['restored']=tool('kin_restore',lease=lease)
        print('Measured',kind,trace['poses'],'poses, oracle error',case['independent_error_mm'],
              'curve check',curve['max_error_mm'],'midpoints',curve['max_midpoint_gap_mm'],curve['part'],flush=True)
    finally:
        case['finished']=tool('kin_finish_study',lease=lease)
    require(case['finished']['mechanism_verified'] and case['finished']['reopened'],'Study did not reopen')
    reject(tool,log,'expired lease','kin_create_trajectory_curve',lease=lease,trace_id=trace['trace_id'])
    return case
