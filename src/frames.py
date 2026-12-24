"""Capture B32's actual viewer. No external renderer, network or image package."""
from __future__ import annotations

import math
import struct
import zlib

from b32_native import output, same_doc


def fixed_camera(app, doc, kind, span, angles, stroke):
    same_doc(app, doc)
    view = app.ActiveWindow.ActiveViewer
    view.RenderingMode = 1
    vp = view.Viewpoint3D
    vp.ProjectionMode = 1
    vp.PutSightDirection((-.60, .75, -1.05))
    vp.PutUpDirection((0., 0., 1.))
    view.Viewpoint3D = vp
    view.Reframe()
    vp = view.Viewpoint3D
    sight = output(vp, 'GetSightDirection', 3)
    up = output(vp, 'GetUpDirection', 3)
    right = [sight[(i+1)%3]*up[(i+2)%3] - sight[(i+2)%3]*up[(i+1)%3] for i in range(3)]
    if kind == 'hinge':
        points = [(x,y,z) for x in (-48.,22.) for y in (-27.,27.) for z in (0.,8.)]
        for a in [*angles, 0.]:
            end = (span*math.cos(math.radians(a)), span*math.sin(math.radians(a)))
            points.extend((end[0]+x, end[1]+y, z)
                          for x in (-14.,14.) for y in (-14.,14.) for z in (9.,17.))
    else:
        points = [(x,y,z) for x in (-21.,21.) for y in (-21.,21.) for z in (0.,28.+stroke)]

    def bounds(direction):
        values = [sum(p[i]*direction[i] for i in range(3)) for p in points]
        return (min(values)+max(values))/2, max(values)-min(values)

    x, width = bounds(right)
    y, height = bounds(up)
    center = [x*right[i]+y*up[i] for i in range(3)]
    vp.PutOrigin(tuple(center[i]-sight[i]*vp.FocusDistance for i in range(3)))
    vp.Zoom = 1.74 * min(view.Width/width, view.Height/height) / min(view.Width,view.Height)
    view.Viewpoint3D = vp
    view.Update()
    return view


def example_camera(view,kind,commands):
    """Fit the complete trajectory of the generated rig in one orthographic frame."""
    from itertools import product
    vp=view.Viewpoint3D
    vp.ProjectionMode=1
    vp.PutSightDirection((-.28,.48,-1.))
    vp.PutUpDirection((0.,1.,0.))
    view.Viewpoint3D=vp
    view.Reframe()
    vp=view.Viewpoint3D
    sight=output(vp,'GetSightDirection',3)
    up=output(vp,'GetUpDirection',3)
    right=[sight[(i+1)%3]*up[(i+2)%3]-sight[(i+2)%3]*up[(i+1)%3] for i in range(3)]
    if kind=='prismatic':
        points=list(product((-36.,109.),(-28.,28.),(0.,6.)))
        points.extend(product((62.,76.),(-9.,9.),(9.,32.)))
        points.extend(product((min(commands)-12.,max(commands)+12.),(-12.,12.),(8.,22.)))
    else:
        points=list(product((-32.,32.),(-28.,28.),(0.,6.)))
        points.extend(product((43.,52.),(43.,52.),(9.,32.)))
        for x in commands:
            c,s=math.cos(math.radians(x)),math.sin(math.radians(x))
            points.extend((a*c-b*s,b*c+a*s,z) for a,b,z in product((-10.,94.),(-10.,10.),(8.,22.)))
    def bounds(v):
        q=[sum(a*b for a,b in zip(pt,v)) for pt in points]
        return (max(q)+min(q))/2.,max(q)-min(q)
    x,w=bounds(right)
    y,h=bounds(up)
    vp.PutOrigin(tuple(x*right[i]+y*up[i]-vp.FocusDistance*sight[i] for i in range(3)))
    vp.Zoom=1.76*min(view.Width/w,view.Height/h)/min(view.Width,view.Height)
    view.Viewpoint3D=vp


def bmp_to_png(data):
    if len(data) < 54 or data[:2] != b'BM':
        raise ValueError("CATIA did not return a BMP")
    offset, = struct.unpack_from('<I', data, 10)
    w,h,planes,bits,compression = struct.unpack_from('<iiHHI', data, 18)
    stride = ((w*3+3)//4)*4
    if (not 0 < w <= 8192 or not 0 < h <= 8192 or offset < 54
            or (planes,bits,compression) != (1,24,0) or offset+stride*h > len(data)):
        raise ValueError('Expected a complete bottom-up 24-bit BMP')
    def chunk(label, payload):
        return (struct.pack('>I',len(payload)) + label + payload
                + struct.pack('>I',zlib.crc32(label+payload)))
    compressor = zlib.compressobj(4)
    blocks = []
    row = bytearray(1+3*w)
    for r in range(h-1,-1,-1):
        begin = offset+r*stride
        data_row = data[begin:begin+3*w]
        row[1::3], row[2::3], row[3::3] = data_row[2::3], data_row[1::3], data_row[0::3]
        blocks.append(compressor.compress(row))
    blocks.append(compressor.flush())
    return (b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',w,h,8,2,0,0,0))
            + chunk(b'IDAT',b''.join(blocks))+chunk(b'IEND',b''))


def capture(app, doc, view, folder, number):
    same_doc(app, doc)
    bmp = folder/f'frame_{number:03d}.bmp'
    png = bmp.with_suffix('.png')
    if bmp.exists() or bmp.is_symlink() or png.exists():
        raise FileExistsError('A frame already exists')
    view.Update()
    view.CaptureToFile(4, str(bmp))
    if bmp.is_symlink() or bmp.stat().st_size > 120*1024*1024:
        raise RuntimeError('Bad viewer output')
    with bmp.open('rb') as f:
        header=f.read(26)
    if len(header)!=26 or min(struct.unpack_from('<ii',header,18))<440:
        bmp.unlink()
        raise RuntimeError('Viewer image is too small. Restore the CATIA window and retry capture.')
    with png.open('xb') as out:
        out.write(bmp_to_png(bmp.read_bytes()))
    bmp.unlink()
    return png.name
