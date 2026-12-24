"""Math and guard regressions. They intentionally do not launch or attach to CATIA."""
from __future__ import annotations

from contextlib import nullcontext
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
import clashes as cl
import geometry as g
import joints
import study
import sweeps as sw


class Geometry(unittest.TestCase):
    def test_transform(self):
        a=[0,1,0,-1,0,0,0,0,1,34,7,10]
        b=[1,0,0,0,0,1,0,-1,0,7,5,8]
        c=g.check_rigid(g.compose(a,b))
        n.near(g.point(c,[1,2,3]),[32,15,20])
        n.near(g.direction(c,[1,2,3]),[3,1,2])

    def test_left_handed(self):
        for data in ([-1]+n.IDENTITY[1:],n.IDENTITY[:-1],n.IDENTITY[:-1]+[math.inf]):
            with self.assertRaises(ValueError):
                g.check_rigid(data)

    def test_off_center_rotation(self):
        p=g.expected_pose(n.IDENTITY,'revolute',[2,3,0],[0,0,1],90)
        n.near(g.point(p,[2,3,4]),[2,3,4])
        n.near(g.point(p,[5,3,0]),[2,6,0])
        self.assertAlmostEqual(joints.actual_displacement(n.IDENTITY,p,[0,0,1],'revolute'),90.)

    def test_slide_inclined(self):
        axis=g.unit([4,3,0])
        pose=g.expected_pose(n.IDENTITY,'prismatic',[0,0,5],axis,-10)
        n.near(pose[9:],[-8,-6,0])
        self.assertAlmostEqual(joints.actual_displacement(n.IDENTITY,pose,axis,'prismatic'),-10.)

    def test_select_exact(self):
        for name in ('','..','/x','dim\\file','!pub:Axis','A\n','\x00'):
            with self.assertRaises(ValueError):
                g.name_token(name)
        comp=Mock(path='Frame.1/Arm.1')
        self.assertIs(g.choose([comp],comp.path),comp)
        for items,key in (([comp],'Arm.1'),([comp,comp],comp.path)):
            with self.assertRaises(ValueError):
                g.choose(items,key)

    def test_duplicate_geometry_name(self):
        values=[(s+'/L','wireframe',Mock(Name='L')) for s in ('G1','G2')]
        with patch.object(g,'candidates',return_value=values):
            with self.assertRaisesRegex(ValueError,'matched 2'):
                g.local_element(Mock(),'L')
            self.assertEqual(g.local_element(Mock(),'G2/L'),('G2/L','wireframe'))

    def test_nested_publication(self):
        p=Mock(Valuation=Mock(DisplayName='Sys/Module.1/Arm.2/!K/Axis'))
        root=Mock(PartNumber='Sys')
        inst,tail,_=g._published_target(root,p)
        self.assertEqual((inst,tail),('Module.1/Arm.2','K/Axis'))
        for expr in ('Other/Arm.2/!Axis','Sys/Arm.2/!Face:(...;)','Sys/Arm.2/!../L','Sys/!L'):
            p.Valuation.DisplayName=expr
            with self.assertRaises(ValueError):
                g._published_target(root,p)

    def test_wrong_publication_instance(self):
        with patch.object(g,'root_publication',return_value=('M.1/A.2','Set/Axis',Mock())):
            with self.assertRaisesRegex(ValueError,'different occurrence'):
                g.resolve(Mock(),Mock(path='M.1/A.1'),'root_pub:Axis')

    def test_axes(self):
        ax=dict(axis=[0,0,1],origin_mm=[0,0,0])
        axial=dict(normal=[0,0,1],origin_mm=[0,0,4])
        long=dict(normal=[0,1,0],origin_mm=[0,0,0])
        g.check_axes('revolute',ax,ax,axial,axial)
        g.check_axes('prismatic',ax,ax,long,long)
        for kind,plane in (('prismatic',axial),('revolute',long),('prismatic',dict(long,origin_mm=[0,3,0]))):
            with self.assertRaises(ValueError):
                g.check_axes(kind,ax,ax,plane,plane)
        for other in (dict(ax,axis=[1,0,0]),dict(ax,origin_mm=[0,.001,0])):
            with self.assertRaises(ValueError):
                g.check_axes('revolute',ax,other,axial,axial)

    def test_not_a_lease(self):
        s=study.StudySession()
        for fn in (s.end,s.restore):
            with self.assertRaises(PermissionError):
                fn('1'*32)


class PathAnalysis(unittest.TestCase):
    def test_scalar_limits(self):
        self.assertEqual(joints.scalar(-360.,'revolute'),-360.)
        self.assertEqual(joints.scalar(100000,'prismatic'),100000.)
        for x in (True,361.,-400.,math.nan,math.inf,'30'):
            with self.assertRaises(ValueError):
                joints.scalar(x,'revolute')

    def test_grid(self):
        self.assertEqual(sw.requested_grid([1.,6.,-2.],'prismatic',3.),[1.,3.5,6.,6.-8./3,6.-16./3,-2.])
        self.assertEqual(sw.requested_grid([4.,0.],'prismatic',None),[4.,2.,0.])
        self.assertEqual(len(sw.requested_grid([-360.,360.],'revolute',None)),361)
        for step in (0.,-1.,1.e-320,math.inf,math.nan):
            with self.assertRaises(ValueError):
                sw.requested_grid([0.,20.],'revolute',step)
        for values in ([0],[1.,1.],list(range(362))):
            with self.assertRaises(ValueError):
                sw.requested_grid(values,'prismatic',1.)

    def test_classify(self):
        for codes,gap,state in (([0,1],0.,'clash'),([1],.1,'contact'),([2],.8,'clearance'),
                                ([],.6,'clearance'),([],1.,'clear'),([],0.,'unresolved'),([2],0.,'unresolved')):
            self.assertEqual(cl.classify(codes,gap,1.),state)
        for codes,gap,limit in (([8],0.,1.),([],-1.,2.),([],math.nan,0.),([],3.,-2.)):
            with self.assertRaises(ValueError):
                cl.classify(codes,gap,limit)

    @staticmethod
    def frame(x):
        gap=max(0.,50.-x,x-88.)
        code=[0] if 50.4<x<87.6 else [1] if gap==0. else []
        event=dict(first='=a',second='B',gap_mm=gap,state=cl.classify(code,gap,2.),native=[])
        return dict(command=x,unit='mm',measured_delta=x,pairs=[event])

    def test_refine_multiple_events(self):
        rows=[self.frame(x) for x in (100.,65.,0.)]
        changes,extra=sw.refine(rows,2.,.001,self.frame)
        self.assertEqual(len(changes),6)
        self.assertEqual(len(extra),len({r['command'] for r in extra}))
        for label,entry,exit_at in [('native_clash',87.6,50.4),('zero_gap',88.,50.),('clearance',90.,48.)]:
            for k,x in (('entry',entry),('exit',exit_at)):
                event=next(b for b in changes if b['event']==label and b['transition']==k)
                self.assertTrue(event['resolved'])
                hi,lo=event['commands']
                self.assertLessEqual(lo,x)
                self.assertGreaterEqual(hi,x)
                self.assertLessEqual(hi-lo,.001)

    def test_no_false_resolution(self):
        bounds,extra=sw.refine([self.frame(0.),self.frame(65.)],2.,.001,self.frame,budget=1)
        self.assertEqual(len(extra),1)
        self.assertFalse(any(b['resolved'] for b in bounds))
        self.assertEqual(sw.refine([self.frame(0.),self.frame(100.)],2.,.1,self.frame),([],[]))

    def test_nonzero_restore_on_failure(self):
        with TemporaryDirectory(dir=Path(__file__).parent) as temp:
            folder=Path(temp)
            check=Mock()
            check.check.side_effect=RuntimeError('DMU failed')
            with (patch.object(n,'same_doc'),patch.object(n,'get_mechanism'),
                  patch.object(n,'values',return_value=[17.]),
                  patch.object(cl,'checking',return_value=nullcontext([check])),
                  patch.object(joints,'sample',side_effect=[self.frame(0),self.frame(17.)]) as solve):
                doc=Mock(Name='Test.CATProduct')
                app=Mock()
                meta={'kind':'prismatic','unit':'mm'}
                with self.assertRaisesRegex(RuntimeError,'DMU failed'):
                    sw.scan(app,doc,meta,folder,[(0,1)],[0.,10.],1.,None,None,False)
                solve.assert_called_with(app,doc,meta,17.)
                self.assertFalse(list(folder.rglob('scan.json')))

    def test_reports(self):
        samples=[self.frame(x) for x in (0,49,50,52,100)]
        summary=sw.summarize(samples,0)
        self.assertEqual(summary['first_native_clash'],52)
        self.assertEqual(summary['first_zero_gap'],50)
        with TemporaryDirectory(dir=Path(__file__).parent) as temp:
            p=Path(temp)
            sw.write_files(p,{'samples':samples})
            self.assertEqual(json.loads((p/'scan.json').read_bytes())['samples'],samples)
            with (p/'scan.csv').open(encoding='utf-8-sig') as f:
                csv_rows=list(csv.DictReader(f))
            self.assertEqual(csv_rows[0]['moving'],"'=a")
            self.assertEqual(csv_rows[3]['state'],'clash')
            with self.assertRaises(FileExistsError):
                sw.write_files(p,{'samples':samples})


if __name__=='__main__':
    unittest.main()
