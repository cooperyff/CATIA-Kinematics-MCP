"""Attach verified external GSD parts to their own product. No arbitrary path inputs."""
from __future__ import annotations

from pathlib import Path

import b32_native as n
import geometry as g
from session import checked_folder, sha


def show(doc, occurrence, visible=None):
    """Use CATIA instance show state, not geometry edits. Preserve an existing selection by refusing."""
    selection = doc.Selection
    if selection.Count2:
        raise RuntimeError('Clear the CATIA selection before changing trajectory visibility')
    try:
        selection.Add(occurrence)
        if selection.Count2 != 1:
            raise RuntimeError('Unable to select the trajectory occurrence')
        props = selection.VisProperties
        if visible is not None:
            props.SetShow(0 if visible else 1)
        status, state = props.GetShow()
        if status != 0 or state not in (0, 1):
            raise RuntimeError('Undefined native visibility state')
        result = state == 0
        if visible is not None and result != visible:
            raise RuntimeError('Native show/hide readback failed')
        return result
    finally:
        selection.Clear()


def check_source(folder, entry):
    path = Path(entry['part'])
    checked_folder(folder)
    if (checked_folder(path.parent).parent != folder or path.suffix != '.CATPart'
            or not path.name.startswith('Trajectory_') or sha(path) != entry['sha256']):
        raise PermissionError('Unexpected or changed geometry. No insertion.')
    return path


def insert(app, doc, folder, entry, visible):
    path = check_source(folder, entry)
    n.same_doc(app, doc)
    if doc.Selection.Count2:
        raise RuntimeError('Clear the selection before inserting a trajectory')
    if any(app.Documents.Item(k).Name.casefold() == path.name.casefold()
           for k in range(1, app.Documents.Count+1)):
        raise PermissionError('A trajectory with this document name is already open')
    prior = app.ActiveWindow
    root = doc.Product
    count = root.Products.Count
    child = app.Documents.Open(str(path))
    try:
        n.same_doc(app, child)
        if (Path(child.FullName).resolve() != path or not child.Saved
                or child.Product.PartNumber != path.stem):
            raise RuntimeError('Unexpected trajectory document')
        prior.Activate()
        n.same_doc(app, doc)
        check_source(folder, entry)
        occurrence = root.Products.AddExternalComponent(child)
        if (root.Products.Count != count+1 or occurrence is None
                or occurrence.ReferenceProduct.Parent._oleobj_ != child._oleobj_):
            raise RuntimeError('Component insertion did not return the expected instance')
        # Identity is intentional. Samples were measured in the assembly reference frame.
        n.near(n.placement(occurrence), n.IDENTITY)
        state = show(doc, occurrence, visible)
        app.ActiveWindow.ActiveViewer.Update()
    finally:
        if child.Saved and Path(child.FullName).resolve() == path:
            child.Close()
        prior.Activate()
    n.same_doc(app, doc)
    if Path(occurrence.ReferenceProduct.Parent.FullName).resolve() != path:
        raise RuntimeError('Trajectory link changed')
    return dict(trace_id=entry['trace_id'], instance=occurrence.Name, part=str(path),
                visible=state, coordinate_system='assembly', external_component=True,
                associative=entry.get('associative_to_mechanism', False))


def verify(doc, items, overlays):
    verified = []
    for row in overlays.values():
        item = g.choose(items, row['instance'])
        if Path(item.document.FullName).resolve() != Path(row['part']):
            raise RuntimeError('Unexpected trajectory component document')
        n.near(item.pose, n.IDENTITY)
        if show(doc, item.instance) != row['visible']:
            raise RuntimeError('Unexpected stored trajectory visibility')
        verified.append(dict(row))
    return verified
