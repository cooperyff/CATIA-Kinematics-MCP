"""Isolated, local-only, standard input/output MCP server for CATIA B32."""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import gc
import threading
from typing import Annotated, Any, Literal

import pythoncom
import win32api
import win32event
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field

from study import StudySession
import active_motion
import adjustable

VERSION = '0.4.0'
app = MCPServer(
    'catia-kinematics-b32', version=VERSION, log_level='WARNING',
    instructions=(
        'Native CATIA V5 B32 kinematics. Attach only. Start with kin_capabilities. '
        'Existing CATProducts are read-only by default. Never drive an existing assembly without '
        'explicit permission and the exact active product, mechanism and current command values. '
        'For selected saved parts use kin_prepare_assembly. It copies them into a new flat study. '
        'Use kin_components and kin_geometry_catalog to select references. Choose one revolute or '
        'prismatic joint, a driven planar serial R chain or a planar 4R loop. Use kin_trace_points '
        'then kin_create_trajectory_curve or kin_insert_trajectory. kin_motion_clash is single-joint only. '
        'Record command traces before assigning a KINTime law. For timed studies create a motion law, '
        'simulation and optionally native Replay. Finish with kin_finish_study. '
        'Legacy demos use kin_finish_demo. '
        'Never run other CATIA clients or tools against the same session while a study is active. Angles in degrees, lengths mm. '
        'Samples are discrete kinematics; no dynamics or proof of continuous clearance.'
    ),
)
READ = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)
ACTIVE = ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=False)
Doc = Annotated[str, Field(min_length=12,max_length=255)]
Consent = Annotated[bool, Field(strict=True)]
Lease = Annotated[str, Field(pattern='^[0-9a-f]{32}$')]
Index = Annotated[int, Field(ge=1,le=10000,strict=True)]
Angle = Annotated[float, Field(ge=-90.,le=90.,allow_inf_nan=False,strict=True)]
Stroke = Annotated[float, Field(ge=0.,le=12.,allow_inf_nan=False,strict=True)]
AngleSet = Annotated[list[Angle], Field(min_length=2,max_length=91)]
Length = Annotated[float, Field(ge=80.,le=180.,allow_inf_nan=False,strict=True)]

gate = threading.Lock()
executor = ThreadPoolExecutor(max_workers=1,thread_name_prefix='KIN-STA',
                              initializer=lambda: pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED))
session = StudySession()


def run_on_sta(action,args):
    token = win32event.CreateMutex(None,False,r'Local\Codex_Catia_Kinematics_B32_01')
    locked = False
    try:
        locked = win32event.WaitForSingleObject(token,0) in (win32event.WAIT_OBJECT_0,win32event.WAIT_ABANDONED)
        if not locked:
            return False,'Another kinematics client is busy'
        return True,action(*args)
    except Exception as e:
        # Return text only. Never marshal exceptions retaining COM proxies to another thread.
        return False,f'{type(e).__name__}: {e}'
    finally:
        if locked:
            win32event.ReleaseMutex(token)
        win32api.CloseHandle(token)
        pythoncom.PumpWaitingMessages()


async def invoke(action,*args):
    if not gate.acquire(False):
        raise ToolError('Busy. Wait for the current CATIA call.')
    try:
        future = executor.submit(run_on_sta,action,args)
    except Exception:
        gate.release()
        raise
    future.add_done_callback(lambda f: gate.release())
    ok,data = await asyncio.shield(asyncio.wrap_future(future))
    if not ok:
        raise ToolError(data)
    return data


@app.tool(annotations=READ)
async def kin_capabilities() -> dict[str, Any]:
    """Read exact B32 version and live KIN, SPA, ASD and DMN product authorizations; no startup."""
    return await invoke(session.capabilities)


@app.tool(annotations=READ)
async def kin_list_mechanisms(document: Doc) -> dict[str, Any]:
    """List up to 64 mechanisms of the active assembly by its exact name including .CATProduct."""
    return await invoke(session.listing,document)


@app.tool(annotations=READ)
async def kin_inspect(document: Doc, index: Index=1, include_motion: bool=False) -> dict[str, Any]:
    """Read members, joint types, commands, values, NbDof (1-based index). include_motion also
    reads KINTime, law expressions, the single SIM experiment and saved MCP Replay name/channels."""
    return await invoke(session.inspect,document,index,include_motion)


@app.tool(annotations=READ)
async def kin_read_pose(document: Doc, member: Index, index: Index=1) -> dict[str, Any]:
    """Read a 1-based member's absolute placement and, if solved, its motion. No update or solve."""
    return await invoke(session.pose,document,index,member)


@app.tool(annotations=WRITE)
async def kin_create_demo(kind: Literal['hinge','cylinder']='hinge', lever_mm: Length=100.) -> dict[str, Any]:
    """Create, save and reopen a fresh measured joint in workspace. Keep its lease for other tools.
    lever_mm is the hinge axis-to-tip distance. For a cylinder leave lever_mm at default."""
    return await invoke(session.create,kind,lever_mm)


@app.tool(annotations=WRITE)
async def kin_drive(lease: Lease, angle_deg: Angle, stroke_mm: Stroke=0.) -> dict[str, Any]:
    """Drive the owned demo, leave at the requested pose, verify via CATIA SPA and two matrices.
    stroke_mm is only for cylinder rigs. Never use this to drive existing user documents."""
    return await invoke(session.drive,lease,angle_deg,stroke_mm)


@app.tool(annotations=WRITE)
async def kin_sweep(lease: Lease, angles_deg: AngleSet, stroke_mm: Stroke=0., capture: bool=False) -> dict[str, Any]:
    """Solve 2-91 angles, write CSV and JSON, and restore the pre-sweep position.
    Optional capture saves real CATIA viewer PNGs at fixed zoom for at most 46 frames."""
    return await invoke(session.sweep,lease,angles_deg,stroke_mm,capture)


@app.tool(annotations=WRITE)
async def kin_restore(lease: Lease) -> dict[str, Any]:
    """Restore a study to its initial command or a demo to zero, with native readback."""
    return await invoke(session.restore,lease)


@app.tool(annotations=WRITE)
async def kin_finish_demo(lease: Lease) -> dict[str, Any]:
    """Return this session's test product to zero, save it, reopen and verify, close and release it."""
    return await invoke(session.finish,lease)


Component = Annotated[str, Field(min_length=1,max_length=512)]
Quantity = Annotated[float, Field(ge=-100000.,le=100000.,allow_inf_nan=False,strict=True)]
Threshold = Annotated[float, Field(ge=0.,le=10000.,allow_inf_nan=False,strict=True)]
Positive = Annotated[float, Field(gt=0.,le=100000.,allow_inf_nan=False,strict=True)]
Page = Annotated[int, Field(ge=0,le=18003,strict=True)]
Limit = Annotated[int, Field(ge=1,le=200,strict=True)]
Paths = Annotated[list[Component], Field(min_length=2,max_length=18)]
RootPubs = Annotated[list[Component], Field(max_length=64)]
Targets = Annotated[list[Component], Field(min_length=1,max_length=17)]
Commands = Annotated[list[Quantity], Field(min_length=2,max_length=361)]
MotionVector = Annotated[list[Quantity], Field(min_length=1,max_length=6)]
Trajectory = Annotated[list[MotionVector], Field(min_length=2,max_length=361)]
TraceID = Annotated[str, Field(pattern='^[0-9a-f]{12}$')]
TraceStep = Annotated[float, Field(gt=0.,le=30.,allow_inf_nan=False,strict=True)]
Duration = Annotated[float, Field(ge=.01,le=3600.,allow_inf_nan=False,strict=True)]
TimeSec = Annotated[float, Field(ge=0.,le=3600.,allow_inf_nan=False,strict=True)]
Times = Annotated[list[TimeSec], Field(min_length=1,max_length=361)]
FrameCount = Annotated[int, Field(ge=2,le=361,strict=True)]


class RevoluteLink(BaseModel):
    model_config = ConfigDict(extra='forbid',strict=True)
    kind: Literal['revolute']
    first: Component
    second: Component
    first_axis: Component
    second_axis: Component
    first_plane: Component
    second_plane: Component
    driven: bool


class TraceMarker(BaseModel):
    model_config = ConfigDict(extra='forbid',strict=True)
    component: Component
    element: Component


LinkList = Annotated[list[RevoluteLink], Field(min_length=2,max_length=6)]
Markers = Annotated[list[TraceMarker], Field(min_length=1,max_length=8)]


@app.tool(annotations=READ)
async def kin_components(document: Doc, offset: Page=0, limit: Limit=80) -> dict[str,Any]:
    """List loaded CATPart occurrences in the active CATProduct and their path and world pose.
    Use exact instance paths, including subassembly prefixes. Does not enter design mode."""
    return await invoke(session.components,document,offset,limit)


@app.tool(annotations=READ)
async def kin_geometry_catalog(document: Doc, component: Component, offset: Page=0,
                               limit: Limit=50) -> dict[str,Any]:
    """List origin planes, part and root assembly publications and named wireframe of an instance."""
    return await invoke(session.geometry,document,component,offset,limit)


@app.tool(annotations=READ)
async def kin_resolve_reference(document: Doc, component: Component, element: Component) -> dict[str,Any]:
    """Resolve an element to its native root reference, local and world geometry. Examples:
    pub:Axis, root_pub:HousingAxis, origin:XY, Datums/FollowAxis. Prefer an exact catalog entry."""
    return await invoke(session.reference,document,component,element)


@app.tool(annotations=WRITE)
async def kin_prepare_assembly(document: Doc, components: Paths,
                               root_publications: RootPubs|None=None) -> dict[str,Any]:
    """Copy 2-18 saved local part occurrences from the specified active assembly into an isolated
    flat study, preserving their measured world poses. Return the lease and source-to-copy map.
    To remap selected top-level publications, pass root_publications=["root_pub:HousingAxis", ...].
    Source constraints and mechanisms are omitted. Use only on specifically requested components."""
    return await invoke(session.prepare,document,components,root_publications)


@app.tool(annotations=WRITE)
async def kin_create_study_example(kind: Literal['revolute','prismatic','four_bar','serial_2r']) -> dict[str,Any]:
    """Create a new unjointed study with named datums. For four_bar or serial_2r pass the returned
    linkage_spec to kin_create_linkage. Otherwise create the requested single joint. Keep the lease."""
    return await invoke(session.example,kind)


@app.tool(annotations=ACTIVE)
async def kin_drive_existing(document: Doc, mechanism: Component, expected: MotionVector,
                             target: MotionVector, confirm_active: Consent, index: Index=1,
                             restore: bool=True) -> dict[str,Any]:
    """Only with explicit user consent for this already-open assembly: directly solve its existing
    unconstrained commands. First kin_inspect for the exact mechanism and current vector (deg/mm).
    Restores by default. May dirty the assembly even after returning. Never saves or closes it."""
    return await invoke(active_motion.drive,session,document,index,mechanism,expected,target,
                        confirm_active,restore)


@app.tool(annotations=WRITE)
async def kin_create_adjustable_four_bar(duration_s: Duration=6., path_points: Annotated[int,
        Field(ge=24,le=120,multiple_of=4,strict=True)]=72) -> dict[str,Any]:
    """Create an adjustable crank-rocker with 4 R joints and one telescopic P joint, SIM program
    and linked GSD trajectory. Edit root Crank_AB (32..44 mm), then Update. BC=105, CD=80, AD=120.
    Uses the same native feature under a parameter edit. Initial AB=35. Keep lease and trace_id."""
    return await invoke(adjustable.create,session,duration_s,path_points)


@app.tool(annotations=WRITE)
async def kin_set_crank_length(lease: Lease, length_mm: Annotated[float,
        Field(ge=32.,le=44.,strict=True,allow_inf_nan=False)], detailed: bool=True) -> dict[str,Any]:
    """Change only Crank_AB in the owned adjustable product. Check the same native spline after
    Product.Update, then solve and measure the real linkage via SPA. Detailed checks include all
    path points and independent half-steps. Save verified length. Change length before recording."""
    return await invoke(adjustable.set_length,session,lease,length_mm,detailed)


@app.tool(annotations=ACTIVE)
async def kin_trace_existing(document: Doc, mechanism: Component, expected: MotionVector, commands: Trajectory,
                             markers: Markers, confirm_active: Consent, index: Index=1, max_step: TraceStep=2.,
                             insert: bool=False) -> dict[str,Any]:
    """Explicitly authorized existing active assembly only. Solve direct commands, measure top-level
    CATPart points via SPA, restore all poses, build a GSD spline in workspace. Use 3+ distinct samples.
    insert=True requires user authorization to add a component. May dirty the product. No auto-save."""
    return await invoke(active_motion.trace,session,document,index,mechanism,expected,commands,
                        [m.model_dump() for m in markers],max_step,confirm_active,insert)


@app.tool(annotations=ACTIVE)
async def kin_existing_trajectory_visibility(document: Doc, instance: Component, visible: bool,
                                             confirm_active: Consent) -> dict[str,Any]:
    """With explicit user consent, show/hide an exact MCP trajectory occurrence in the active assembly.
    Use kin_components for its full instance name. Leaves the document open and never auto-saves."""
    return await invoke(active_motion.visibility,session,document,instance,visible,confirm_active)


@app.tool(annotations=ACTIVE)
async def kin_play_existing(document: Doc, mechanism: Component, expected: MotionVector,
                            kind: Literal['simulation','replay'], name: Component, times_s: Times,
                            confirm_active: Consent, index: Index=1, pace: bool=False) -> dict[str,Any]:
    """With explicit user consent, play a saved MCP SIM experiment or native Replay on the active
    reopened CATProduct at KINTime=0. Use the recorded name. Pace up to 30 s. Return to zero.
    Can dirty the document. Never saves it. Only simulation reports live command values."""
    return await invoke(active_motion.play,session,document,index,mechanism,expected,kind,name,
                        times_s,pace,confirm_active)


@app.tool(annotations=WRITE)
async def kin_create_revolute_joint(lease: Lease,fixed: Component,moving: Component,
        fixed_axis: Component,moving_axis: Component,fixed_plane: Component,moving_plane: Component,
        marker: Component|None=None) -> dict[str,Any]:
    """Create a native 1R mechanism and angular drive in a prepared study. Select distinct study
    instances and two coaxial lines with normal planes. Optional marker is a moving point selector."""
    return await invoke(session.add_joint,lease,'revolute',dict(fixed=fixed,moving=moving,
                        fixed_axis=fixed_axis,moving_axis=moving_axis,fixed_plane=fixed_plane,
                        moving_plane=moving_plane,marker=marker))


@app.tool(annotations=WRITE)
async def kin_create_prismatic_joint(lease: Lease,fixed: Component,moving: Component,
        fixed_axis: Component,moving_axis: Component,fixed_plane: Component,moving_plane: Component,
        marker: Component|None=None) -> dict[str,Any]:
    """Create a native 1T linear slide and length command. Each datum plane must contain its guide,
    and the two guides must be collinear. Supports separate names for each part and an SPA marker."""
    return await invoke(session.add_joint,lease,'prismatic',dict(fixed=fixed,moving=moving,
                        fixed_axis=fixed_axis,moving_axis=moving_axis,fixed_plane=fixed_plane,
                        moving_plane=moving_plane,marker=marker))


@app.tool(annotations=WRITE)
async def kin_create_linkage(lease: Lease, fixed: Component, joints: LinkList) -> dict[str,Any]:
    """Create a planar native linkage on a fresh study. Each hinge needs two coaxial lines and normal
    planes. Serial: 2..6 driven hinges from fixed outward. 4R: frame-crank, crank-coupler,
    coupler-rocker, frame-rocker. Drive only the first. All axes parallel. Use study copy paths."""
    return await invoke(session.add_linkage,lease,dict(fixed=fixed,joints=[j.model_dump() for j in joints]))


@app.tool(annotations=WRITE)
async def kin_drive_linkage(lease: Lease, values: MotionVector) -> dict[str,Any]:
    """Set absolute command angles in driven hinge order. E.g. [30] for a four-bar, [30,15] for 2R.
    Read native angles, hinge centers, placements and closure errors. Leave the verified pose active."""
    return await invoke(session.drive_linkage,lease,values)


@app.tool(annotations=WRITE)
async def kin_trace_points(lease: Lease, markers: Markers, commands: Trajectory,
                           max_step: TraceStep=2.) -> dict[str,Any]:
    """Trace 1..8 moving points through native command vectors, e.g. [[0],[90]] or [[0,0],[60,30]].
    Use study paths and point selectors. max_step in deg or mm. Measure in context, verify, restore.
    Save XYZ CSV/JSON. At most 361 poses and 1444 point readings. Command samples have no time base."""
    return await invoke(session.trace,lease,[m.model_dump() for m in markers],commands,max_step)


@app.tool(annotations=WRITE)
async def kin_create_trajectory_curve(lease: Lease, trace_id: TraceID,
                                      mode: Literal['auto','spline']='auto',
                                      check_midpoints: bool=False) -> dict[str,Any]:
    """Export one trace from this study as a new, independent CATPart. Auto uses an exact single
    joint line or arc/circle and an interpolating GSD spline for linkages. Use >=3 distinct samples
    for nonlinear curves. Split reversals first. check_midpoints solves extra half-steps to measure
    between-sample deviations. Verify on the reopened part, then close it. No continuous guarantee."""
    return await invoke(session.curve,lease,trace_id,mode,check_midpoints)


@app.tool(annotations=WRITE)
async def kin_insert_trajectory(lease: Lease, trace_id: TraceID, visible: bool=True) -> dict[str,Any]:
    """At home, attach this study's verified GSD CATPart to the current CATProduct. Auto-builds
    the part if needed. Keep the external component with the assembly. Repeated calls set visibility."""
    return await invoke(session.insert_curve,lease,trace_id,visible)


@app.tool(annotations=WRITE)
async def kin_trajectory_visibility(lease: Lease, trace_id: TraceID, visible: bool) -> dict[str,Any]:
    """Show/hide the inserted trajectory occurrence and read back its CATIA show state."""
    return await invoke(session.set_visibility,lease,trace_id,visible)


@app.tool(annotations=WRITE)
async def kin_create_motion_law(lease: Lease, end: MotionVector, duration_s: Duration,
                                profile: Literal['linear','smoothstep']='linear') -> dict[str,Any]:
    """At home, create native KINTime formulas on this study's actual angle or length commands.
    Target vector in deg or mm. Do any manual tracing first. No overwriting an existing law."""
    return await invoke(session.motion_law,lease,end,duration_s,profile)


@app.tool(annotations=WRITE)
async def kin_create_simulation(lease: Lease) -> dict[str,Any]:
    """Save a SIMSequence and SIMExperiment for the law-driven mechanism. This uses native
    CATIA SimulationWorkbench, distinct from a legacy Edit Simulation recording."""
    return await invoke(session.simulation,lease)


@app.tool(annotations=WRITE)
async def kin_run_simulation(lease: Lease, times_s: Times, capture: bool=False,
                             pace: bool=False, restore: bool=True) -> dict[str,Any]:
    """Start at home. Jump the native simulation to specified times, verify actual solved geometry,
    return JSON and optional CATIA viewer PNGs (up to 61). pace requests wall-clock delays (max
    30 s). restore=False leaves last pose active. Use kin_restore before another playback."""
    return await invoke(session.playback,lease,times_s,False,capture,pace,restore)


@app.tool(annotations=WRITE)
async def kin_create_replay(lease: Lease, samples: FrameCount=61) -> dict[str,Any]:
    """Record 2..361 solved frames from the native SIM program into the product's ReplayWorkbench.
    Verify every time and matrix. The recording is fixed to the geometry used at record time."""
    return await invoke(session.replay,lease,samples)


@app.tool(annotations=WRITE)
async def kin_play_replay(lease: Lease, times_s: Times, capture: bool=False, pace: bool=False) -> dict[str,Any]:
    """Display native recorded poses in CATIA via SimulationPlayer, return to start. No solver
    measurements from Replay. Use kin_run_simulation for physical positions or joint values."""
    return await invoke(session.playback,lease,times_s,True,capture,pace,True)


@app.tool(annotations=WRITE)
async def kin_drive_joint(lease: Lease,value: Quantity) -> dict[str,Any]:
    """Drive the study's native command to value (revolute degrees or prismatic mm).
    Verify the command, pose, fixed members and optional in-context marker. Leaves this pose active."""
    return await invoke(session.solve,lease,value)


@app.tool(annotations=WRITE)
async def kin_check_clash(lease: Lease,first: Component,second: Component,
                          clearance_mm: Threshold=0.) -> dict[str,Any]:
    """Check two explicit instances at the current pose using temporary DMU Clashes and independent
    SPA body distances. Removes the temporary analysis. Works on owned studies and legacy demos."""
    return await invoke(session.static,lease,first,second,clearance_mm)


@app.tool(annotations=WRITE)
async def kin_motion_clash(lease: Lease,values: Commands,against: Targets|None=None,
                           clearance_mm: Threshold=0.,max_step: Positive|None=None,
                           refine_to: Positive|None=None,capture: bool=False) -> dict[str,Any]:
    """Solve a discrete motion path (deg or mm) and run native DMU + SPA at each pose, then restore.
    against defaults to all other study members. max_step defaults to 2 degrees or 2 mm. refine_to
    bisects observed gap and DMU clash transitions. CSV/JSON and optional PNGs stay in workspace.
    No continuous collision guarantee. At most 361 main samples, or 61 with capture."""
    return await invoke(session.scan,lease,values,against,clearance_mm,max_step,refine_to,capture)


@app.tool(annotations=WRITE)
async def kin_finish_study(lease: Lease) -> dict[str,Any]:
    """Return a new study to its home pose, save, reopen and verify its copied parts and references,
    then close only that study and restore the previous window."""
    return await invoke(session.end,lease)


def release_proxies():
    # Disconnecting never discards an open user's modifications or saves a document implicitly.
    session.previous = session.doc = session.app = None
    gc.collect()
    pythoncom.CoUninitialize()


if __name__ == '__main__':
    try:
        app.run(transport='stdio')
    finally:
        executor.submit(release_proxies).result()
        executor.shutdown(wait=True)
