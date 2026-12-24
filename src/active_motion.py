"""Explicit, opt-in operations on *the active* already-open assembly. Never save or close it."""
from __future__ import annotations

import math
from pathlib import Path
import re
import time
import uuid

import b32_native as n
import geometry as g
import joints
import native_dmu as dmu
import overlays
from session import container, sha
import trace_shapes
import traces


UNITS = {'CATKinAngleCmd': 'deg', 'CATKinLengthCmd': 'mm'}


def active(session, name, consent):
    if consent is not True:
        raise PermissionError('Explicit consent for the active CATProduct is required')
    if session.current is not None:
        raise PermissionError('Finish the owned study or demo before accessing an existing mechanism')
    app = n.attach()
    doc = n.product_document(app, name)
    if not Path(doc.FullName).is_absolute() or not doc.Path:
        raise PermissionError('Save the assembly under a distinct name first')
    auth = n.environment(app)['authorized']
    if not auth.get('KIN.prd') or not auth.get('SPA.prd'):
        raise PermissionError('KIN and SPA authorization required')
    return app, doc


def check_vector(types, values):
    if not 1 <= len(types) == len(values) <= 6 or any(t not in UNITS for t in types):
        raise ValueError('Provide 1..6 values for native angle or length commands in their original order')
    return [joints.scalar(x, 'revolute' if UNITS[t]=='deg' else 'prismatic')
            for t, x in zip(types, values, strict=True)]


def poses(m):
    result = {}
    for i in range(1, int(m.NbProducts)+1):
        member = m.GetProduct(i)
        if member.Name in result:
            raise ValueError('Ambiguous member names')
        result[member.Name] = g.check_rigid(n.placement(member))
    return result


def prepare(session, name, index, expected_mechanism, expected_values, consent, *, manual):
    app, doc = active(session, name, consent)
    m = n.get_mechanism(doc, index)
    info = n.mechanism_info(m)
    if m.Name != expected_mechanism or not 2 <= info['products'] <= 64:
        raise PermissionError('Wrong mechanism name or unsupported member count')
    current = check_vector(info['command_types'], n.values(m))
    n.near(current, check_vector(info['command_types'], expected_values), 1.e-5)
    if manual:
        params = dmu.native_command_parameters(doc.Product, m)
        if any(p.OptionalRelation is not None or p.ReadOnly for p in params):
            raise PermissionError('Command already law-driven, locked or formula-driven. No direct override.')
    before = poses(m)
    if info['fixed'] not in before:
        raise ValueError('Fixed member missing from mechanism')
    return app, doc, m, info, current, before


def check_restore(doc, m, initial, before):
    n.near(n.values(m), initial, 1.e-5)
    actual = poses(m)
    for key, pose in before.items():
        n.near(actual[key], pose, joints.POSE_TOL)
    return dict(commands=n.values(m), members_verified=len(before), document_saved_flag=bool(doc.Saved))


def solve(app, doc, m, info, before, target):
    n.same_doc(app, doc)
    if m.Name != info['name'] or m.FixedPart.Name != info['fixed']:
        raise RuntimeError('The active mechanism changed')
    m.PutCommandValues(tuple(target))
    observed = n.values(m)
    n.near(observed, target, 1.e-5)
    placement = poses(m)
    n.near(placement[info['fixed']], before[info['fixed']], joints.POSE_TOL)
    return dict(commands=observed, placements=placement, max_closure_error_mm=None)


def drive(session, document, index, mechanism, expected, target, consent, restore):
    app, doc, m, info, initial, before = prepare(session, document, index, mechanism, expected, consent,
                                                manual=True)
    values = check_vector(info['command_types'], target)
    prior_saved = bool(doc.Saved)
    result = restored = None
    try:
        result = solve(app, doc, m, info, before, values)
        app.ActiveWindow.ActiveViewer.Update()
    finally:
        if restore or result is None:
            solve(app, doc, m, info, before, initial)
            restored = check_restore(doc, m, initial, before)
            app.ActiveWindow.ActiveViewer.Update()
    changed = [k for k, v in result['placements'].items() if math.dist(v, before[k]) > 1.e-6]
    return dict(document=document, mechanism=mechanism, initial=initial, target=values, **result,
                units=[UNITS[k] for k in info['command_types']], moved=changed,
                restored=restored, saved_by_server=False, saved_flag_before=prior_saved,
                saved_flag_after=bool(doc.Saved), closure_verified=False)


def trace(session, document, index, mechanism, expected, commands, markers, step, consent, insert):
    """Resolve, measure, and restore real active members before creating a new external curve."""
    app, doc, m, info, initial, before = prepare(session, document, index, mechanism, expected, consent,
                                                manual=True)
    units = {UNITS[k] for k in info['command_types']}
    if len(units) != 1:
        raise ValueError('Use a homogeneous set of angle or length drives for a trace')
    unit = units.pop()
    if unit == 'mm' and len(initial) != 1:
        raise ValueError('Multiple slides are not supported for this path')
    members = [k for k in info['members'] if k != info['fixed']]
    items, errors = g.walk(doc)
    if errors:
        raise ValueError('Unresolved part occurrences')
    for key in members:
        if '/' in key or g.choose(items, key).path != key:
            raise ValueError('Trace requires top-level CATPart members')
    meta = dict(kind='linkage', driven=list(range(1, len(initial)+1)),
                links=[info['fixed'], *members], unit=unit, axis=[0., 0., 1.])
    grid_meta = meta if unit == 'deg' else dict(kind='prismatic')
    series = traces.grid(grid_meta, commands, step)
    if len(series) < 3:
        raise ValueError('Use at least three positions to fit a general active mechanism path')
    if len(markers)*len(series) > traces.MAX_READINGS:
        raise ValueError('Reduce the trace to 1444 readings or less')
    refs = traces.resolve_markers(doc, items, meta, markers)
    spa = doc.GetWorkbench('SPAWorkbench')
    rows = []
    high = 0.
    try:
        for vector in series:
            row = solve(app, doc, m, info, before, vector)
            hits = []
            for part, ref in refs:
                pt = n.output(spa.GetMeasurableInContext(ref.ref, part.instance), 'GetPoint', 3)
                xyz = g.point(row['placements'][part.path], ref.row['local']['origin_mm'])
                gap = math.dist(xyz, pt)
                if not math.isfinite(gap) or gap > traces.POINT_TOL:
                    raise RuntimeError('SPA and actual member placement disagree')
                hits.append(dict(xyz_mm=pt, error_mm=gap))
                high = max(high, gap)
            rows.append(dict(row, points=hits))
    finally:
        solve(app, doc, m, info, before, initial)
        restored = check_restore(doc, m, initial, before)
    uid = uuid.uuid4().hex[:12]
    folder = container('active_'+uid)
    directory = folder/('trace_'+uid)
    directory.mkdir(exist_ok=False)
    data = dict(trace_id=uid, source_study=doc.Name, markers=markers, initial=initial, unit=unit,
                samples=rows, references=[r.row for _, r in refs], mechanism=mechanism)
    path = traces.save_data(directory, data)
    sp = dict(name=doc.Name, folder=folder, joint=meta, mechanism_index=index,
              traces={uid: (path, sha(path))})
    # A lone angular drive on a general mechanism need not produce a circle.
    exported = trace_shapes.export(app, doc, sp, items, uid, 'spline', False)
    occurrence = overlays.insert(app, doc, folder, exported, True) if insert else None
    check_restore(doc, m, initial, before)
    return dict(document=document, mechanism=mechanism, poses=len(series), max_marker_error_mm=high,
                restored=restored, saved_by_server=False, saved_flag_after=bool(doc.Saved),
                trajectory=exported, inserted=occurrence, json=str(path), closure_verified=False)


def visibility(session, document, instance, visible, consent):
    app, doc = active(session, document, consent)
    item = g.component(doc, instance)
    if ('/' in item.path or not re.fullmatch(r'Trajectory_[0-9a-f]{12}', item.part_number)
            or item.document.Name != item.part_number+'.CATPart'):
        raise PermissionError('Specify an exact top-level MCP trajectory instance')
    state = overlays.show(doc, item.instance, visible)
    app.ActiveWindow.ActiveViewer.Update()
    return dict(document=document, instance=item.path, visible=state, saved_by_server=False,
                saved_flag_after=bool(doc.Saved))


def play(session, document, index, mechanism, expected, kind, name, times, pace, consent):
    """Play an already saved MCP study again, including after server/CATIA restart."""
    app, doc, m, info, initial, before = prepare(session, document, index, mechanism, expected, consent,
                                                manual=False)
    if doc.Product.GetTechnologicalObject('Mechanisms').Count != 1:
        raise ValueError('Active playback requires one unambiguous mechanism')
    clock = dmu.clock_parameter(doc.Product, m)
    n.near([clock.Value], [0.])
    duration = dmu.seconds(clock.RangeMax)
    times = dmu.sample_times(times, duration)
    if pace and sum(abs(x-y) for x, y in zip(times, times[1:])) > 30.:
        raise ValueError('Limit paced viewing to 30 seconds of travel')
    replay = kind == 'replay'
    if replay:
        if not re.fullmatch(r'MCP_Replay_[0-9a-f]{8}', name):
            raise ValueError('Use the saved Replay name returned by kin_create_replay')
        meta = dmu.describe(doc, m)
        if meta.get('recording_stale'):
            raise ValueError('Crank_AB differs from the static Replay. Play the simulation instead.')
        if meta['replay'] and name != meta['replay']['name']:
            raise ValueError('Use the recording name returned by kin_inspect(include_motion=true)')
        agent = doc.GetWorkbench('ReplayWorkbench').Replays.GetItem(name)
        names = [agent.GetProduct(k).Name for k in range(1, agent.GetNbProductMotion()+1)]
        if sorted(names) != sorted(k for k in before if k != info['fixed']):
            raise ValueError('The recorded product channels do not match the active mechanism')
    else:
        if kind != 'simulation' or name != 'MCP_MotionExperiment':
            raise ValueError('Use the exact stored MCP experiment name')
        agent = dmu.scenario(doc, dict(experiment=name, sequence='MCP_MotionProgram'))
    adjusted = mechanism == 'Kinematics_Adjustable4R'
    if adjusted:
        import adjustable
        length = adjustable.check_length(doc.Product.Parameters.Item('Crank_AB').Value)
        n.near(initial, [0., length-adjustable.NOMINAL], 1.e-5)
        products = doc.Product.Products
        if products.Count != 6 or [products.Item(i).Name for i in range(1,6)] != info['members']:
            raise PermissionError('Unexpected adjustable assembly layout')
        shape = products.Item(6).ReferenceProduct.Parent.Part.HybridBodies.Item('Path')
        count = int(shape.HybridShapes.Item('CouplerPath').GetNbControlPoint())
        spec = dict(links=info['members'], length_mm=length, path_points=adjustable.check_count(count))
        adjustable.check_shape(doc, spec)
        if replay:
            adjustable.verify_current(doc, m, spec, initial)
    player = dmu.player_for(doc, agent, duration, replay=replay)
    viewer = app.ActiveWindow.ActiveViewer
    readings = []
    synchronized = False
    start = time.monotonic()
    try:
        if adjusted and not replay:
            # After a manual edit B32 can hold the previous geometry at time zero even
            # though the stroke formula and the GSD curve have already changed.
            n.same_doc(app, doc)
            player.PlayJump(duration/100.)
            player.PlayJump(0.)
            adjustable.verify_current(doc, m, spec, initial)
            updated = poses(m)
            synchronized = any(math.dist(before[k], v)>joints.POSE_TOL for k,v in updated.items())
            before = updated
        for i, t in enumerate(times):
            if pace and i:
                start += abs(t-times[i-1])
                time.sleep(max(0., start-time.monotonic()))
            n.same_doc(app, doc)
            player.PlayJump(t)
            viewer.Update()
            n.near([player.AbsoluteClock], [t], 1.e-6)
            row = dict(time_s=float(player.AbsoluteClock))
            if not replay:
                n.near([clock.Value], [t], 1.e-6)
                at = poses(m)
                n.near(at[info['fixed']], before[info['fixed']], joints.POSE_TOL)
                row.update(commands=n.values(m), moved=[k for k, v in at.items() if math.dist(v, before[k])>1.e-6])
                if adjusted:
                    measured = adjustable.verify_current(doc, m, spec, [360.*t/duration, initial[1]])
                    row.update(length_mm=measured['length_mm'], marker_mm=measured['marker_mm'])
            readings.append(row)
    finally:
        n.same_doc(app, doc)
        player.PlayJump(0.)
        viewer.Update()
        restored = check_restore(doc, m, initial, before)
    return dict(document=document, mechanism=mechanism, name=name, native=kind, solver=not replay,
                restored=restored, frames=len(readings), saved_by_server=False, synchronized_home=synchronized,
                samples=readings if len(readings)<=15 else [readings[0], readings[len(readings)//2], readings[-1]])
