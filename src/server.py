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

VERSION = '0.3.0'
app = MCPServer(
    'catia-kinematics-b32', version=VERSION, log_level='WARNING',
    instructions=(
        'Native CATIA V5 B32 kinematics. Attach only. Start with kin_capabilities. '
        'Existing CATProducts are read-only and must already be active by explicit document name. '
        'For selected saved parts use kin_prepare_assembly. It copies them into a new flat study. '
        'Use kin_components and kin_geometry_catalog to select references. Choose one revolute or '
        'prismatic joint, a driven planar serial R chain or a planar 4R loop. Use kin_trace_points '
        'then kin_create_trajectory_curve to export native paths. kin_motion_clash is single-joint only. '
        'Finish with kin_finish_study. '
        'Legacy demos use kin_finish_demo. Only drive server-owned studies and demos. '
        'Never run other CATIA clients or tools against the same session while a study is active. Angles in degrees, lengths mm. '
        'Samples are discrete kinematics; no dynamics or proof of continuous clearance.'
    ),
)
READ = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)
Doc = Annotated[str, Field(min_length=12,max_length=255)]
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
async def kin_inspect(document: Doc, index: Index=1) -> dict[str, Any]:
    """Read members, fixed component, joint types, commands, values and native NbDof (1-based index)."""
    return await invoke(session.inspect,document,index)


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
