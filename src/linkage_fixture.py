"""Disposable planar linkage with named native datums, independent of customer files."""
from __future__ import annotations

import math

import b32_native as n
import rigs
import study_models as models

ROLES = ("Frame", "Crank", "Coupler", "Rocker")
SPANS = (120., 35., 105., 80.)  # AD, AB, BC, DC


def layout():
    ground, crank, coupler, rocker = SPANS
    gap = ground - crank
    x = (coupler**2 - rocker**2 + gap**2)/(2.*gap)
    return {"A": (0., 0.), "B": (crank, 0.), "C": (crank+x, math.sqrt(coupler**2-x**2)),
            "D": (ground, 0.)}


def offset(a, b, u, v):
    length = math.dist(a, b)
    c, s = (b[0]-a[0])/length, (b[1]-a[1])/length
    return a[0]+c*u-s*v, a[1]+s*u+c*v


def _part(app, folder, tag, role, ends, z, rgb):
    doc = app.Documents.Add('Part')
    doc.Product.PartNumber = role + '_' + tag
    p = doc.Part
    f = p.HybridShapeFactory
    group = p.HybridBodies.Add()
    group.Name = 'Axes'
    ref = p.CreateReferenceFromObject
    xy = p.OriginElements.PlaneXY

    def put(shape, name):
        group.AppendHybridShape(shape)
        shape.Name = name
        p.UpdateObject(shape)
        return shape

    def point(x, y, h, name):
        return put(f.AddNewPointCoord(x, y, h), name)

    def plane(h, name):
        return put(f.AddNewPlaneOffset(xy, float(h), False), name)

    pts = layout()
    pubs = []
    for key in ends:
        x, y = pts[key]
        start = point(x, y, 0., key+'0')
        end = point(x, y, 30., key+'1')
        axis = put(f.AddNewLinePtPt(ref(start), ref(end)), 'Axis'+key)
        face = plane(7. if key in 'AD' else 15., 'Seat'+key)
        pubs.extend([('Axis'+key, axis), ('Seat'+key, face)])

    a, b = [pts[k] for k in ends]
    length = math.dist(a, b)
    mid = offset(a, b, length*.5, 4. if role == 'Coupler' else 0.)
    marker = point(*mid, z+3., 'Tracer')
    pubs.append(('Tracer', marker))
    models._publish(doc, pubs)
    radius = 11. if role == 'Frame' else 8.
    outline = models._outline(-radius, -radius, length+radius, radius, 4.)
    holes = [(*a, 3.25), (*b, 3.25)] if role != 'Frame' else []
    if role == 'Frame':
        holes.extend((x, 0., 3.5) for x in (20., 100.))
    if role == 'Coupler':
        holes.extend((*offset(a, b, length*u, 0.), 3.) for u in (.24, .76))
    support = xy if not z else ref(plane(z, 'Bottom'))
    rigs.pad(p, role, support, 6., polygon=[offset(a, b, *q) for q in outline], circles=holes)
    if role == 'Frame':
        rigs.pad(p, 'Pivots', ref(plane(6., 'Pins')), 9., circles=[(*a, 3.), (*b, 3.)])
    rigs.style(doc, group, hidden=True)
    rigs.style(doc, p.MainBody, rgb)
    p.Update()
    n.same_doc(app, doc)
    n.save_new(doc, folder/(doc.Product.PartNumber+'.CATPart'))
    return doc


def make(app, folder, tag, kind):
    if kind not in ('four_bar', 'serial_2r'):
        raise ValueError('Use four_bar or serial_2r')
    count = 4 if kind == 'four_bar' else 3
    dimensions = [('AD', 0., (66, 112, 154)), ('AB', 8., (230, 141, 35)),
                  ('BC', 16., (32, 158, 137)), ('DC', 8., (165, 90, 175))]
    parts = [_part(app, folder, tag, role, *cfg) for role, cfg in zip(ROLES[:count], dimensions)]
    return models.new_assembly(app, folder, tag, parts, [n.IDENTITY]*count), []


def specification(paths, kind):
    closed = kind == 'four_bar'
    pairs = [(0, 1, 'A'), (1, 2, 'B')]
    if closed:
        pairs.extend([(2, 3, 'C'), (0, 3, 'D')])
    edges = [dict(kind='revolute', first=paths[a], second=paths[b],
                  first_axis='pub:Axis'+k, second_axis='pub:Axis'+k,
                  first_plane='pub:Seat'+k, second_plane='pub:Seat'+k,
                  driven=not closed or k == 'A') for a, b, k in pairs]
    return dict(fixed=paths[0], joints=edges)
