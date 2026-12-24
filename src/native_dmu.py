"""CATIA B32 native timed mechanisms, SIM sequences/experiments and Replay tracks.

These are deliberately different operations. Only a law + simulation solves the mechanism
in time. CATIA Replay displays prerecorded product matrices and is not used for measurement.
"""
from __future__ import annotations

import json
import math
import time
import uuid

import pythoncom as pc

import b32_native as n
import frames
import geometry as g
import joints
import linkages
import traces
from session import checked_folder


def bounded(value, low, high, label):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f'{label} must be finite and in [{low}, {high}]')
    return float(value)


def seconds(t):
    return bounded(t, .01, 3600., 'duration_s')


def number(x):
    # CATIA formulas use explicit units. Only trusted numeric constants go into expressions.
    s = f'{x:.12f}'.rstrip('0').rstrip('.')
    return '0' if s == '-0' else s


def expressions(clock, start, end, unit, duration, profile):
    """Build explicit Knowledgeware expressions, never evaluate user-supplied formula strings."""
    if unit not in ('deg', 'mm') or profile not in ('linear', 'smoothstep'):
        raise ValueError('Unsupported native law or command unit')
    if not 1 <= len(start) == len(end) <= 6:
        raise ValueError('One target per native command is required')
    u = f'({clock} / {number(seconds(duration))}s)'
    if profile == 'smoothstep':
        u = f'({u} * {u} * (3 - 2 * {u}))'
    result = []
    for a, b in zip(start, end, strict=True):
        for x in (a, b):
            bounded(x, -100000., 100000., 'command')
        sign = '-' if b < a else '+'
        result.append(f'{number(a)}{unit} {sign} {number(abs(b-a))}{unit} * {u}')
    if max(abs(x-y) for x, y in zip(start, end, strict=True)) < 1.e-6:
        raise ValueError('Specify a target different from home')
    return result


def at_time(law, t):
    u = bounded(t, 0., law['duration_s'], 'time_s') / law['duration_s']
    if law['profile'] == 'smoothstep':
        u = u*u*(3.-2.*u)
    return [x+(y-x)*u for x, y in zip(law['start'], law['end'], strict=True)]


def native_command_parameters(root, mech):
    """Avoid localized parameter labels such as Angle/角度."""
    commands = []
    for i in range(1, int(mech.NbCommands)+1):
        params = root.Parameters.SubList(mech.Commands.Item(i), True)
        if params.Count != 1:
            raise ValueError('Expected one native parameter per command')
        commands.append(params.Item(1))
    return commands


def clock_parameter(root, mech):
    params = root.Parameters.SubList(mech, True)
    if not 1 <= params.Count <= 256:
        raise ValueError('Unsupported mechanism parameter collection')
    clocks = [p for p in (params.Item(i) for i in range(1, params.Count+1))
              if p.Name.endswith('\\KINTime')]
    if len(clocks) != 1:
        raise ValueError('Expected one native KINTime parameter')
    return clocks[0]


def require_home(doc, meta):
    n.near(n.values(n.get_mechanism(doc)), traces.home_commands(meta), 1.e-5)
    group = doc.Product.Products
    for i in range(1, group.Count+1):
        prod = group.Item(i)
        n.near(n.placement(prod), meta['home_placements'][prod.Name], joints.POSE_TOL)


def assign_law(doc, meta, target, duration, profile):
    require_home(doc, meta)
    start = traces.home_commands(meta)
    end = traces.validate_commands(meta, target)
    root, mech = doc.Product, n.get_mechanism(doc)
    clock = clock_parameter(root, mech)
    n.near([clock.Value], [0.])
    pars = native_command_parameters(root, mech)
    if any(p.ReadOnly or p.OptionalRelation is not None for p in [clock, *pars]):
        raise PermissionError('A parameter is read-only or already driven. No overwriting formulas.')
    clock_path = root.Parameters.GetNameToUseInRelation(clock)
    text = expressions(clock_path, start, end, meta['unit'], duration, profile)
    clock.RangeMax = seconds(duration)
    n.near([clock.RangeMax], [duration])
    formulas = []
    for i, (param, expr) in enumerate(zip(pars, text, strict=True), 1):
        name = f'MCP_TimeLaw_{i:02d}'
        formula = root.Relations.CreateFormula(name, 'KINTime command law', param, expr)
        if formula.Name != name or param.OptionalRelation.Name != name:
            raise RuntimeError('CATIA did not attach the time formula to its command')
        formulas.append(dict(name=name, expression=str(formula.Value), target=param.Name))
    law = dict(clock=clock_path, duration_s=duration, start=start, end=end, unit=meta['unit'],
               formulas=formulas, profile=profile, native='Mechanism command formulas driven by KINTime')
    verify_law(doc, law)
    return law


def verify_law(doc, law):
    root, m = doc.Product, n.get_mechanism(doc)
    clock = clock_parameter(root, m)
    n.near([clock.RangeMax], [law['duration_s']])
    if root.Parameters.GetNameToUseInRelation(clock) != law['clock']:
        raise RuntimeError('The law clock has changed')
    for p, info in zip(native_command_parameters(root, m), law['formulas'], strict=True):
        relation = p.OptionalRelation
        allowed = {info['expression']}
        # On reload B32 shortens a root-local parameter to its unqualified name.
        prefix = root.PartNumber + '\\'
        if info['expression'].startswith(prefix+'Crank_AB - '):
            allowed.add(info['expression'][len(prefix):])
        if (relation is None or relation.Name != info['name'] or p.Name != info['target']
                or str(relation.Value) not in allowed):
            raise RuntimeError('Changed or missing native motion formula')
    return clock


def create_program(doc, law):
    verify_law(doc, law)
    root = doc.Product
    sequences = root.GetTechnologicalObject('SIMSequences')
    studies = root.GetTechnologicalObject('SIMExperiments')
    if sequences.Count or studies.Count:
        raise PermissionError('An existing SIM program was found. No replacement.')
    sequence = sequences.Add()
    sequence.Name = 'MCP_MotionProgram'
    action = sequence.AddChild(n.get_mechanism(doc))
    action.CycleTime = law['duration_s']
    n.near([action.CycleTime], [law['duration_s']])
    study = studies.Add(sequence)
    study.Name = 'MCP_MotionExperiment'
    program = dict(experiment=study.Name, sequence=sequence.Name, action=action.Name,
                   duration_s=law['duration_s'], native='SIMExperiment / SIMSequence / SimulationPlayer',
                   legacy_edit_simulation=False)
    scenario(doc, program)
    return program


def scenario(doc, program):
    root = doc.Product
    studies = root.GetTechnologicalObject('SIMExperiments')
    if studies.Count != 1 or root.GetTechnologicalObject('SIMSequences').Count != 1:
        raise RuntimeError('Expected a single SIM experiment and sequence')
    experiment = studies.Item(1)
    agent = experiment.GetScenario()
    if experiment.Name != program['experiment'] or agent.Name != program['sequence']:
        raise RuntimeError('Native experiment or scenario mismatch')
    return agent


def player_for(doc, agent, duration, *, replay=False):
    player = doc.GetWorkbench('SimulationWorkbench').SimulationPlayer
    player.LoadAgent(agent)
    # B32 does not implement GetLoadedAgent for a Replay. Verify its clock separately.
    if not replay and player.GetLoadedAgent().Name != agent.Name:
        raise RuntimeError('CATIA did not load the requested simulation')
    n.near([player.GetClockLowerBound(), player.GetClockUpperBound()], [0., duration], 2.e-6)
    return player


def record_pose(doc, m, meta, target, *, with_motion):
    if meta['kind'] == 'adjustable':
        from adjustable import verify_current
        return verify_current(doc, m, meta, target)
    if meta['kind'] == 'linkage':
        result = linkages.verify_current(doc, m, meta, target, check_motion=with_motion)
        return dict(commands=result['commands'], joint_values=result['joint_values_deg'],
                    placements={k: result['placements'][k] for k in meta['links'][1:]},
                    centers_mm=result['centers_mm'], max_closure_error_mm=result['max_closure_error_mm'])
    result = joints.verify_current(doc, m, meta, target[0], check_motion=with_motion)
    joint = float(m.Joints.Item(1).CurrentValue1)
    delta = joint-target[0]
    n.near([math.remainder(delta, 360.) if meta['unit']=='deg' else delta], [0.], 1.e-4)
    return dict(commands=[result['command']], joint_values=[joint],
                placements={meta['moving']: result['placement']}, marker_mm=result.get('marker_mm'),
                max_closure_error_mm=None)


def simulator(doc, sp):
    law = sp['law']
    meta = sp['joint']
    mech = n.get_mechanism(doc)
    clock = verify_law(doc, law)
    agent = scenario(doc, sp['program']) if sp.get('program') else mech
    player = player_for(doc, agent, law['duration_s'])

    def jump(t):
        expected = at_time(law, t)
        # A jump at the initial time after reopen may be a no-op: no GetProductMotion exists yet.
        moved = abs(float(clock.Value)-t) > 1.e-8
        player.PlayJump(float(t))
        n.near([player.AbsoluteClock, clock.Value], [t, t], 1.e-6)
        return dict(time_s=t, **record_pose(doc, mech, meta, expected, with_motion=moved))
    return jump


def sample_times(times, duration, capture=False):
    limit = 61 if capture else 361
    if not 1 <= len(times) <= limit:
        raise ValueError(f'Use 1..{limit} times in seconds')
    return [bounded(t, 0., seconds(duration), 'time_s') for t in times]


def timeline(duration, count):
    if type(count) is not int or not 2 <= count <= 361:
        raise ValueError('Use 2..361 frames')
    duration = seconds(duration)
    return [0., *(duration*i/(count-1) for i in range(1, count-1)), duration]


def play(app, doc, sp, times, *, replay, capture, pace, restore=True):
    ident = 'replay' if replay else 'program'
    if not sp.get(ident):
        raise ValueError('Create a native '+ident+' first')
    details = sp[ident]
    times = sample_times(times, details['duration_s'], capture)
    if pace:
        travel = sum(abs(a-b) for a, b in zip(times, times[1:]))
        if travel > 30.:
            raise ValueError('Limit paced viewing to 30 seconds of travel per call')
    n.same_doc(app, doc)
    meta = sp['joint']
    require_home(doc, meta)
    directory = checked_folder(sp['folder'])/(ident+'_'+uuid.uuid4().hex[:10])
    directory.mkdir(exist_ok=False)
    checked_folder(directory)
    if replay:
        rec = find_replay(doc, details)
        player = player_for(doc, rec, details['duration_s'], replay=True)

        def jump(t):
            player.PlayJump(t)
            n.near([player.AbsoluteClock], [t], 1.e-6)
            return dict(time_s=t, player_clock_s=float(player.AbsoluteClock))
    else:
        jump = simulator(doc, sp)
    viewer = app.ActiveWindow.ActiveViewer
    rows = []
    deadline = time.monotonic()
    try:
        for i, t in enumerate(times):
            if pace and i:
                deadline += abs(t-times[i-1])
                time.sleep(max(0., deadline-time.monotonic()))
            n.same_doc(app, doc)
            row = jump(t)
            viewer.Update()
            if capture:
                row['frame'] = frames.capture(app, doc, viewer, checked_folder(directory), i)
            rows.append(row)
    finally:
        if restore or replay or len(rows) != len(times):
            n.same_doc(app, doc)
            jump(0.)
            viewer.Update()
            require_home(doc, meta)
    path = directory/'playback.json'
    result = dict(mode=ident, native=details['native'], frames=len(rows), start=rows[0], last=rows[-1],
                  restored=restore or replay, report=str(path), solver=not replay, captured=capture)
    if not replay:
        result.update(unit=meta['unit'], max_closure_error_mm=max(
            (x['max_closure_error_mm'] for x in rows if x['max_closure_error_mm'] is not None),
            default=None))
    with path.open('x', encoding='utf8') as dst:
        json.dump(dict(result, samples=rows), dst, ensure_ascii=False, allow_nan=False, indent=2)
    return result


def get_position(rec, channel, index):
    """B32 Replay.GetSamplePosition takes two one-based integers and a BYREF CATSafeArrayVariant."""
    disp = rec._oleobj_
    typ = pc.VT_ARRAY | pc.VT_VARIANT | pc.VT_BYREF
    result = disp.InvokeTypes(disp.GetIDsOfNames('GetSamplePosition'), 0, pc.DISPATCH_METHOD,
                              (pc.VT_VOID, 0), ((pc.VT_I4, 1), (pc.VT_I4, 1), (typ, 3)),
                              channel, index, (0.,)*12)
    return g.check_rigid([float(x) for x in result])


def find_replay(doc, details):
    rec = doc.GetWorkbench('ReplayWorkbench').Replays.GetItem(details['name'])
    if rec.GetNbProductMotion() != len(details['channels']):
        raise RuntimeError('Replay channel count changed')
    for i, key in enumerate(details['channels'], 1):
        if (rec.GetProduct(i).Name != key or rec.GetNbSample(i) != details['samples_per_channel']):
            raise RuntimeError('Replay track or sample count mismatch')
        # Asking B32 for a nonzero sample time can also mark a product modified.
        # Only verify_replay reads sample data, while this lookup remains read-only.
    return rec


def verify_replay(doc, details, rows):
    """GetSamplePosition may set CATIA's dirty flag. Use only in the current owned study."""
    rec = find_replay(doc, details)
    worst = 0.
    for ch, key in enumerate(details['channels'], 1):
        for idx, sample in enumerate(rows, 1):
            n.near([rec.GetSampleTime(ch, idx)], [sample['time_s']], 1.e-6)
            actual = get_position(rec, ch, idx)
            expected = sample['placements'][key]
            n.near(actual, expected, joints.POSE_TOL)
            worst = max(worst, max(abs(x-y) for x, y in zip(actual, expected, strict=True)))
    return dict(positions=len(details['channels'])*len(rows), max_matrix_component_error=worst)


def build_replay(app, doc, sp, items, count):
    if not sp.get('program'):
        raise ValueError('Create a SIM program before recording a Replay')
    if sp.get('replay'):
        raise PermissionError('This study already has a Replay')
    meta, law = sp['joint'], sp['law']
    require_home(doc, meta)
    times = timeline(law['duration_s'], count)
    channels = meta['links'][1:] if 'links' in meta else [meta['moving']]
    # CATIA Replay stores absolute placements for these top-level members (also for tilted homes).
    if any('/' in key for key in channels):
        raise ValueError('The recorder requires top-level moving members')
    jump = simulator(doc, sp)
    rows = []
    try:
        for t in times:
            n.same_doc(app, doc)
            rows.append(jump(t))
    finally:
        n.same_doc(app, doc)
        jump(0.)
        require_home(doc, meta)
    name = 'MCP_Replay_'+uuid.uuid4().hex[:8]
    rec = doc.GetWorkbench('ReplayWorkbench').Replays.Add(name)
    for index, key in enumerate(channels, 1):
        n.same_doc(app, doc)
        ch = rec.AddProductMotion(g.choose(items, key).instance)
        if ch != index:
            raise RuntimeError('Unexpected Replay channel index')
        for row in rows:
            rec.AddSample(ch, row['time_s'], tuple(row['placements'][key]))
    path = checked_folder(sp['folder'])/(name+'.json')
    details = dict(name=name, channels=channels, duration_s=law['duration_s'], samples_per_channel=count,
                   native='ReplayWorkbench.Replays / SimulationPlayer', source='native SIMSequence samples',
                   solver_on_playback=False, report=str(path))
    details.update(verify_replay(doc, details, rows))
    # The Replay collection has no dependable index enumeration on B32. Preserve the
    # actual lookup name on the product so another client can find it after restart.
    root = doc.Product
    label = root.Parameters.CreateString('MCP_ReplayName', name)
    if label.Value != name:
        raise RuntimeError('Replay lookup name was not saved')
    if meta['kind'] == 'adjustable':
        mark = root.Parameters.CreateDimension('MCP_RecordedAB', 'LENGTH', 0.)
        mark.ValuateFromString(number(meta['length_mm'])+'mm')
        details['recorded_AB_mm'] = float(mark.Value)
    with path.open('x', encoding='utf8') as dst:
        json.dump(dict(details, samples=rows), dst, indent=2, ensure_ascii=False, allow_nan=False)
    return details, rows


def describe(doc, mech):
    """Read program metadata only. GetSampleTime/Position can dirty a B32 document."""
    import pywintypes
    root = doc.Product
    def optional(name):
        try:
            return root.Parameters.Item(name).Value
        except pywintypes.com_error:
            return None
    result = dict(commands=[], experiment=None, sequence=None, replay=None)
    if not 1 <= mech.NbCommands <= 6:
        raise ValueError('Use an explicit mechanism with 1..6 commands for timeline inspection')
    clock = clock_parameter(root, mech)
    result.update(time_s=float(clock.Value), upper_bound_s=float(clock.RangeMax))
    for i, p in enumerate(native_command_parameters(root, mech), 1):
        f = p.OptionalRelation
        result['commands'].append(dict(name=mech.Commands.Item(i).Name, target=p.Name,
                                       formula=f.Name if f is not None else None,
                                       expression=str(f.Value)[:1024] if f is not None else None))
    if root.GetTechnologicalObject('Mechanisms').Count == 1:
        experiments = root.GetTechnologicalObject('SIMExperiments')
        if experiments.Count == 1:
            experiment = experiments.Item(1)
            result.update(experiment=experiment.Name, sequence=experiment.GetScenario().Name)
        key = optional('MCP_ReplayName')
        if key:
            rec = doc.GetWorkbench('ReplayWorkbench').Replays.GetItem(key)
            if not 1 <= rec.GetNbProductMotion() <= 64:
                raise ValueError('Unexpected recorded channel count')
            tracks = [dict(name=rec.GetProduct(i).Name, frames=rec.GetNbSample(i))
                      for i in range(1, rec.GetNbProductMotion()+1)]
            result['replay'] = dict(name=key, channels=tracks, recording_is_static=True)
        if mech.Name == 'Kinematics_Adjustable4R':
            ab = optional('Crank_AB')
            recorded = optional('MCP_RecordedAB')
            result.update(crank_AB_mm=ab, recorded_AB_mm=recorded,
                          recording_stale=(abs(ab-recorded)>1.e-6 if ab and recorded else None))
    return result
