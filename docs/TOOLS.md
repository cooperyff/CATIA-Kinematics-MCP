# MCP tool reference · 运动学接口

[Home](../README.md) · [中文安装](../README.zh-CN.md) · [Live example](../tests/study_live.py) · [Server schemas](../src/server.py)

All server requests go through one STA worker. A separate MCP has its own queue. Keep CATIA available to this client throughout a study.

## Inspection · 只读检查

| Tool | Arguments | Result |
|---|---|---|
| `kin_capabilities` | none | Running B32 version, authorization, active document, working directory and limits |
| `kin_components` | `document, offset=0, limit=80` | Loaded leaf paths, absolute placements and unresolved instances |
| `kin_geometry_catalog` | `document, component, offset=0, limit=50` | Standalone named wireframe, part and root publications, origin planes |
| `kin_resolve_reference` | `document, component, element` | Native reference, local and world coordinates, axis or normal |
| `kin_list_mechanisms` | `document` | Mechanism count and up to 64 names |
| `kin_inspect` | `document, index=1, include_motion=false` | Fixed part, members, native joint and command types, degrees of freedom and command values |
| `kin_read_pose` | `document, member, index=1` | Member placement and available motion matrix, without solving |

Use the exact active `document` name including `.CATProduct`. Mechanism and member numbers are 1-based. Use `next_offset` for the next page. An instance path can be `Module.1/Link.2`. A part number alone cannot identify a repeated occurrence.

## Study and motion · 新建研究与运动

| Tool | Arguments | Result |
|---|---|---|
| `kin_prepare_assembly` | `document, components, root_publications=null` | Flatten 2–18 explicitly selected saved local CATPart occurrences into a study. Returns instance map and lease |
| `kin_create_study_example` | `kind` | New `revolute`, `prismatic`, `four_bar` or `serial_2r` fixture. The two linkages return `linkage_spec` and `markers` |
| `kin_create_revolute_joint` | joint inputs below | One native `CATKinRevoluteJoint` driven by `CATKinAngleCmd` |
| `kin_create_prismatic_joint` | joint inputs below | One native `CATKinPrismaticJoint` driven by `CATKinLengthCmd` |
| `kin_drive_joint` | `lease, value` | Solve an absolute command in degrees or mm and verify placements and optional marker |
| `kin_create_linkage` | `lease, fixed, joints` | Native planar chain of 2–6 revolute joints or a four-bar loop |
| `kin_drive_linkage` | `lease, values` | Solve a vector of angles and verify joint readbacks, hinge closure, branch and part placements |
| `kin_trace_points` | `lease, markers, commands, max_step=2` | Solve one or more drives and measure moving points. Keep the trace ID for export |
| `kin_create_trajectory_curve` | `lease, trace_id, mode="auto", check_midpoints=false` | Create an independent GSD CATPart, verify and reopen it. Optional extra poses check midpoint gaps |
| `kin_check_clash` | `lease, first, second, clearance_mm=0` | Temporary native DMU pair check and in-context SPA solid distance |
| `kin_motion_clash` | `lease, values, against=null, clearance_mm=0, max_step=null, refine_to=null, capture=false` | Scan a path and restore the pre-scan command, reporting CSV, JSON and optional PNG locations |
| `kin_restore` | `lease` | Return to the initial study command or legacy demo zero |
| `kin_finish_study` | `lease` | Restore home, save, reopen and verify references, then close only the generated study |

See [linkage inputs and trajectory output](TRAJECTORIES.md) for marker selection, command vectors and closure checks. `kin_check_clash` works at individual linkage poses. `kin_motion_clash` scans single-joint studies only.

### Reference selection

- `pub:Axis` means a publication in the selected part. `root_pub:HousingAxis` means a top-level assembly publication pointing to the chosen leaf. Include these root selectors explicitly in `root_publications` when copying. Up to 64 such publications can be remapped.
- `origin:XY`, `origin:YZ` and `origin:ZX` resolve the installed CATIA language's plane labels. Use full geometrical set paths such as `Datums/FollowAxis`. A short name is allowed only when unique.
- Use standalone lines, planes and an optional point. The two joint axes must be collinear. For rotation the axis must be perpendicular to the corresponding plane. For translation the line must lie in its plane. Initial datum planes must be parallel. Arbitrary faces, edges and sketch sub-elements are outside this interface.

中文提示：先通过实例路径核对装配中的零件，再用几何集路径或发布元素选轴、面和测点。建副前必须已对齐。复制后使用 `source_map` 中的 `copy`，不要继续传入原装配的实例名。

### Example request sequence

Create a fixture with `kin_create_study_example` and `{"kind":"revolute"}`. For your own active assembly, instead use `kin_prepare_assembly` with the exact paths supplied by inspection. The following names are illustrative.

```json
{
  "document": "Bench.CATProduct",
  "components": ["Module.1/Mount.1", "Module.1/Link.1", "Block.1"],
  "root_publications": ["root_pub:HousingAxis", "root_pub:WingPoint"]
}
```

Joint inputs for `kin_create_revolute_joint` in the generated fixture follow. Replace bracketed placeholders with returned strings. A lease is a per-process handle, valid only until finish or disconnect. In the prismatic example use `kin_create_prismatic_joint` and change `fixed_plane` to `origin:XY`.

```json
{
  "lease": "<lease>",
  "fixed": "<Base instance path>",
  "moving": "<Moving instance path>",
  "fixed_axis": "pub:Axis",
  "moving_axis": "Datums/FollowAxis",
  "fixed_plane": "Frame/Bearing",
  "moving_plane": "pub:Datum",
  "marker": "Datums/Tracer"
}
```

Request `kin_motion_clash` for the revolute example. End the study with `kin_finish_study` even if an intermediate operation fails, after confirming the owned study is still active.

```json
{
  "lease": "<lease>",
  "values": [0, 90],
  "against": ["<Stop instance path>"],
  "clearance_mm": 2,
  "max_step": 3,
  "refine_to": 0.01,
  "capture": true
}
```

### Scan limits and interpretation

- `values` contains absolute commands, including direction changes. Adjacent duplicates are rejected. Allowed command magnitudes are up to 360° or 100,000 mm, subject to the actual mechanism. `measured_delta` is a principal angle for rotation and can wrap at 180°.
- `against` defaults to all other study members including the fixed part. Omit `clearance_mm` for a contact and clash check. A positive value also checks the clearance target. An omitted `max_step` means 2° or 2 mm. Set it based on obstacle sizes and distances to the pivot.
- Up to 361 main samples or 61 captured poses. The main sample count multiplied by comparisons must not exceed 1,250. Each selected pair is limited to 256 body combinations. Keep the viewer restored and at least 440 pixels in each direction for captures. Check framing on long-travel custom assemblies.
- `refine_to` bisects observed clearance, zero-gap and DMU-clash changes. The extra sample budget is `min(144, floor(512 / comparisons))`. Check `resolved` and `all_thresholds_refined`. At most 24 brackets are returned inline. The complete record is in `scan.json`. Identical endpoint classifications do not certify the interval.
- `scan.csv` contains rows for main sample pairs. `scan.json` includes extra probes, native conflict classes, reported DMU values, SPA separations, driver and marker results, and the restored command. `clear`, `clearance`, `contact`, `clash` and `unresolved` are distinct states. SPA gap at or below 10⁻⁶ mm without a native clash or contact is unresolved. Negative DMU values are approximate. Check warnings if contact or clash is reported at a positive SPA separation.

中文提示：扫描完成后恢复到扫描前的驱动值，结束研究才回到初始位置。二分只处理已观察到的状态变化。间隙不足、零间隙和原生干涉分别统计，不能用零间隙推算穿透深度。

## Native timed studies · 原生运动与装配

See the [motion guide](NATIVE_MOTION.md). Run manual scans and traces before assigning a time law. In the adjustable model the law and path are created together.

| Tool | Arguments | Result |
|---|---|---|
| `kin_insert_trajectory` | `lease, trace_id, visible=true` | Add an owned trace to its current product at home. Builds it if needed |
| `kin_trajectory_visibility` | `lease, trace_id, visible` | Set and read back occurrence visibility |
| `kin_create_motion_law` | `lease, end, duration_s, profile="linear"` | KINTime-driven linear or smoothstep formulas on all commands |
| `kin_create_simulation` | `lease` | Create SIMSequence and SIMExperiment, linked to the real mechanism |
| `kin_run_simulation` | `lease, times_s, capture=false, pace=false, restore=true` | Jump to specified seconds and verify solved command and member geometry |
| `kin_create_replay` | `lease, samples=61` | Record 2–361 time samples per moving member, verify all matrix entries |
| `kin_play_replay` | `lease, times_s, capture=false, pace=false` | Show stored frames and return to the start |
| `kin_create_adjustable_four_bar` | `duration_s=6, path_points=72` | New editable R-P-R-R-R, linked trajectory and time program. Use 24–120 points in multiples of 4 |
| `kin_set_crank_length` | `lease, length_mm, detailed=true` | Set 32–44 mm, check linked curve and solved pin spacing, save. Call before recording |
| `kin_drive_existing` | `document, mechanism, expected, target, confirm_active, index=1, restore=true` | Directly drive an existing mechanism without a law |
| `kin_trace_existing` | `document, mechanism, expected, commands, markers, confirm_active, index=1, max_step=2, insert=false` | Measure a selected existing mechanism, restore it, build and optionally attach a GSD spline |
| `kin_existing_trajectory_visibility` | `document, instance, visible, confirm_active` | Show or hide a top-level MCP trajectory |
| `kin_play_existing` | `document, mechanism, expected, kind, name, times_s, confirm_active, index=1, pace=false` | Use `simulation` or `replay` with a saved MCP program or recording, then return to zero |

`kin_inspect(document, index=1, include_motion=true)` reports the clock, command formulas, single SIM experiment and stored Replay name/channels. The four active operations require specific user consent. They can dirty the product. They do not save or close it.

## Legacy demos · 保留算例

| Tool | Arguments | Result |
|---|---|---|
| `kin_create_demo` | `kind="hinge", lever_mm=100` | Creates a hinge with lever length 80–180 mm or a `cylinder` fixture |
| `kin_drive` | `lease, angle_deg, stroke_mm=0` | Hinge or cylinder angle ±90°, cylinder stroke 0–12 mm |
| `kin_sweep` | `lease, angles_deg, stroke_mm=0, capture=false` | 2–91 poses or at most 46 frames, then restore prior command |
| `kin_finish_demo` | `lease` | Restore zero, save, reopen, verify and close the demo |

Use `kin_restore`, `kin_check_clash` and the inspection tools with the legacy demos as needed. A demo lease cannot drive a general study.
