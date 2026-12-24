"""General motion studies share the MCP STA and the existing exclusive session."""
from __future__ import annotations

import json
from pathlib import Path
import uuid

import pywintypes

import b32_native as n
import geometry as g
import clashes
import joints
import linkage_fixture
import linkages
import native_dmu as dmu
import overlays
import adjustable
import traces
import trace_shapes
import study_models as models
import sweeps
from session import Session, ROOT, checked_folder, container, sha


class StudySession(Session):
    """Own one new test product. Opt-in active operations are isolated in active_motion."""

    def capabilities(self):
        status=super().capabilities()
        app=n.attach()
        status.update(writes='Save only server-created documents in workspace',
                      other_assemblies='Explicit active opt-in only. No automatic Save or Close. May dirty.',
                      motion_tools=dict(time_law=['linear','smoothstep'],clock='KINTime',
                                        simulation='SIMExperiment / SIMSequence / SimulationPlayer',
                                        legacy_edit_simulation=False,replay='ReplayWorkbench.Replays',
                                        existing=['drive','trace','insert','visibility','play MCP study'],
                                        playback_is_solver=False),
                      kinds=['hinge','cylinder','revolute','prismatic','four_bar','serial_2r','adjustable'],
                      reference_selectors=['pub:Name','root_pub:Name','origin:XY|YZ|ZX','Set/Element','unique name'],
                      study_limits=dict(single_joint=1,planar_serial_revolutes=linkages.MAX_JOINTS,
                                        closed_loop='4R',components=18,default_step=sweeps.DEFAULT_STEP,
                                        main_samples=361,trace_points=traces.MAX_MARKERS,trace_poses=traces.MAX_POSES,
                                        trace_readings=traces.MAX_READINGS,
                                        trace_geometry=['line','arc','circle','spline'],
                                        trace_associative_to_mechanism=False,
                                        adjustable_path='Crank_AB 32..44 mm on the R-P-R-R-R sample only',
                                        captured_samples=61,continuous_collision=False,
                                        native_speed_analysis=False),
                      source='kin_prepare_assembly copies explicit CATParts. kin_*existing uses the active product.',
                      active_document=app.ActiveDocument.Name if app.Documents.Count else None,
                      checks=['native DMU Clashes','SPA in-context solid distance','command and pose readback'])
        return status

    def components(self,document,offset,limit):
        return g.inventory(n.product_document(n.attach(),document),offset,limit)

    def inspect(self,document,index,include_motion=False):
        result=super().inspect(document,index)
        if include_motion:
            doc=n.product_document(n.attach(),document)
            result['motion']=dmu.describe(doc,n.get_mechanism(doc,index))
        return result

    def geometry(self,document,component,offset,limit):
        return g.catalog(n.product_document(n.attach(),document),component,offset,limit)

    def reference(self,document,component,element):
        doc=n.product_document(n.attach(),document)
        return g.resolve(doc,g.component(doc,component),element).row

    def _verify_files(self,sp):
        checked_folder(ROOT)
        checked_folder(sp['folder'])
        for filename,checksum in sp['files'].items():
            if sha(sp['folder']/filename)!=checksum:
                raise PermissionError('Owned study file changed on disk. No automatic write.')

    def _verify_study(self,sp):
        self._verify_files(sp)
        n.same_doc(self.app,self.doc)
        if Path(self.doc.FullName).resolve()!=sp['path'] or self.doc.Name!=sp['name']:
            raise PermissionError('Study document mismatch')
        items,issues=g.walk(self.doc)
        if issues or len(items)!=len(sp['children']):
            raise RuntimeError('Broken or unexpected component links')
        for c,filename in zip(items,sp['children'],strict=True):
            if not c.document.Saved or Path(c.document.FullName).resolve()!=filename:
                raise PermissionError('A study component was changed')
        if sp.get('paths') and [c.path for c in items]!=sp['paths']:
            raise RuntimeError('Instance order or name changed')
        collection=self.doc.Product.GetTechnologicalObject('Mechanisms')
        if int(collection.Count)!=(1 if sp['joint'] else 0):
            raise RuntimeError('Unexpected mechanism count')
        if sp['joint'] and n.mechanism_info(collection.Item(1))!=sp['joint']['info']:
            raise RuntimeError('Mechanism was edited outside this study')
        if self.doc.Product.GetTechnologicalObject('Clashes').Count:
            raise RuntimeError('Unexpected clash study present. No automatic save.')
        return items

    def _open_study(self,sp):
        self._verify_files(sp)
        names={Path(s).name.casefold() for s in sp['files']}
        for i in range(1,self.app.Documents.Count+1):
            if self.app.Documents.Item(i).Name.casefold() in names:
                raise PermissionError('A same-name document is already loaded')
        self.app.Documents.Open(str(sp['path']))
        self.doc=self.app.ActiveDocument
        items=self._verify_study(sp)
        models.verify_publications(self.doc,items,sp['publications'])
        if sp['joint']:
            meta=sp['joint']
            m=n.get_mechanism(self.doc)
            n.near(n.values(m),traces.home_commands(meta))
            for comp in items:
                n.near(comp.pose,meta['home_placements'][comp.path],joints.POSE_TOL)
            # Re-resolve by the original named selectors, including publications.
            if meta['kind']=='adjustable':
                adjustable.check_shape(self.doc,meta)
            elif meta['kind']=='linkage':
                _,_,reloaded=linkages.validate(self.doc,meta['selectors'])
            else:
                _,_,_,reloaded=joints.validate(self.doc,meta['kind'],meta['selectors'])
            if meta['kind']!='adjustable' and any(a['resolved']!=b['resolved'] for a,b in
                    zip(meta['references'],reloaded['references'],strict=True)):
                raise RuntimeError('Referenced geometry changed after reopen')
            overlays.verify(self.doc,items,sp.get('overlays',{}))
            if sp.get('law'):
                dmu.verify_law(self.doc,sp['law'])
            if sp.get('program'):
                dmu.scenario(self.doc,sp['program'])
            if sp.get('replay'):
                dmu.find_replay(self.doc,sp['replay'])
                if self.doc.Product.Parameters.Item('MCP_ReplayName').Value!=sp['replay']['name']:
                    raise RuntimeError('Lost the native recording lookup name')
        return items

    def _begin(self,example=None,document=None,paths=None,root_publications=None):
        if self.current is not None:
            raise RuntimeError('Finish the active lease before beginning another study')
        app=n.attach()
        auth=n.environment(app)['authorized']
        if not (auth.get('KIN.prd') and auth.get('SPA.prd')):
            raise PermissionError('KIN.prd and SPA.prd are required')
        source=None
        publications=[]
        if example is None:
            source=n.product_document(app,document)
            plan=models.source_plan(source,paths)
            publications=models.publication_plan(source,plan,root_publications or [])
        self.app=app
        self.previous=app.ActiveWindow if app.Windows.Count else None
        tag=uuid.uuid4().hex[:10]
        folder=container('study_'+tag)
        is_linkage=example in ('four_bar','serial_2r')
        if source is not None:
            path,mapping=models.copy_selection(app,source,folder,tag,plan,publications)
        elif is_linkage:
            path,mapping=linkage_fixture.make(app,folder,tag,example)
        else:
            path,mapping=models.make_example(app,folder,tag,example)
        expected=['Base','Moving','Stop'] if example else [f'C{i:02d}' for i in range(1,len(mapping)+1)]
        if is_linkage:
            expected=linkage_fixture.ROLES[:4 if example=='four_bar' else 3]
        children=[folder/(k+'_'+tag+'.CATPart') for k in expected]
        files={x.name:sha(x) for x in [path,*children]}
        sp=dict(study=True,folder=folder,path=path,children=children,name=path.name,files=files,
                lease=uuid.uuid4().hex,joint=None,source=document,example=example,publications=publications)
        items=self._open_study(sp)
        sp['paths']=[c.path for c in items]
        if mapping:
            for i,c in enumerate(items):
                mapping[i]['copy']=c.path
                n.near(c.pose,mapping[i]['source_pose'],1e-5)
        self.current=sp
        info=dict(document=sp['name'],assembly=str(path),source=document,source_map=mapping,
                  root_publications=[dict(key=p['key'],source=p['source'],copy=items[p['index']].path)
                                     for p in publications],
                  components=[c.row() for c in items],existing_mechanisms_copied=False)
        if is_linkage:
            info['linkage_spec']=linkage_fixture.specification(sp['paths'],example)
            info['markers']=[dict(component=k,element='pub:Tracer') for k in sp['paths'][1:]]
        with (folder/'assembly.json').open('x',encoding='utf8') as f:
            json.dump(info,f,ensure_ascii=False,indent=2,allow_nan=False)
        return dict(**info,lease=sp['lease'])

    def prepare(self,document,components,root_publications=None):
        return self._begin(document=document,paths=components,root_publications=root_publications)

    def example(self,kind):
        return self._begin(example=kind)

    def _study(self,lease,joint_required=True):
        sp=self.current
        if not sp or not sp.get('study') or lease!=sp['lease']:
            raise PermissionError('Not the current motion study lease')
        if self.doc is None:
            raise RuntimeError('No owned CATProduct open')
        if joint_required and not sp['joint']:
            raise ValueError('Create a joint on this study first')
        return sp,self._verify_study(sp)

    def _require(self,lease):
        if self.current and self.current.get('study'):
            raise ValueError('Use kin_drive_joint, kin_drive_linkage or kin_finish_study for this study')
        return super()._require(lease)

    def _save_study(self,sp):
        self._verify_study(sp)
        self.doc.Save()
        if not self.doc.Saved:
            raise RuntimeError('Save failed')
        sp['files'][sp['name']]=sha(sp['path'])

    def add_joint(self,lease,kind,spec):
        sp,_=self._study(lease,False)
        if sp['joint']:
            if sp['joint']['kind']==kind and spec==sp['joint']['selectors']:
                return dict(**sp['joint'],already_created=True)
            raise ValueError('One driven joint per study. Previous joint unchanged.')
        meta=joints.create(self.app,self.doc,kind,spec)
        meta['example']=sp.get('example') if (spec['fixed']==sp['paths'][0] and spec['moving']==sp['paths'][1]) else None
        return self._commit_mechanism(sp,meta)

    def _commit_mechanism(self,sp,meta):
        sp['joint']=meta
        self._save_study(sp)
        with (sp['folder']/'joint.json').open('x',encoding='utf8') as f:
            json.dump(meta,f,ensure_ascii=False,indent=2,allow_nan=False)
        return dict(**meta,already_created=False)

    def add_linkage(self,lease,spec):
        sp,_=self._study(lease,False)
        prior=sp['joint']
        if prior:
            if prior['kind']!='linkage' or spec!=prior['selectors']:
                raise ValueError('This study already contains another mechanism')
            meta=prior
        else:
            meta=linkages.create(self.app,self.doc,spec)
            self._commit_mechanism(sp,meta)
        # Leave full geometry and references in joint.json instead of repeating them on the wire.
        return dict(kind=meta['kind'],form=meta['form'],info=meta['info'],driven=meta['driven'],
                    links=meta['links'],unit=meta['unit'],home_commands=meta['home_commands'],
                    details=str(sp['folder']/'joint.json'),already_created=prior is not None)

    def drive_linkage(self,lease,values):
        sp,items=self._study(lease)
        self._manual(sp)
        meta=sp['joint']
        if meta['kind']!='linkage':
            raise ValueError('Use kin_drive_joint for a single joint')
        target=linkages.vector(meta,values)
        before=n.values(n.get_mechanism(self.doc))
        try:
            return linkages.solve(self.app,self.doc,meta,target)
        except Exception:
            traces.restore(self.app,self.doc,meta,before,items)
            raise

    def trace(self,lease,markers,commands,max_step):
        sp,items=self._study(lease)
        self._manual(sp)
        return traces.record(self.app,self.doc,sp,items,markers,commands,max_step)

    def curve(self,lease,trace_id,mode,check_midpoints=False):
        sp,items=self._study(lease)
        if check_midpoints:
            self._manual(sp)
        result=trace_shapes.export(self.app,self.doc,sp,items,trace_id,mode,check_midpoints)
        self._verify_study(sp)
        sp.setdefault('exports',{})[trace_id]=result
        return result

    @staticmethod
    def _manual(sp):
        if sp.get('law'):
            raise PermissionError('KINTime owns these commands. Use kin_run_simulation or kin_restore.')

    def insert_curve(self,lease,trace_id,visible=True):
        sp,items=self._study(lease)
        if trace_id in sp.get('overlays',{}):
            return self.set_visibility(lease,trace_id,visible)
        if len(items)>=26:
            raise ValueError('Too many study components')
        dmu.require_home(self.doc,sp['joint'])
        entry=sp.get('exports',{}).get(trace_id)
        if entry is None:
            entry=self.curve(lease,trace_id,'auto')
        row=overlays.insert(self.app,self.doc,sp['folder'],entry,visible)
        path=Path(row['part'])
        sp['paths'].append(row['instance'])
        sp['children'].append(path)
        sp['files'][str(path.relative_to(sp['folder']))]=entry['sha256']
        sp['joint']['home_placements'][row['instance']]=list(n.IDENTITY)
        sp.setdefault('overlays',{})[trace_id]=row
        self._save_study(sp)
        return dict(row,document=sp['name'],inserted=True)

    def set_visibility(self,lease,trace_id,visible):
        sp,items=self._study(lease)
        info=sp.get('overlays',{}).get(trace_id)
        if not info:
            raise ValueError('Insert this trajectory into the study first')
        item=g.choose(items,info['instance'])
        info['visible']=overlays.show(self.doc,item.instance,visible)
        self.app.ActiveWindow.ActiveViewer.Update()
        return dict(info,document=sp['name'],inserted=False)

    def motion_law(self,lease,target,duration,profile):
        sp,_=self._study(lease)
        self._manual(sp)
        sp['law']=dmu.assign_law(self.doc,sp['joint'],target,duration,profile)
        self._save_study(sp)
        return sp['law']

    def simulation(self,lease):
        sp,_=self._study(lease)
        if not sp.get('law'):
            raise ValueError('Create a native motion law first')
        if not sp.get('program'):
            dmu.require_home(self.doc,sp['joint'])
            sp['program']=dmu.create_program(self.doc,sp['law'])
            self._save_study(sp)
        return sp['program']

    def playback(self,lease,times,replay,capture,pace,restore):
        sp,_=self._study(lease)
        return dmu.play(self.app,self.doc,sp,times,replay=replay,capture=capture,pace=pace,restore=restore)

    def replay(self,lease,count):
        sp,items=self._study(lease)
        sp['replay'],sp['tracks']=dmu.build_replay(self.app,self.doc,sp,items,count)
        self._save_study(sp)
        return sp['replay']

    def solve(self,lease,value):
        sp,_=self._study(lease)
        self._manual(sp)
        meta=sp['joint']
        if meta['kind']=='linkage':
            raise ValueError('Use kin_drive_linkage for a multi-link mechanism')
        target=joints.scalar(value,meta['kind'])
        original=n.values(n.get_mechanism(self.doc))[0]
        try:
            return joints.sample(self.app,self.doc,meta,target)
        except Exception:
            joints.sample(self.app,self.doc,meta,original)
            raise

    def restore(self,lease):
        if self.current and self.current.get('study'):
            sp,_=self._study(lease)
            if sp.get('law'):
                result=dmu.simulator(self.doc,sp)(0.)
                dmu.require_home(self.doc,sp['joint'])
                return result
            if sp['joint']['kind']=='linkage':
                return self.drive_linkage(lease,sp['joint']['home_commands'])
            return self.solve(lease,sp['joint']['home_command'])
        return super().drive(lease,0.,0.)

    def static(self,lease,first,second,threshold):
        if self.current and self.current.get('study'):
            _,items=self._study(lease,False)
        else:
            super()._require(lease)
            items=g.walk(self.doc)[0]
        pair=(g.choose(items,first),g.choose(items,second))
        with clashes.checking(self.app,self.doc,[pair],threshold) as checks:
            return checks[0].check()

    def scan(self,lease,commands,against,threshold,max_step,resolution,capture):
        sp,items=self._study(lease)
        self._manual(sp)
        meta=sp['joint']
        if meta['kind']=='linkage':
            raise ValueError('Use kin_trace_points for linkages and kin_check_clash at specific poses')
        mover=g.choose(items,meta['moving'])
        if against is None:
            omit={mover.path,*(x['instance'] for x in sp.get('overlays',{}).values())}
            against=[it.path for it in items if it.path not in omit]
        if not against or len(set(against))!=len(against) or mover.path in against:
            raise ValueError('Expected distinct comparison components, excluding the moving one.')
        pairs=[(mover,g.choose(items,name)) for name in against]
        return sweeps.scan(self.app,self.doc,meta,sp['folder'],pairs,commands,threshold,max_step,resolution,capture)

    def end(self,lease):
        sp,_=self._study(lease,False)
        home=self.restore(lease) if sp['joint'] else None
        self._save_study(sp)
        n.same_doc(self.app,self.doc)
        self.doc.Close()
        self.doc=None
        self._open_study(sp)
        n.same_doc(self.app,self.doc)
        dm={}
        if sp.get('law'):
            dm['law']=sp['law']
        if sp.get('program'):
            dm['simulation']=dmu.play(self.app,self.doc,sp,dmu.timeline(sp['law']['duration_s'],5),
                                      replay=False,capture=False,pace=False)
        if sp['joint'] and sp['joint']['kind']=='adjustable':
            dm['curve']=adjustable.check_shape(self.doc,sp['joint'],full=True)
            dm['length_check']=adjustable.verify_travel(self.app,self.doc,sp,self._verify_study(sp),False)
        if sp.get('replay'):
            dm['replay']=dmu.verify_replay(self.doc,sp['replay'],sp['tracks'])
            dm['playback']=dmu.play(self.app,self.doc,sp,dmu.timeline(sp['law']['duration_s'],5),
                                    replay=True,capture=False,pace=False)
        if sp.get('program') or sp.get('replay'):
            # B32 marks a document modified on PlayJump and even Replay.GetSamplePosition.
            # Save only our study, at verified home, and reopen once more to finish cleanly.
            dmu.require_home(self.doc,sp['joint'])
            self._save_study(sp)
            self.doc.Close()
            self.doc=None
            self._open_study(sp)
            n.same_doc(self.app,self.doc)
        if not self.doc.Saved:
            raise RuntimeError('Reopened document unexpectedly dirty')
        self.doc.Close()
        self.doc=None
        self.current=None
        restored=False
        if self.previous is not None:
            try:
                self.previous.Activate()
                restored=True
            except pywintypes.com_error:
                pass
        self.previous=self.app=None
        return dict(assembly=str(sp['path']),reopened=True,components_verified=len(sp['paths']),
                    mechanism_verified=bool(sp['joint']),home=home,closed=True,previous_window_restored=restored,
                    overlays_verified=list(sp.get('overlays',{}).values()),native_verified=dm)
