"""Minimal native bridge for CATIA V5-6R2022. Does not run macros or launch CATIA."""
from __future__ import annotations

import math
from datetime import datetime
from pathlib import Path

import pythoncom as pc
import win32com.client as win

IDENTITY = [1., 0., 0., 0., 1., 0., 0., 0., 1., 0., 0., 0.]


def attach():
    app = win.GetActiveObject("CATIA.Application")
    if int(app.SystemConfiguration.Release) != 32 or 'b32' not in Path(app.FullName.lower()).parts:
        raise RuntimeError("Expected an already running B32 / V5-6R2022 session")
    return app


def output(obj, name, n, *inputs, strings=False):
    """Read CATSafeArrayVariant in place. B32 IDispatch type info omits BYREF."""
    if not 0 < n <= 4096:
        raise ValueError("Unexpected result array size")
    dispatch = obj._oleobj_
    array = pc.VT_ARRAY | pc.VT_VARIANT | pc.VT_BYREF
    argtypes = tuple((pc.VT_DISPATCH, 1) for _ in inputs) + ((array, 3),)
    result = dispatch.InvokeTypes(
        dispatch.GetIDsOfNames(name), 0, pc.DISPATCH_METHOD, (pc.VT_VOID, 0),
        argtypes, *inputs, (('',) if strings else (0.,)) * n,
    )
    if len(result) != n:
        raise ValueError(f"Unexpected length for {name}")
    if strings:
        return tuple(str(x) for x in result)
    numbers = [float(x) for x in result]
    if not all(math.isfinite(x) for x in numbers):
        raise ValueError(f"Non-finite values from {name}")
    return numbers


def environment(app):
    cfg = app.SystemConfiguration
    known = output(cfg, 'GetProductNames', int(cfg.ProductCount), strings=True)
    names = ('KIN.prd', 'SPA.prd', 'ASD.prd', 'DMN.prd')
    return {
        'version': int(cfg.Version), 'release': int(cfg.Release),
        'service_pack': int(cfg.ServicePack), 'product_count': len(known),
        'authorized': {n: bool(cfg.IsProductAuthorized(n)) if n in known else None for n in names},
        'observed': datetime.now().astimezone().isoformat(timespec='seconds'),
    }


def mechanism_info(m):
    n, j, c = int(m.NbProducts), int(m.NbJoints), int(m.NbCommands)
    if n + j + c > 500:
        raise ValueError('Too many members for single-query inspection')
    return dict(name=m.Name, fixed=m.FixedPart.Name, nb_dof=int(m.NbDof),
                joints=j, commands=c, products=n,
                joint_types=[str(m.Joints.Item(i).Type) for i in range(1, j+1)],
                command_types=[str(m.Commands.Item(i).Type) for i in range(1, c+1)],
                members=[m.GetProduct(i).Name for i in range(1, n+1)])


def values(m):
    return output(m, 'GetCommandValues', int(m.NbCommands)) if m.NbCommands else []


def motion(m, part):
    return output(m, 'GetProductMotion', 12, part)


def placement(prod):
    return output(prod.Position, 'GetComponents', 12)


def near(observed, expected, tol=1e-6):
    if len(observed) != len(expected) or not all(
        math.isfinite(x) and math.isfinite(y) and abs(x-y) <= tol
        for x, y in zip(observed, expected)
    ):
        raise ValueError(f"Check failed, got {observed}, expected {expected}, tolerance {tol}")


def product_document(app, name):
    if not name or not name.lower().endswith('.catproduct'):
        raise ValueError('Specify the full active document name ending in .CATProduct')
    doc = app.ActiveDocument
    if doc.Name != name:
        raise RuntimeError("Active document mismatch")
    return doc


def get_mechanism(doc, idx=1):
    collection = doc.Product.GetTechnologicalObject('Mechanisms')
    if idx < 1 or idx > collection.Count:
        raise ValueError('Invalid mechanism index')
    return collection.Item(idx)


def moving_member(m):
    fixed = m.FixedPart.Name
    mover, = [m.GetProduct(i) for i in range(1, m.NbProducts+1)
              if m.GetProduct(i).Name != fixed]
    return mover


def read_point(doc, part, label):
    native_part = part.ReferenceProduct.Parent.Part
    point = native_part.HybridBodies.Item('Kin_References').HybridShapes.Item(label)
    ref = native_part.CreateReferenceFromObject(point)
    spa = doc.GetWorkbench('SPAWorkbench')
    return output(spa.GetMeasurableInContext(ref, part), 'GetPoint', 3)


def same_doc(app, doc):
    active = app.ActiveDocument
    if active._oleobj_ != doc._oleobj_ or active.FullName != doc.FullName:
        raise RuntimeError('Active window changed. No other CATIA document may be targeted.')


def save_new(doc, path):
    if path.exists() or path.is_symlink():
        raise FileExistsError(path)
    doc.SaveAs(str(path))
    if Path(doc.FullName).resolve() != path or not doc.Saved or path.stat().st_size <= 512:
        raise RuntimeError('CATIA failed to save a new file')
