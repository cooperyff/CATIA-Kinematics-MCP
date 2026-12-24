"""End-to-end nested assembly tests for codex_live.py --studies.
COM creates only the source fixture. All reference, study, joint, drive and clash calls go via Codex.
"""
import math
from pathlib import Path

from live_mcp import require, ROOT


def check_one(tool,kind):
    from nested_source import source,world
    slide=kind=='prismatic'
    report={}
    with source(kind) as setup:
        report['input']=setup
        document=setup['source']
        inventory=tool('kin_components',document=document)
        report['input_occurrences']=inventory
        require(inventory['unresolved']==0 and inventory['total']==3,'Loading nested source')
        parts=[item['path'] for item in inventory['items']]
        require(all('/' in s for s in parts[:2]) and '/' not in parts[2],'Expected two hierarchy levels')
        report['catalog']=tool('kin_geometry_catalog',document=document,component=parts[1])
        require(any(i['element']=='root_pub:WingPoint' for i in report['catalog']['items']),'Root marker missing')
        report['root_references']=[]
        for comp,element in zip(parts[:2],('root_pub:HousingAxis','PivotFeatures/BoreLine'),strict=True):
            data=tool('kin_resolve_reference',document=document,component=comp,element=element)
            report['root_references'].append(data)
            require(math.dist(data['world']['origin_mm'],world(0,0,0))<1e-5,'Incorrect eccentric pivot')
            require(math.dist(data['world']['axis'],[.8,.6,0] if slide else [-.6,.8,0])<1e-6,
                    'Incorrect tilted axis')
        # Pass components in a different order than their source tree.
        names=['root_pub:HousingAxis','root_pub:WingPoint']
        linked=tool('kin_prepare_assembly',document=document,components=[parts[2],parts[0],parts[1]],
                    root_publications=names)
        token=linked.pop('lease')
        report['study']=linked
        try:
            assembly=Path(linked['assembly']).resolve()
            require(assembly.parent.parent==ROOT/'workspace' and assembly.parent!=Path(setup['folder']),
                    'Copy is not in a separate workspace folder')
            by_name={row['source']:row['copy'] for row in linked['source_map']}
            a,b,c=[by_name[x] for x in parts]
            require([v['copy'] for v in linked['root_publications']]==[a,b],'Incorrect publication map')
            args=dict(lease=token,fixed=a,moving=b,fixed_axis=names[0],
                      moving_axis='PivotFeatures/BoreLine',fixed_plane='origin:XY' if slide else 'pub:Mate',
                      moving_plane='pub:Mate',marker=names[1])
            report['joint']=tool('kin_create_'+kind+'_joint',**args)
            info=report['joint']['info']
            require(info['nb_dof']==1 and info['commands']==1,'Unexpected DOF')
            report['poses']=[]
            for x in ([-10.,0.,49.,50.,55.,102.] if slide else [-12.,0.,30.,45.,90.]):
                row=tool('kin_drive_joint',lease=token,value=x)
                desired=world(12+x,0,15) if slide else world(85*math.cos(math.radians(x)),85*math.sin(math.radians(x)),15)
                error=math.dist(row['marker_mm'],desired)
                require(error<1e-5,f'Failed independent transform check {x}, expected {desired}, got {row["marker_mm"]}')
                report['poses'].append(dict(command=x,point_mm=row['marker_mm'],expected_mm=desired,error_mm=error))
            report['last']=tool('kin_check_clash',lease=token,first=b,second=c,clearance_mm=2.)
            require(report['last']['state']=='clear','Final pose should be clear')
            result=tool('kin_motion_clash',lease=token,values=[-10.,100. if slide else 90.],
                        against=[c],max_step=2.,clearance_mm=2.,refine_to=.01)
            report['scan']=result
            require(result['summary'][0]['first_native_clash'] is not None,'Missing native clash')
            edge=next(p for p in result['thresholds'] if p['event']=='zero_gap' and p['transition']=='entry')
            expected=50 if slide else math.degrees(math.acos(10/math.hypot(43,52))-math.atan2(52,43))
            require(edge['commands'][0]-1.e-5<=expected<=edge['commands'][1]+1.e-5,'First zero mismatch')
            require(abs(result['restored']-(102. if slide else 90.))<1.e-6,'Nonzero restore failed')
            print(kind,'independent errors mm',max(p['error_mm'] for p in report['poses']),'zero interval',edge['commands'])
        finally:
            report['closed']=tool('kin_finish_study',lease=token)
        require(report['closed']['mechanism_verified'] and report['closed']['reopened'],'Reopen failed')
        after=tool('kin_components',document=document)
        require(after==inventory,'Input assembly changed')
        report['source_position_and_tree_unchanged']=True
    require(setup['hashes_unchanged'] and setup['source_reactivated'],'Source verification failed')
    return report
