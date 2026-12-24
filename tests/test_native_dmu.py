"""Math and input guards for native studies. No running CATIA needed."""
from __future__ import annotations

import cmath
import math
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))

import active_motion as active
import adjustable
import native_dmu as dmu
import overlays
import study


class MotionLaw(unittest.TestCase):
    def test_law_units_and_sign(self):
        result = dmu.expressions('K', [0., 5.], [90., -10.], 'deg', 3., 'linear')
        self.assertEqual(result, ['0deg + 90deg * (K / 3s)', '5deg - 15deg * (K / 3s)'])
        law = dmu.expressions('K', [0.], [50.], 'mm', .65, 'smoothstep')[0]
        self.assertIn('50mm', law)
        self.assertEqual(law.count('K / 0.65s'), 3)

    def test_formula_guards(self):
        for args in (([0], [0], 'deg', 3., 'linear'), ([0], [12., 4.], 'deg', 2., 'linear'),
                     ([0], [1.], 'garbage', 2., 'linear'), ([0], [1.], 'deg', 2., 'other'),
                     ([0], [math.nan], 'deg', 3., 'linear'), ([0], [True], 'deg', 3., 'linear')):
            with self.assertRaises(ValueError):
                dmu.expressions('K', *args)

    def test_interpolation(self):
        law = dict(start=[0., -4.], end=[80., 4.], profile='linear', duration_s=4.)
        self.assertEqual(dmu.at_time(law, 1.), [20., -2.])
        law['profile'] = 'smoothstep'
        self.assertEqual(dmu.at_time(law, 1.), [12.5, -2.75])
        self.assertEqual(dmu.at_time(law, 4.), [80., 4.])
        for t in (-1., 4.01, True, math.nan):
            with self.assertRaises(ValueError):
                dmu.at_time(law, t)

    def test_schedule(self):
        self.assertEqual(dmu.timeline(2., 5), [0., .5, 1., 1.5, 2.])
        for size in [1, 362, False, 12.5]:
            with self.assertRaises(ValueError):
                dmu.timeline(1., size)
        for duration in [-1., 0., .001, 3601., math.inf, math.nan, True]:
            with self.assertRaises(ValueError):
                dmu.timeline(duration, 3)

    def test_frame_budget(self):
        dmu.sample_times([1., 0., 1.], 1.)
        for frames, capture in (([], False), ([0.]*62, True), ([0.]*362, False), ([90.], False)):
            with self.assertRaises(ValueError):
                dmu.sample_times(frames, 2., capture)

    def test_law_blocks_command_override(self):
        study.StudySession._manual({})
        with self.assertRaises(PermissionError):
            study.StudySession._manual({'law':{'end':[90.]}})

    def test_changed_replay_channel_rejected(self):
        doc = MagicMock()
        recorder = doc.GetWorkbench.return_value.Replays.GetItem.return_value
        recorder.GetNbProductMotion.return_value = 1
        recorder.GetProduct.return_value.Name = 'Wrong'
        with self.assertRaises(RuntimeError):
            dmu.find_replay(doc, dict(name='R', channels=['Slider'], samples_per_channel=3))

    def test_bad_matrix_rejected(self):
        data = MagicMock()
        data._oleobj_.InvokeTypes.return_value = [1.]*12
        with self.assertRaises(ValueError):
            dmu.get_position(data, 1, 1)


class VariableLink(unittest.TestCase):
    def test_circle_intersection(self):
        for length in (32., 35., 38.25, 42., 44.):
            for angle in range(0, 361, 5):
                b = cmath.rect(length, math.radians(angle))
                bd = 120.-b
                phi = cmath.phase(bd)+math.acos((105.**2 + abs(bd)**2 - 80.**2)/(210.*abs(bd)))
                z = b + complex(52.5, 4.)*cmath.exp(1j*phi)
                actual = adjustable.marker_position(length, angle)
                self.assertLess(math.dist([z.real, z.imag, 19.], actual), 1.e-10)

    def test_length_limits(self):
        for x in (31.99, 44.1, 100., math.inf, math.nan, True, '42'):
            with self.assertRaises(ValueError):
                adjustable.check_length(x)

    def test_sample_limits(self):
        for count in (24, 72, 120):
            self.assertEqual(adjustable.check_count(count), count)
        for count in (4, 25, 121, 124, True, 72.):
            with self.assertRaises(ValueError):
                adjustable.check_count(count)

    def test_curve_responds_to_length(self):
        a = adjustable.marker_position(35., 0.)
        b = adjustable.marker_position(42., 0.)
        self.assertGreater(math.dist(a, b), 6.)


class Safety(unittest.TestCase):
    def test_consent_required_before_attach(self):
        sess = study.StudySession()
        with patch.object(active.n, 'attach') as connect:
            for consent in (False, None, 'yes', 1):
                with self.assertRaises(PermissionError):
                    active.active(sess, 'Sample.CATProduct', consent)
            sess.current = {'study':True}
            with self.assertRaises(PermissionError):
                active.active(sess, 'Sample.CATProduct', True)
            connect.assert_not_called()

    def test_active_commands(self):
        self.assertEqual(active.check_vector(['CATKinAngleCmd', 'CATKinLengthCmd'], [-30.,5.]), [-30.,5.])
        for kind, values in [(['CATKinAngleCmd'], [361.]), ([], []), (['CATKinLengthCmd'], [1.e9]),
                             (['Other'], [1.]), (['CATKinAngleCmd'], [True]), (['CATKinLengthCmd'], [])]:
            with self.assertRaises(ValueError):
                active.check_vector(kind, values)

    def test_existing_restores_on_failure(self):
        app, doc, m = MagicMock(), MagicMock(), MagicMock()
        original = [3.]
        info = dict(command_types=['CATKinAngleCmd'])
        with patch.object(active, 'prepare', return_value=(app,doc,m,info,original,{})), \
                patch.object(active, 'solve', side_effect=[ValueError('bad solve'), {}]) as solve, \
                patch.object(active, 'check_restore') as checked:
            with self.assertRaisesRegex(ValueError, 'bad solve'):
                active.drive(None, 'doc', 1, 'mechanism', original, [22.], True, False)
            self.assertEqual(solve.call_args.args[-1], original)
            checked.assert_called_once()
            doc.Save.assert_not_called()
            doc.Close.assert_not_called()

    def test_existing_success_restores(self):
        app, doc, m = MagicMock(), MagicMock(), MagicMock()
        info = dict(command_types=['CATKinAngleCmd'])
        before = {'Lever':[0., 1.]}
        with patch.object(active, 'prepare', return_value=(app,doc,m,info,[0.],before)), \
                patch.object(active, 'solve', return_value={'placements':{'Lever':[1.,0.]}}) as solve, \
                patch.object(active, 'check_restore', return_value={'members_verified':2}):
            result = active.drive(None, 'doc', 1, 'M', [0.], [20.], True, True)
            self.assertEqual(result['moved'], ['Lever'])
            self.assertEqual(solve.call_count, 2)
            self.assertFalse(result['saved_by_server'])
            doc.Save.assert_not_called()

    def test_selection_is_preserved(self):
        doc = MagicMock()
        doc.Selection.Count2 = 1
        with self.assertRaises(RuntimeError):
            overlays.show(doc, MagicMock(), True)
        doc.Selection.Clear.assert_not_called()

    def test_readback_failure_clears_own_selection(self):
        doc = MagicMock()
        count = type(doc.Selection)
        from unittest.mock import PropertyMock
        with patch.object(count, 'Count2', new_callable=PropertyMock, create=True, side_effect=[0,1]):
            doc.Selection.VisProperties.GetShow.return_value = (0, 1)
            with self.assertRaises(RuntimeError):
                overlays.show(doc, MagicMock(), True)
            doc.Selection.Clear.assert_called_once()
