"""Native DMU acceptance through the registered Codex MCP channel.

COM in this client manages the exact disposable test files and makes one external
parameter edit like a user. All motion, sampling, model creation and playback use MCP.
"""
from __future__ import annotations

import cmath
from contextlib import contextmanager
import hashlib
import json
import math
from pathlib import Path
import sys

from live_mcp import require, ROOT
from trajectory_live import reject

sys.path.insert(0, str(ROOT/'src'))
import b32_native as n
from session import sha


def read(path):
    return json.loads(Path(path).read_bytes())


def evidence(result):
    require(result['restored'], 'Native timeline did not return to home')
    rows = read(result['report'])['samples']
    require(len(rows) == result['frames'], 'Motion report count mismatch')
    if result['captured']:
        digests = []
        for row in rows:
            path = Path(result['report']).parent/row['frame']
            data = path.read_bytes()
            require(data[:8] == b'\x89PNG\r\n\x1a\n' and len(data)>5000, 'No viewer image')
            digests.append(hashlib.sha256(data).hexdigest())
        require(len(set(digests)) >= 4, 'Too few distinct CATIA images')
        return digests


def confirm_curves(change, expected, full):
    require(change['same_native_spline'], 'Unexpected replacement geometry')
    check = change['check']
    require(abs(check['measured_AB_mm']-expected)<2.e-5, 'Measured pin spacing')
    require(check['max_spa_closure_mm']<2.e-4, 'In-context hinge gap')
    require(check['max_sample_gap_mm']<2.e-4 and check['max_marker_error_mm']<2.e-5, 'Marker mismatch')
    if full:
        require(check['max_midpoint_gap_mm']<.01, 'Sampled between-point gap')
    rows = read(check['report'])['samples']
    high = 0.
    for row in rows:
        angle = math.radians(row['angle_deg'])
        b = cmath.rect(expected, angle)
        delta = 120.-b
        phi = cmath.phase(delta)+math.acos((105.**2+abs(delta)**2-80.**2)/(210.*abs(delta)))
        marker = b + complex(52.5, 4.)*cmath.exp(1j*phi)
        high = max(high, math.dist(row['spa_marker_mm'], [marker.real, marker.imag, 19.]))
    require(high < 2.e-4, 'Independent four-bar marker calculation disagrees with CATIA')
    change['independent_error_mm'] = high


@contextmanager
def reopen_fixture(path, *, commit_test=False):
    path = Path(path).resolve()
    require(path.parent.parent == ROOT/'workspace' and path.parent.name.startswith('study_')
            and path.name == 'Study_'+path.parent.name[6:]+'.CATProduct', 'Refuse a non-test product')
    app = n.attach()
    prior = app.ActiveWindow if app.Windows.Count else None
    require(not any(app.Documents.Item(i).Name == path.name for i in range(1, app.Documents.Count+1)),
            'Test product already loaded')
    digest = sha(path)
    doc = app.Documents.Open(str(path))
    n.same_doc(app, doc)
    require(doc.Saved and Path(doc.FullName).resolve()==path, 'Wrong test document')
    try:
        yield doc
        require(sha(path)==digest, 'Active tools saved the external CATProduct without a request')
    finally:
        n.same_doc(app, doc)
        require(Path(doc.FullName).resolve()==path, 'Refuse to close a different CATProduct')
        # Only this new fixture can be saved. No equivalent implicit save in active_motion.
        if commit_test and not doc.Saved:
            doc.Save()
        if doc.Saved:
            doc.Close()
        if prior is not None:
            prior.Activate()


def existing(tool):
    study = tool('kin_create_study_example', kind='four_bar')
    lease = study.pop('lease')
    try:
        tool('kin_create_linkage', lease=lease, **study['linkage_spec'])
    finally:
        out = tool('kin_finish_study', lease=lease)
    result = dict(assembly=out['assembly'], rejections=[])
    with reopen_fixture(out['assembly'], commit_test=True) as doc:
        state = tool('kin_inspect', document=doc.Name)
        args = dict(document=doc.Name, mechanism=state['mechanism']['name'],
                    expected=state['values'], confirm_active=True)
        for change in [dict(confirm_active=False), dict(expected=[14.]), dict(mechanism='wrong')]:
            reject(tool, result['rejections'], next(iter(change)), 'kin_drive_existing',
                   **{**args, **change}, target=[24.])
        first = tool('kin_drive_existing', **args, target=[37.])
        require(len(first['moved'])==3 and first['restored']['members_verified']==4,
                'Direct existing mechanism motion or restoration failed')
        result['direct'] = first
        tool('kin_drive_existing', **args, target=[12.], restore=False)
        pose = tool('kin_inspect', document=doc.Name)
        require(math.dist(pose['values'], [12.])<1.e-5, 'Direct hold was ignored')
        tool('kin_drive_existing', **{**args, 'expected':pose['values']}, target=[0.], restore=False)
        trace = tool('kin_trace_existing', **args, commands=[[0.], [360.]], max_step=5.,
                     markers=study['markers'][1:2], insert=True)
        require(trace['poses']==73 and trace['inserted']['visible'], 'Insertion failed')
        result['trace'] = trace
        key = trace['inserted']['instance']
        for state in (False, True):
            item = tool('kin_existing_trajectory_visibility', document=doc.Name, instance=key,
                        visible=state, confirm_active=True)
            require(item['visible']==state and not item['saved_by_server'], 'Active show/hide')
        result['server_left_disk_unchanged'] = True
    with reopen_fixture(out['assembly']) as doc:
        rows = tool('kin_components', document=doc.Name)
        require(any(v['path']==key for v in rows['items']), 'Active path link did not persist')
        result['saved_by_fixture_only'] = True
    return result


def timed(tool, kind, capture):
    case = dict(rejections=[])
    four = kind=='four_bar'
    serial = kind=='serial_2r'
    study = tool('kin_create_study_example', kind=kind)
    lease = study.pop('lease')
    case['study'] = study
    end = dict(four_bar=[360.], serial_2r=[90.,-30.], revolute=[82.], prismatic=[48.])[kind]
    profile = 'smoothstep' if serial or kind=='revolute' else 'linear'
    try:
        if four or serial:
            case['mechanism'] = tool('kin_create_linkage', lease=lease, **study['linkage_spec'])
            markers = study['markers'][1:2]
        else:
            fixed, moving = [row['path'] for row in study['components'][:2]]
            case['mechanism'] = tool('kin_create_'+kind+'_joint', lease=lease, fixed=fixed, moving=moving,
                fixed_axis='pub:Axis', moving_axis='pub:Axis', fixed_plane='pub:Datum',
                moving_plane='pub:Datum', marker='Datums/Tracer')
            markers = [dict(component=moving, element='Datums/Tracer')]
        trace = case['trace'] = tool('kin_trace_points', lease=lease, markers=markers,
                                   commands=[[0.]*len(end), end], max_step=3.)
        uid = trace['trace_id']
        if four:
            case['curve'] = tool('kin_create_trajectory_curve', lease=lease, trace_id=uid,
                                 check_midpoints=True)
        inserted = case['overlay'] = tool('kin_insert_trajectory', lease=lease, trace_id=uid)
        require(inserted['visible'] and inserted['inserted'], 'Missing trajectory')
        again = tool('kin_insert_trajectory', lease=lease, trace_id=uid, visible=False)
        require(not again['visible'] and not again['inserted'], 'Duplicate insertion')
        show = tool('kin_trajectory_visibility', lease=lease, trace_id=uid, visible=True)
        require(show['visible'], 'Visibility readback')
        reject(tool, case['rejections'], 'no law', 'kin_create_simulation', lease=lease)
        case['law'] = tool('kin_create_motion_law', lease=lease, end=end, duration_s=6., profile=profile)
        reject(tool, case['rejections'], 'duplicate law', 'kin_create_motion_law',
               lease=lease, end=end, duration_s=5.)
        case['simulation'] = tool('kin_create_simulation', lease=lease)
        reject(tool, case['rejections'], 'late time', 'kin_run_simulation', lease=lease, times_s=[6.001])
        held = tool('kin_run_simulation', lease=lease, times_s=[1.5], restore=False)
        u = .25 if profile=='linear' else .15625
        require(math.dist(held['last']['commands'], [x*u for x in end])<1.e-5, 'Law mismatch')
        tool('kin_restore', lease=lease)
        play_and_record(tool, case, lease, capture and four, 121 if four else 17)
    finally:
        finished = case['finish'] = tool('kin_finish_study', lease=lease)
    require(finished['components_verified']==len(study['components'])+1, 'Component count after reopen')
    require(finished['overlays_verified'][0]['visible'], 'Hidden on reopen')
    require(finished['native_verified']['replay']['positions']==case['record']['positions'],
            'Reopened recording sample count mismatch')
    return case


def play_and_record(tool, case, lease, capture, count):
    times = [0., .75, 1.5, 2.25, 3., 3.75, 4.5, 5.25, 6.]
    run = case['run'] = tool('kin_run_simulation', lease=lease, times_s=times, capture=capture)
    before = evidence(run)
    record = case['record'] = tool('kin_create_replay', lease=lease, samples=count)
    require(record['positions']==len(record['channels'])*count and record['max_matrix_component_error']<2.e-5,
            'Native Replay readback')
    replay = case['playback'] = tool('kin_play_replay', lease=lease, times_s=times, capture=capture)
    after = evidence(replay)
    require(run['solver'] and not replay['solver'], 'Mistaking recorded playback for a solve')
    if capture:
        case['same_png_frames'] = sum(x==y for x,y in zip(before, after, strict=True))
        require(case['same_png_frames']>=4, 'Replay and solved views differ at most capture times')


def adjustable(tool, capture):
    product = tool('kin_create_adjustable_four_bar', path_points=72, duration_s=6.)
    lease = product.pop('lease')
    case = dict(study=product, changes=[], rejections=[])
    try:
        for value in (32.,44.,42.,35.):
            full = value in (42.,35.)
            out = tool('kin_set_crank_length', lease=lease, length_mm=value, detailed=full)
            confirm_curves(out, value, full)
            case['changes'].append(out)
            if capture and full:
                out['view'] = tool('kin_run_simulation', lease=lease, times_s=[0.,1.5,3.,4.5,6.], capture=True)
                evidence(out['view'])
        require(abs(case['changes'][-1]['after']['path_length_mm']-product['curve']['path_length_mm'])<.001,
                'Path at nominal length was not restored')
        play_and_record(tool, case, lease, capture, 121)
        reject(tool, case['rejections'], 'static recording', 'kin_set_crank_length', lease=lease, length_mm=42.)
    finally:
        case['finish'] = tool('kin_finish_study', lease=lease)
    require(case['finish']['native_verified']['curve']['closed'], 'Missing linked curve')
    return case


def repeat(tool, case):
    result = dict(rejections=[])
    with reopen_fixture(case['finish']['assembly'], commit_test=True) as doc:
        state = tool('kin_inspect', document=doc.Name, include_motion=True)
        require(state['motion']['replay']['name'] == case['record']['name'] and doc.Saved,
                'Cannot recover Replay name without modifying the product')
        result['motion'] = state['motion']
        args = dict(document=doc.Name, mechanism=state['mechanism']['name'],
                    expected=state['values'], confirm_active=True)
        reject(tool, result['rejections'], 'manual override', 'kin_drive_existing', **args, target=[23.])
        for k, name in [('simulation',case['simulation']['experiment']), ('replay',case['record']['name'])]:
            answer = tool('kin_play_existing', **args, kind=k, name=name, times_s=[0.,1.5,3.,4.5,6.])
            require(answer['frames']==5 and not answer['saved_by_server'], 'Reopened playback failed')
            if k=='simulation':
                require(abs(answer['samples'][1]['commands'][0]-90.)<1.e-5, 'Reopened angle mismatch')
            result[k] = answer
    return result


def edit_after_restart(tool, case):
    """A user-like external Length edit + Product.Update on this test fixture only."""
    result = dict(rejections=[])
    with reopen_fixture(case['finish']['assembly'], commit_test=True) as doc:
        state = tool('kin_inspect', document=doc.Name, include_motion=True)
        require(state['motion']['crank_AB_mm']==35. and state['motion']['recorded_AB_mm']==35.,
                'Unexpected initial settings')
        require(doc.Saved, 'Read-only lookup dirtied the product')
        root = doc.Product
        child = root.Products.Item(6).ReferenceProduct.Parent
        require(Path(child.FullName).parent == Path(doc.FullName).parent
                and child.Name.startswith('Trajectory_'), 'Unsafe linked part')
        param = root.Parameters.Item('Crank_AB')
        part = child.Part
        def curve():
            return part.HybridBodies.Item('Path').HybridShapes.Item('CouplerPath')
        spline = curve()
        spa = child.GetWorkbench('SPAWorkbench')
        result['edit'] = []
        try:
            for mm in [42.,35.]:
                param.ValuateFromString(str(mm)+'mm')
                root.Update()
                require(spline._oleobj_ == curve()._oleobj_, 'Original native feature was replaced')
                native_length = spa.GetMeasurable(part.CreateReferenceFromObject(spline)).Length
                require(abs(native_length - (206.634524 if mm==42. else 171.815103)) < .001,
                        'Manual parameter did not update spline before the solver ran')
                state = tool('kin_inspect', document=doc.Name, include_motion=True)
                require(state['motion']['recording_stale'] == (mm==42.), 'Stale Replay flag')
                args = dict(document=doc.Name, mechanism=state['mechanism']['name'], expected=state['values'],
                            confirm_active=True, times_s=[0.,1.5,3.,4.5,6.])
                if mm == 42.:
                    reject(tool, result['rejections'], 'stale recording', 'kin_play_existing',
                           **args, kind='replay', name=case['record']['name'])
                check = tool('kin_play_existing', **args, kind='simulation', name=state['motion']['experiment'])
                require(all(abs(x['length_mm']-mm)<2.e-4 for x in check['samples']), 'Wrong solved length')
                result['edit'].append(dict(AB_mm=mm, curve_length_before_solve_mm=native_length,
                                           same_feature=True, motion=check))
            result['recording'] = tool('kin_play_existing', **args, kind='replay',
                                       name=state['motion']['replay']['name'])
        finally:
            if abs(param.Value-35.)>1.e-6:
                param.ValuateFromString('35mm')
                root.Update()
            if not child.Saved:
                child.Save()
    return result


def run(tool, capture=False):
    report = dict()
    for kind in ('revolute', 'prismatic', 'serial_2r', 'four_bar'):
        report[kind] = timed(tool, kind, capture)
        print('Native time, replay, reopen', kind, report[kind]['finish']['assembly'], flush=True)
    report['active'] = existing(tool)
    report['repeat'] = repeat(tool, report['four_bar'])
    report['adjustable'] = adjustable(tool, capture)
    report['external_edit'] = edit_after_restart(tool, report['adjustable'])
    print('Verified the adjustable linkage', report['adjustable']['finish']['assembly'], flush=True)
    return report
