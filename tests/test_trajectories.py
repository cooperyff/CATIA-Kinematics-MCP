"""Offline checks for linkage graphs, observations, curve selection and nonzero restoration."""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock,patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import b32_native as n
import linkage_fixture as fixture
import linkages as links
import session
import study
import trace_shapes as features
import traces


R=dict(kind='revolute',references=[dict(world=dict(origin_mm=[0,0,2],axis=[0,0,1]))])
P=dict(kind='prismatic')
L=dict(kind='linkage',driven=[1,2])


def data(points,drives=None,unit='deg'):
    if drives is None:
        drives=[[i] for i in range(len(points))]
    return dict(markers=[dict(component='=x',element='pub:Point')],unit=unit,
                samples=[dict(commands=v,points=[dict(xyz_mm=xyz,error_mm=0.)],max_closure_error_mm=None)
                         for xyz,v in zip(points,drives,strict=True)])


def circular(angles):
    return data([[2.*math.cos(math.radians(a)),2.*math.sin(math.radians(a)),5] for a in angles],
                [[a] for a in angles])


class Linkage(unittest.TestCase):
    def test_valid_graphs(self):
        for kind,narms,form in [('four_bar',3,'four_bar'),('serial_2r',2,'serial')]:
            path=list('ABCD')[:narms+1]
            spec=fixture.specification(path,kind)
            self.assertEqual(links.topology('A',spec['joints']),(form,path))
        edges=[dict(kind='revolute',first=a,second=b,driven=True) for a,b in zip('ABCDEF','BCDEFG')]
        self.assertEqual(links.topology('A',edges),('serial',list('ABCDEFG')))
        with self.assertRaises(ValueError):
            links.topology('A',edges+[dict(edges[-1],first='G',second='H')])

    def test_bad_graphs(self):
        edges=fixture.specification('ABCD','four_bar')['joints']
        for subset in [[],edges[:1],edges[1:],edges[:2],edges[::-1],edges+[edges[0]],
                       [dict(edges[0],driven=1),*edges[1:]],
                       [dict(edges[0],kind='prismatic'),*edges[1:]],
                       [*edges[:3],dict(edges[3],driven=True)],
                       [edges[0],dict(edges[1],driven=True,second='A')]]:
            with self.assertRaises(ValueError):
                links.topology('A',subset)

    def test_branch_and_closure(self):
        pts=[[*v,0] for v in fixture.layout().values()]
        axis=[0,0,1]
        spec=fixture.specification('ABCD','four_bar')
        meta=dict(form='four_bar',branch=links.branch(pts,axis),selectors=spec,axis=axis,
                  references=[dict(local=dict(axis=axis))]*16,witness=[[p,p] for p in pts])
        self.assertGreater(meta['branch'],0.)
        poses={k:n.IDENTITY for k in 'ABCD'}
        self.assertEqual(links.verify_pose(meta,poses),(0.,pts))
        with self.assertRaisesRegex(RuntimeError,'closure'):
            links.verify_pose(meta,dict(poses,B=n.IDENTITY[:9]+[.01,0,0]))
        with self.assertRaisesRegex(RuntimeError,'branch'):
            links.verify_pose(dict(meta,branch=-meta['branch']),poses)
        meta['witness'][2]=[[90.,0,0]]*2
        with self.assertRaisesRegex(RuntimeError,'toggle'):
            links.verify_pose(meta,poses)

    def test_driver_units(self):
        self.assertEqual(links.vector(L,[-360,360]),[-360.,360.])
        for args in ([0],[0,361],[0,False],[math.inf,0],[0.,'2'],None):
            with self.assertRaises(ValueError):
                links.vector(L,args)

    def test_rollback_bad_pose(self):
        s=study.StudySession()
        before=[9.,-3.]
        sp={'joint':L}
        with (patch.object(s,'_study',return_value=(sp,[])),patch.object(n,'get_mechanism'),
              patch.object(n,'values',return_value=before),
              patch.object(links,'solve',side_effect=RuntimeError('bad pose')),
              patch.object(traces,'restore') as restore):
            with self.assertRaisesRegex(RuntimeError,'bad pose'):
                s.drive_linkage('live',[1.,2.])
            restore.assert_called_once_with(s.app,s.doc,L,before,[])


class Paths(unittest.TestCase):
    def test_midpoints_are_command_values(self):
        rows=[{'commands':v} for v in [[0.,6.],[1.,-2.],[5.,-4.]]]
        self.assertEqual(traces.midpoints(rows),[[.5,2.],[3.,-3.]])
        self.assertEqual(traces.midpoints([{'commands':[0.]},{'commands':[1.]}]),[[.5]])

    def test_interpolated_waypoints(self):
        self.assertEqual(traces.grid(L,[[0,4],[6,2],[3,6]],3),
                         [[0.,4.],[3.,3.],[6.,2.],[4.5,4.],[3.,6.]])
        self.assertEqual(len(traces.grid(R,[[-360],[360]],2)),361)
        self.assertEqual(traces.grid(P,[[0],[-5]],2.5),[[0.],[-2.5],[-5.]])

    def test_grid_limits(self):
        for commands in ([],[[0]],[[0],[0]],[[0,1],[2]],[[0],[361]],[[0],[math.nan]],[[0],[True]],
                         [[-360],[360]],[[0]]*362):
            with self.assertRaises(ValueError):
                traces.grid(R,commands,1.)
        for step in (0,1e-320,-1,31,math.inf,math.nan):
            with self.assertRaises(ValueError):
                traces.grid(R,[[0],[15]],step)

    def test_reading_budget(self):
        with self.assertRaisesRegex(ValueError,'1444'):
            traces.record(None,None,dict(joint=R),[],[{}]*5,[[0],[360]],1)

    def test_restore_after_solver_error(self):
        doc=Mock(Name='Study.CATProduct')
        app=Mock()
        sp=dict(joint=P)
        with (patch.object(n,'same_doc'),patch.object(n,'get_mechanism'),
              patch.object(n,'values',return_value=[8.]),
              patch.object(traces,'resolve_markers',return_value=[]),
              patch.object(traces,'read_pose',side_effect=[RuntimeError('solver error'),dict(commands=[8.])]) as solve):
            with self.assertRaisesRegex(RuntimeError,'solver error'):
                traces.record(app,doc,sp,[],[{}],[[0],[10]],1.)
            solve.assert_called_with(app,doc,P,[8.])
            self.assertNotIn('traces',sp)

    def test_report_integrity_and_csv(self):
        with TemporaryDirectory(dir=Path(__file__).parent) as temp,patch.object(session,'ROOT',Path(temp).resolve()):
            folder=Path(temp).resolve()
            sub=folder/'trace_abc'
            sub.mkdir()
            report=dict(data([[0,0,1],[1,0,1]]),initial=[0],trace_id='abc',source_study='demo')
            path=traces.save_data(sub,report)
            sp=dict(folder=folder,name='demo',traces={'abc':(path,session.sha(path))})
            self.assertEqual(traces.load_owned(sp,'abc'),(sub,report))
            for setup,key in [(sp,'bad'),(dict(sp,name='other'),'abc'),(dict(sp,folder=sub),'abc')]:
                with self.assertRaises(PermissionError):
                    traces.load_owned(setup,key)
            with (sub/'trace.csv').open(encoding='utf-8-sig') as stream:
                self.assertEqual(next(csv.DictReader(stream))['component'],"'=x")
            with self.assertRaises(FileExistsError):
                traces.save_data(sub,report)
            path.write_text(json.dumps(dict(report,initial=[1.])),encoding='utf8')
            with self.assertRaises(PermissionError):
                traces.load_owned(sp,'abc')

    def test_unowned_request(self):
        s=study.StudySession()
        with self.assertRaises(PermissionError):
            s.curve('invalid','123456789012','auto')
        with self.assertRaises(PermissionError):
            s.trace('invalid',[],[],2.)
        with self.assertRaises(PermissionError):
            s.add_linkage('invalid',{})


class Curves(unittest.TestCase):
    def test_camera_faces_motion_plane(self):
        self.assertEqual(features.viewing_axes(R),([0.,0.,-1.],[0.,1.,0.]))
        self.assertEqual(features.viewing_axes(dict(L,axis=[0.,1.,0.])),([0.,-1.,0.],[0.,0.,1.]))
        axis,up=features.viewing_axes(dict(P,references=[{}, {},dict(world=dict(normal=[.8,.6,0.]))]))
        self.assertAlmostEqual(math.hypot(*up),1.)
        self.assertAlmostEqual(sum(x*y for x,y in zip(axis,up)),0.)

    def test_exact_open(self):
        arc=features.plan(R,circular([0,30,90]),0,'auto')
        self.assertEqual((arc['kind'],arc['closed'],arc['radius']),('arc',False,2.))
        self.assertAlmostEqual(arc['expected'],math.pi)
        self.assertEqual(features.plan(R,circular([0,30,90]),0,'spline')['kind'],'spline')
        reverse=features.plan(R,circular([0,-120,-240,-270]),0,'auto')
        self.assertAlmostEqual(reverse['expected'],3.*math.pi)
        straight=features.plan(P,data([[1,1,1],[2,1,1]],unit='mm'),0,'auto')
        self.assertEqual(straight['kind'],'line')

    def test_closed_geometry(self):
        samples=circular([0,90,180,270,360])
        for meta,mode,k in [(R,'auto','circle'),(R,'spline','spline'),(L,'auto','spline')]:
            plan=features.plan(meta,samples,0,mode)
            self.assertEqual((plan['kind'],plan['closed'],len(plan['points'])),(k,True,4))

    def test_refuse_ambiguous(self):
        for angles in ([0,90],[0,12,0],[0,0,0],[0,15,45,38],[0,180,270,360,450]):
            with self.assertRaises(ValueError):
                features.plan(R,circular(angles),0,'auto')
        for pts in ([[0,0,0]]*3,[[0,0,0],[1,0,0],[.1,0,0]],[[0,0,1],[0,math.nan,0],[0,0,2]]):
            with self.assertRaises(ValueError):
                features.plan(L,data(pts),0,'auto')
        with self.assertRaises(ValueError):
            features.plan(R,circular([0,45,90]),0,'other')


if __name__=='__main__':
    unittest.main()
