"""Real MCP integration tests. Use --live on a quiet, licensed B32 session. No COM in this client."""
from __future__ import annotations

import argparse
import asyncio
import json
import math
from pathlib import Path
import time

from live_mcp import ROOT,client,call,negative,require


def close_enough(a,b,tolerance=1e-5):
    require(abs(a-b)<=tolerance,f'{a} vs {b}')


async def exercise(conn,kind,record,capture):
    prismatic=kind=='prismatic'
    spec=await call(conn,'kin_create_study_example',kind=kind)
    lease=spec.pop('lease')
    document=spec['document']
    row={'assembly':spec}
    record[kind]=row
    base,moving,stop=[item['path'] for item in spec['components']]
    joint_tool='kin_create_'+kind+'_joint'
    print('Study',kind,document,flush=True)
    try:
        inventory=await call(conn,'kin_components',document=document)
        require(inventory['total']==3 and inventory['unresolved']==0,'Unresolved components')
        row['inventory']=inventory
        row['elements']=await call(conn,'kin_geometry_catalog',document=document,component=moving)
        for who,entry,geometry in [(base,'pub:Axis','line'),(moving,'Datums/FollowAxis','line'),
                                    (moving,'origin:XY','plane'),(base,'pub:Datum','plane'),
                                    (moving,'Datums/Tracer','point')]:
            item=await call(conn,'kin_resolve_reference',document=document,component=who,element=entry)
            require(item['world']['geometry']==geometry,'Resolved wrong geometry')
        await negative(conn,record,'kin_resolve_reference',kind+':unknown_instance',
                       document=document,component='wrong.1',element='pub:Axis')
        await negative(conn,record,'kin_resolve_reference',kind+':bad_path',
                       document=document,component=moving,element='../FollowAxis')
        await negative(conn,record,'kin_prepare_assembly',kind+':nested_write_blocked',
                       document=document,components=[base,moving])
        await negative(conn,record,'kin_motion_clash',kind+':empty_motion',
                       lease=lease,values=[])
        await negative(conn,record,'kin_drive_joint',kind+':missing_joint',lease=lease,value=1.)
        await negative(conn,record,'kin_check_clash',kind+':same_pair',lease=lease,first=base,second=base)
        cmd=dict(lease=lease,fixed=base,moving=moving,
                 fixed_axis='pub:Axis',moving_axis='Datums/FollowAxis',
                 fixed_plane='origin:XY' if prismatic else 'Frame/Bearing',
                 moving_plane='pub:Datum',marker='Datums/Tracer')
        await negative(conn,record,joint_tool,kind+':wrong_plane',
                       **{**cmd,'fixed_plane':'origin:YZ'})
        await negative(conn,record,joint_tool,kind+':point_as_line',
                       **{**cmd,'moving_axis':'Datums/Tracer'})
        require((await call(conn,'kin_list_mechanisms',document=document))['count']==0,'Rejected add left a mechanism')
        joint=await call(conn,joint_tool,**cmd)
        require(joint['info']['nb_dof']==1 and joint['info']['commands']==1,'Bad DOF')
        row['joint']=joint
        again=await call(conn,joint_tool,**cmd)
        require(again['already_created'],'Failed idempotence')
        await negative(conn,record,joint_tool,kind+':changed_inputs',**{**cmd,'marker':None})
        await negative(conn,record,'kin_motion_clash',kind+':self',lease=lease,values=[0,20],against=[moving])
        await negative(conn,record,'kin_motion_clash',kind+':bad_step',lease=lease,values=[0,20],max_step=0)
        await negative(conn,record,'kin_motion_clash',kind+':unbounded',lease=lease,values=[0,30],max_step=.001)
        await negative(conn,record,'kin_motion_clash',kind+':capture_limit',lease=lease,values=[0.,80.],max_step=1.,capture=True)
        await negative(conn,record,'kin_motion_clash',kind+':duplicate_target',lease=lease,values=[0.,4.],against=[stop,stop])
        await negative(conn,record,'kin_drive_joint',kind+':wrong_lease',lease='a'*32,value=12.)
        row['static']=[]
        qa=[(0.,'clear'),(49.,'clearance'),(50.,'contact'),(51.,'clash'),(60.,'clash'),(100.,'clear')] if prismatic else [
            (0.,'clear'),(30.,'clearance'),(45.,'clash'),(60.,'clearance'),(90.,'clear')]
        for x,state in qa:
            pose=await call(conn,'kin_drive_joint',lease=lease,value=x)
            event=await call(conn,'kin_check_clash',lease=lease,first=moving,second=stop,clearance_mm=2.)
            require(event['state']==state,str((x,state,event)))
            point=[12+x,0.,15.] if prismatic else [85*math.cos(math.radians(x)),85*math.sin(math.radians(x)),15.]
            require(math.dist(point,pose['marker_mm'])<1.e-5,'Wrong world point')
            if prismatic:
                close_enough(event['gap_mm'],max(50.-x,x-88.,0.))
            row['static'].append(dict(command=x,event=event,measured=pose['marker_mm']))
        await call(conn,'kin_drive_joint',lease=lease,value=15.)
        path=[0.,46.,47.,48.,49.,50.,51.,52.,86.,87.,88.,89.,90.,100.] if prismatic else [0.,90.]
        main=await call(conn,'kin_motion_clash',lease=lease,values=path,
                        against=[stop],clearance_mm=2.,max_step=2. if prismatic else 3.,
                        refine_to=.01,capture=capture)
        row['scan']=main
        require(main['threshold_count']==6 and main['all_thresholds_refined'],'Incorrect transition count')
        impact=next(t for t in main['thresholds'] if t['event']=='native_clash' and t['transition']=='entry')
        require(impact['states'][0]!='clash' and impact['states'][1]=='clash','Invalid DMU bracket')
        require(main['summary'][0]['first_native_clash'] is not None,'No observed clash')
        close_enough(main['restored'],15.)
        info=await call(conn,'kin_inspect',document=document)
        close_enough(info['values'][0],15.)
        directory=Path(main['directory'])
        require(directory.resolve().is_relative_to(ROOT/'workspace'),'Unexpected folder')
        rows=json.loads((directory/'scan.json').read_text(encoding='utf8'))['samples']
        require(len(rows)==main['samples'] and (directory/'scan.csv').exists(),'Missing evidence')
        if capture:
            frames=[(directory/r['frame']).read_bytes() for r in rows]
            require(all(data.startswith(b'\x89PNG') for data in frames),'Bad image')
            require(len(set(frames))==len(frames),'Duplicate viewer frames')
        expected=50 if prismatic else math.degrees(math.acos(10/math.hypot(43,52))-math.atan2(52,43))
        edge=next(t for t in main['thresholds'] if t['event']=='zero_gap' and t['transition']=='entry')
        require(edge['commands'][0]-.0001<=expected<=edge['commands'][1]+.0001,'First-touch estimate inconsistent with analytical prediction')
        row['theoretical_first_touch']=expected
        multi=await call(conn,'kin_motion_clash',lease=lease,values=[90.,45.,0.],clearance_mm=1.)
        require(len(multi['summary'])==2,'Did not check all obstacles')
        require(multi['maximum_grid_interval']<=2.000001,'Default step exceeded')
        require(multi['summary'][1]['first_native_clash'] is not None,'Missed obstacle on reverse travel')
        row['multi']=multi
        home=await call(conn,'kin_restore',lease=lease)
        close_enough(home['command'],0.)
        print('Validated',kind,main['summary'][0],edge['commands'],flush=True)
    finally:
        row['finished']=await call(conn,'kin_finish_study',lease=lease)
    require(row['finished']['mechanism_verified'] and row['finished']['reopened'],'Study not reopened')
    await negative(conn,record,'kin_drive_joint',kind+':expired_lease',lease=lease,value=0.)


async def main(opts):
    async with client(opts.pwsh) as (conn,meta):
        if not opts.live:
            return
        record={'server':meta,'rejections':[],'capabilities':await call(conn,'kin_capabilities')}
        for k in ('revolute','prismatic'):
            await exercise(conn,k,record,opts.frames)
        record['passed']=True
        output=ROOT/'workspace'/('acceptance_'+str(time.time_ns())+'.json')
        with output.open('x',encoding='utf8') as f:
            json.dump(record,f,ensure_ascii=False,indent=2,allow_nan=False)
        print('PASS',len(record['rejections']),'guard cases',output,flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--live',action='store_true')
    parser.add_argument('--pwsh',action='store_true')
    parser.add_argument('--frames',action='store_true')
    asyncio.run(main(parser.parse_args()))
