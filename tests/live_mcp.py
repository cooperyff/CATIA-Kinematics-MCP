"""End-to-end stdio checks. The client never imports COM. --live creates new CATIA fixtures."""
from __future__ import annotations

import argparse
import asyncio
from contextlib import asynccontextmanager
import csv
from datetime import datetime
import json
import math
import shutil
from pathlib import Path
import sys

from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT=Path(__file__).resolve().parents[1]
TOOLS={'kin_capabilities','kin_create_demo','kin_list_mechanisms','kin_inspect',
       'kin_read_pose','kin_drive','kin_sweep','kin_restore','kin_finish_demo',
       'kin_components','kin_geometry_catalog','kin_resolve_reference','kin_create_study_example',
       'kin_prepare_assembly','kin_create_revolute_joint','kin_create_prismatic_joint',
       'kin_drive_joint','kin_check_clash','kin_motion_clash','kin_finish_study',
       'kin_create_linkage','kin_drive_linkage','kin_trace_points','kin_create_trajectory_curve',
       'kin_insert_trajectory','kin_trajectory_visibility','kin_drive_existing','kin_trace_existing',
       'kin_existing_trajectory_visibility','kin_play_existing','kin_create_motion_law',
       'kin_create_simulation','kin_run_simulation','kin_create_replay','kin_play_replay',
       'kin_create_adjustable_four_bar','kin_set_crank_length'}


def require(flag,msg):
    if not flag:
        raise AssertionError(msg)


def configuration(use_ps=True):
    if use_ps:
        command=shutil.which('pwsh.exe')
        if not command:
            raise RuntimeError('PowerShell 7 not found. Use the default direct Python mode.')
        args=['-NoLogo','-NoProfile','-NonInteractive','-File',str(ROOT/'run_server.ps1')]
    else:
        command=sys.executable
        args=['-E','-s','-B','-X','utf8','-u',str(ROOT/'src/server.py')]
    return StdioServerParameters(command=command,args=args,cwd=str(ROOT))


@asynccontextmanager
async def client(use_ps=False):
    async with stdio_client(configuration(use_ps)) as streams:
        async with ClientSession(*streams,read_timeout_seconds=100.) as conn:
            init=await conn.initialize()
            names={tool.name for tool in (await conn.list_tools()).tools}
            require(names==TOOLS,'Tool list mismatch')
            print('MCP',init.server_info.name,init.server_info.version,'tools',len(names),flush=True)
            yield conn,dict(name=init.server_info.name,version=init.server_info.version,
                            protocol=init.protocol_version,tools=sorted(names))


async def call(conn,name,**params):
    answer=await conn.call_tool(name,params)
    if answer.is_error or answer.structured_content is None:
        raise RuntimeError(name+' '+str(answer.content)[:1000])
    return answer.structured_content


async def negative(conn,report,name,case,**params):
    answer=await conn.call_tool(name,params)
    require(answer.is_error,"Expected rejection of "+case)
    report['rejections'].append(case)


async def test_fixture(conn,report,kind,frames):
    demo=await call(conn,'kin_create_demo',kind=kind)
    lease=demo.pop('lease')
    document=demo['document']
    print('created',document,flush=True)
    result={'creation':demo}
    report[kind]=result
    try:
        result['listing']=await call(conn,'kin_list_mechanisms',document=document)
        require(result['listing']['count']==1,'Wrong mechanism count')
        snap=await call(conn,'kin_inspect',document=document)
        info=snap['mechanism']
        result['inspection']=snap
        target_dof=1 if kind=='hinge' else 2
        require(info['nb_dof']==target_dof and info['commands']==target_dof,'Unexpected DOF or commands')
        require(info['joints']==1 and info['products']==2,'Unexpected joint/part counts')
        mover,=[i for i,k in enumerate(info['members'],1) if k!=info['fixed']]
        await negative(conn,report,'kin_read_pose',kind+':wrong_document',document='not-the-assembly.CATProduct',member=mover)
        await negative(conn,report,'kin_drive',kind+':wrong_lease',lease='0'*32,angle_deg=30)
        await negative(conn,report,'kin_drive',kind+':out_of_bounds',lease=lease,angle_deg=112)
        await negative(conn,report,'kin_drive',kind+':bool_as_angle',lease=lease,angle_deg=True)
        await negative(conn,report,'kin_create_demo',kind+':second_demo',kind=kind)
        if kind=='hinge':
            await negative(conn,report,'kin_drive','hinge:stroke',lease=lease,angle_deg=0,stroke_mm=1.)
            await negative(conn,report,'kin_sweep','hinge:too_many_captures',lease=lease,angles_deg=list(range(50)),capture=True)
        args={'lease':lease,'angle_deg':-15. if kind=='hinge' else 30.,'stroke_mm':0. if kind=='hinge' else 4.}
        driven=await call(conn,'kin_drive',**args)
        result['driven']=driven
        event=await call(conn,'kin_check_clash',lease=lease,first=info['members'][0],
                         second=info['members'][1],clearance_mm=2.)
        result['clearance_check']=event
        require(abs(event['gap_mm']-(.25 if kind=='hinge' else 1.))<1.e-5,'Wrong legacy part clearance')
        pose=await call(conn,'kin_read_pose',document=document,member=mover)
        result['pose']=pose
        require(not pose['fixed'] and pose['motion'] is not None,'Missing solved motion')
        require(abs(pose['placement'][11]-args['stroke_mm'])<1e-6,'Translation mismatch')
        require(abs(math.degrees(math.atan2(pose['placement'][1],pose['placement'][0]))-args['angle_deg'])<1e-6,
                'Matrix angle mismatch')
        neg=await call(conn,'kin_sweep',lease=lease,angles_deg=[-15.,0.,25.],stroke_mm=args['stroke_mm'])
        require(neg['restore_commands']==driven['native_commands'],'Sweep did not preserve nonzero starting state')
        result['nonzero_restore']=neg
        home=await call(conn,'kin_restore',lease=lease)
        require(abs(home['actual_deg'])<1e-6 and abs(home['stroke_mm'])<1e-6,'Not at zero')
        result['restored']=home
        if kind=='hinge':
            angles=list(range(0,91,3)) if frames else [0,30,60,90]
            stroke=0.
        else:
            angles=[0,15,30,45]
            stroke=10.
        swept=await call(conn,'kin_sweep',lease=lease,angles_deg=angles,stroke_mm=stroke,
                         capture=bool(frames and kind=='hinge'))
        result['sweep']=swept
        folder=Path(swept['directory']).resolve()
        require(folder.is_relative_to(ROOT/'workspace'),'outside workspace')
        rows=json.loads((folder/'measures.json').read_text(encoding='utf8'))['samples']
        with (folder/'measures.csv').open(encoding='utf-8-sig') as f:
            require(len(list(csv.DictReader(f)))==len(angles),'Bad CSV')
        require(len(rows)==len(angles),'Bad row count')
        for target,row in zip(angles,rows,strict=True):
            r=math.radians(target)
            radius,z=(100.,13.) if kind=='hinge' else (5.,28.+stroke)
            require(math.dist(row['spa_mm'],[radius*math.cos(r),radius*math.sin(r),z])<1e-5,'SPA mismatch')
            if swept['frames']:
                image=folder/row['frame']
                require(image.read_bytes()[:8]==b'\x89PNG\r\n\x1a\n','Bad PNG')
        print('sweep',kind,len(rows),'max mm',swept['max_error_mm'],flush=True)
    finally:
        result['finished']=await call(conn,'kin_finish_demo',lease=lease)
        require(result['finished']['reopened'] and result['finished']['checked_zero'],'Reopen failed')
    await negative(conn,report,'kin_drive',kind+':revoked_lease',lease=lease,angle_deg=0)
    print('closed and reopened successfully',kind,flush=True)


async def run(args):
    async with client(args.pwsh) as (conn,meta):
        if not args.live:
            return
        report={'server':meta,'transport':'pwsh' if args.pwsh else 'direct',
                'tested_at':datetime.now().astimezone().isoformat(timespec='seconds'),'rejections':[]}
        report['capabilities']=await call(conn,'kin_capabilities')
        print('authorized',report['capabilities']['catia']['authorized'],flush=True)
        for kind in ('hinge','cylinder'):
            await test_fixture(conn,report,kind,args.frames)
        report['passed']=True
        folder=ROOT/'workspace'
        path=folder/('live_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f')+'.json')
        with path.open('x',encoding='utf8') as out:
            json.dump(report,out,ensure_ascii=False,indent=2,allow_nan=False)
        print('PASS',len(report['rejections']),'rejections',path,flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--live',action='store_true',help='drive two new real CATIA test assemblies')
    parser.add_argument('--frames',action='store_true',help='record 31 frames in CATIA (requires --live)')
    parser.add_argument('--pwsh',action='store_true',help='use the optional PowerShell 7 wrapper')
    asyncio.run(run(parser.parse_args()))
