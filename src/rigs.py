"""Two isolated B32 test rigs. All names and references are created here."""
from __future__ import annotations

import math

from b32_native import mechanism_info, near, same_doc, save_new


def style(doc, obj, color=None, hidden=False, *, width=None):
    sel = doc.Selection
    if sel.Count2:
        raise RuntimeError('Unexpected selection in new test part')
    try:
        sel.Add(obj)
        if color:
            sel.VisProperties.SetRealColor(*color, 1)
        if width is not None:
            sel.VisProperties.SetRealWidth(width, 1)
        if hidden:
            sel.VisProperties.SetShow(1)
    finally:
        sel.Clear()


def pad(part, label, plane, height, *, polygon=(), circles=(), span=None):
    body = part.MainBody
    part.InWorkObject = body
    sketch = body.Sketches.Add(plane)
    sketch.Name = label+'_Sketch'
    f = sketch.OpenEdition()
    try:
        if polygon:
            for a, b in zip(polygon, polygon[1:]+polygon[:1]):
                f.CreateLine(*a, *b)
        if span is not None:
            r = 14.
            f.CreateLine(0., -r, span, -r)
            f.CreateCircle(span, 0., r, 1.5*math.pi, 2.5*math.pi)
            f.CreateLine(span, r, 0., r)
            f.CreateCircle(0., 0., r, .5*math.pi, 1.5*math.pi)
        for x, y, r in circles:
            f.CreateClosedCircle(x, y, r)
    finally:
        sketch.CloseEdition()
    part.Update()
    feature = part.ShapeFactory.AddNewPad(sketch, height)
    feature.Name = label
    part.Update()
    if not part.IsUpToDate(feature):
        raise RuntimeError('Pad was not updated')
    return feature


def component(app, folder, title, kind, span, fixed):
    doc = app.Documents.Add('Part')
    doc.Product.PartNumber = title
    p = doc.Part
    grp = p.HybridBodies.Add()
    grp.Name = 'Kin_References'
    factory = p.HybridShapeFactory
    xy = p.OriginElements.PlaneXY
    ref = p.CreateReferenceFromObject

    def put(obj, name):
        grp.AppendHybridShape(obj)
        obj.Name = name
        p.UpdateObject(obj)
        return obj

    def plane(label, z):
        return ref(put(factory.AddNewPlaneOffset(xy, z, False), label))

    def point(label, x, z):
        return put(factory.AddNewPointCoord(x, 0., z), label)

    start = point('AxisStart', 0., 0.)
    end = point('AxisEnd', 0., 50.)
    put(factory.AddNewLinePtPt(ref(start), ref(end)), 'PivotAxis')
    if kind == 'hinge':
        plane('PivotDatum', 8.5)
        if fixed:
            corners = [(-48., -21.), (-42., -27.), (16., -27.), (22., -21.),
                       (22., 21.), (16., 27.), (-42., 27.), (-48., 21.)]
            holes = [(x, y, 3.5) for x in (-38., 12.) for y in (-17., 17.)]
            pad(p, 'BasePlate', xy, 8., polygon=corners, circles=holes)
            pad(p, 'IntegralPin', plane('PinSeat', 8.), 13., circles=[(0., 0., 6.)])
            expected = (70*54-4*18-4*math.pi*3.5**2)*8+math.pi*36*13
        else:
            point('Tip', span, 13.)
            holes = [(0., 0., 6.25), (span, 0., 5.)]
            holes += [(span*u, 0., 6.) for u in (.26, .50, .74)]
            pad(p, 'Lever', plane('ArmSeat', 9.), 8., span=span, circles=holes)
            expected = (28*span+math.pi*(14**2-6.25**2-3*36-25))*8
    elif kind == 'cylinder':
        if fixed:
            pad(p, 'Bushing', xy, 8., polygon=[(-21., -21.), (21., -21.), (21., 21.), (-21., 21.)],
                circles=[(0., 0., 7.)])
            expected = 8*(42**2-49*math.pi)
        else:
            point('Tip', 5., 28.)
            pad(p, 'SlideRod', xy, 28., circles=[(0., 0., 6.)])
            expected = 28*36*math.pi
    else:
        raise ValueError("Unknown rig")
    style(doc, grp, hidden=True)
    style(doc, p.MainBody, (58, 111, 160) if fixed else (236, 147, 44))
    p.Update()
    measured = doc.GetWorkbench('SPAWorkbench').GetMeasurable(ref(p.MainBody)).Volume*1e9
    near([measured], [expected], .005)
    same_doc(app, doc)
    save_new(doc, folder/(title+'.CATPart'))
    return doc, measured


def add_joint(doc, kind):
    """Use the exact reference order specified by CAAKiiMechanismCreation."""
    root = doc.Product
    root.ApplyWorkMode(2)  # DESIGN_MODE
    mechanisms = root.GetTechnologicalObject('Mechanisms')
    if root.Products.Count != 2 or mechanisms.Count != 0:
        raise ValueError('Only fresh two-part fixtures are accepted')
    references = []
    elements = ['PivotAxis', 'PivotDatum'] if kind == 'hinge' else ['PivotAxis']
    for geom in elements:
        for i in (1, 2):
            path = f'{root.PartNumber}/{root.Products.Item(i).Name}/!{geom}'
            references.append(root.CreateReferenceFromName(path))
    m = mechanisms.Add()
    m.Name = 'Hinge_Z' if kind == 'hinge' else 'Cylinder_Z'
    m.FixedPart = root.Products.Item(1)
    joint_type = 'CATKinRevoluteJoint' if kind == 'hinge' else 'CATKinCylindricalJoint'
    # AddJoint has an [in,out] argument. Read the object back instead of assuming a return type.
    m.AddJoint(joint_type, tuple(references))
    joint = m.Joints.Item(1)
    joint.Name = 'Pivot_Z' if kind == 'hinge' else 'Slide_Z'
    if kind == 'cylinder':
        m.AddCommand('CATKinLengthCmd', joint).Name = 'Stroke'
    m.AddCommand('CATKinAngleCmd', joint).Name = 'Angle'
    root.Update()
    m.Update()
    info = mechanism_info(m)
    if info['joint_types'] != [joint_type] or info['commands'] != (1 if kind == 'hinge' else 2):
        raise RuntimeError('Unexpected joint type')
    return info


def build(app, folder, token, kind, span):
    if kind not in ('hinge', 'cylinder') or not 80 <= span <= 180:
        raise ValueError("Invalid fixture specification")
    parts, volumes = [], {}
    for fixed in (True, False):
        name = ('Fixed_' if fixed else 'Moving_')+token
        child, volume = component(app, folder, name, kind, span, fixed)
        parts.append(child)
        volumes[child.Name] = volume
    product = app.Documents.Add('Product')
    title = ('Hinge_' if kind == 'hinge' else 'Cylinder_')+token
    product.Product.PartNumber = title
    for child in parts:
        product.Product.Products.AddExternalComponent(child)
    product.Product.Update()
    same_doc(app, product)
    info = add_joint(product, kind)
    same_doc(app, product)
    product_path = folder/(title+'.CATProduct')
    app.ActiveWindow.ActiveViewer.Reframe()
    save_new(product, product_path)
    if not all(d.Saved for d in parts):
        raise RuntimeError('Unexpected unsaved reference. The test files were left open.')
    product.Close()
    for child in reversed(parts):
        child.Close()
    return product_path, volumes, info
