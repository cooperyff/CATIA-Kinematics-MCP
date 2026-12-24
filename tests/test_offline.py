"""No CATIA calls. Use unittest from the project directory."""
from __future__ import annotations
import math
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch, MagicMock
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import b32_native as native
import frames
import session as motion


class Bounds(unittest.TestCase):
    def test_hinge(self):
        self.assertEqual(motion.validate_target("hinge", -90, 0), [-90.])
        self.assertEqual(motion.validate_target("hinge", 90, 0), [90.])
        for a in (91, -91, math.inf, math.nan, True):
            with self.assertRaises(ValueError):
                motion.validate_target("hinge", a, 0)
        with self.assertRaises(ValueError):
            motion.validate_target("hinge", 0, 0.1)

    def test_cylinder(self):
        self.assertEqual(motion.validate_target("cylinder", -15, 4), [4., -15.])
        self.assertEqual(motion.validate_target("cylinder", 15, 12), [12., 15.])
        for x in (-1, 12.1, math.inf, math.nan, False):
            with self.assertRaises(ValueError):
                motion.validate_target("cylinder", 0, x)

    def test_no_arbitrary_type(self):
        with self.assertRaises(ValueError):
            motion.validate_target("other", 0, 0)

    def test_clean_numeric_readback(self):
        for x in (math.inf, math.nan, .1):
            with self.assertRaises(ValueError):
                native.near([x], [0])
        with self.assertRaises(ValueError):
            native.near([1, 2], [1])

    def test_reject_unowned_before_com(self):
        s = motion.Session()
        with self.assertRaises(PermissionError):
            s.drive('0'*32, 0., 0.)
        with self.assertRaises(PermissionError):
            s.finish('0'*32)

    def test_active_switch(self):
        app = MagicMock()
        app.ActiveDocument.FullName = 'Example'
        doc = MagicMock(FullName='Example')
        with self.assertRaises(RuntimeError):
            native.same_doc(app, doc)

    def test_folder(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as local:
            with patch.object(motion, 'ROOT', Path(local).resolve()/'workspace'):
                folder = motion.container('rig_01')
                self.assertTrue(folder.is_dir())
                with self.assertRaises(FileExistsError):
                    motion.container('rig_01')
                with self.assertRaises(PermissionError):
                    motion.checked_folder(folder.parent.parent)
                with self.assertRaises(PermissionError):
                    motion.container('../outside')

    def test_failed_sweep_restores_nonzero(self):
        s = motion.Session()
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as local:
            with patch.object(motion, 'ROOT', Path(local).resolve()/'workspace'):
                folder = motion.container('rig_test')
                s._require = MagicMock(return_value={'kind':'hinge','name':'Test.CATProduct',
                                                       'lever_mm':100.,'folder':folder,'info':{}})
                s._move = MagicMock(side_effect=[{}, ValueError('failed solve'), {'native_commands':[15.]}])
                with patch.object(native, 'get_mechanism'), patch.object(native, 'values', return_value=[15.]):
                    with self.assertRaisesRegex(ValueError, 'failed solve'):
                        s.sweep('test', [0., 25.], 0., False)
                s._move.assert_called_with(15., 0.)
                self.assertFalse(list(folder.rglob('measures.csv')))


class Capture(unittest.TestCase):
    def test_bad_bmp(self):
        with self.assertRaises(ValueError):
            frames.bmp_to_png(b'not an image')
        with self.assertRaises(ValueError):
            frames.bmp_to_png(b'BM'+b'\x00'*64)

    def test_rgb_conversion(self):
        # Bottom-up one pixel data in blue, green, red order.
        src = bytearray(58)
        src[:2] = b'BM'
        struct.pack_into('<I',src,10,54)
        struct.pack_into('<iiHHI',src,18,1,1,1,24,0)
        src[54:] = bytes([55, 99, 255, 0])
        image = frames.bmp_to_png(src)
        self.assertEqual(image[:8],b'\x89PNG\r\n\x1a\n')
        i = image.index(b'IDAT')
        size, = struct.unpack_from('>I',image,i-4)
        self.assertEqual(zlib.decompress(image[i+4:i+4+size]), b'\x00\xffc7')


if __name__ == '__main__':
    unittest.main()
