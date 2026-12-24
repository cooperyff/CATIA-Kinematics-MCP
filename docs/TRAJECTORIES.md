# Native linkages and point trajectories · 多连杆与测点轨迹

[中文使用示例](../README.zh-CN.md) · [All tools](TOOLS.md) · [Live tests](VALIDATION.md) · [Sources](references/README.md)

## 快速使用

1. 打开 CATIA B32，执行 `kin_capabilities` 核对 KIN 和 SPA 授权。原生曲线使用 HybridShapeFactory，需具备对应的几何特征权限。
2. 用 `kin_create_study_example` 创建 `four_bar` 或 `serial_2r`。建立机构时把返回的 `lease`、`linkage_spec.fixed`、`linkage_spec.joints` 分别传给 `kin_create_linkage` 的同名参数。自有装配先用 `kin_prepare_assembly` 创建研究副本，按 `source_map` 使用副本实例名。
3. 用 `kin_drive_linkage` 试驱动。四连杆用 `[30]` 表示主动铰转到 30°，双关节串联用 `[30,15]` 表示两个驱动分别转到 30° 和 15°。都是 CATIA 驱动命令的绝对值。原有单运动副继续使用 `kin_drive_joint`。
4. 用 `kin_trace_points` 测轨迹。四连杆算例里 `markers` 依次是曲柄、连杆、摇杆上的测点。跟踪连杆时取第二个，仍需用数组包起来。摇杆的往返运动适合分段导出。一个驱动也要写成二维数组，例如 `[[0],[360]]`。
5. 用 `kin_create_trajectory_curve` 导出相同研究中刚记录的 `trace_id`。建议勾选 `check_midpoints`，比较实际中点到曲线的最短距离。命令跨度越大，越需要细分。原始输入点位于 `Samples`，独立复核点位于 `MidpointChecks`。这两个几何集默认隐藏，可在 CATIA 树中显示。
6. `kin_finish_study` 会复位、保存、重开验证、关闭本次研究。结束前完成曲线导出。结束后原令牌失效，CSV、JSON、CATPart 和 CATProduct 仍保留在本地。一般采样曲线在修改机构后需要重新取样。参见[保存在装配中的时间程序和可调曲柄](NATIVE_MOTION.md)。

## Joint topology

Create one mechanism per owned study. The `fixed` argument names the grounded study instance. Each entry of `joints` has exactly the fields in this example. Use two coaxial lines and two datum planes normal to them at each hinge. Each line and plane must belong to the corresponding member. All hinge axes across a mechanism must be parallel.

```json
{
  "kind": "revolute",
  "first": "<frame copy instance>",
  "second": "<crank copy instance>",
  "first_axis": "pub:AxisA",
  "second_axis": "pub:AxisA",
  "first_plane": "pub:SeatA",
  "second_plane": "pub:SeatA",
  "driven": true
}
```

| Form | Ordered connections | Commands |
|---|---|---|
| Serial 2R to 6R | Ground → arm 1, arm 1 → arm 2, continue outward | Every hinge is driven. Pass one absolute angle per connection in list order |
| Closed planar 4R | Frame → crank at A, crank → coupler at B, coupler → rocker at C, frame → rocker at D | Only A is driven. B, C and D have `driven=false` |

The four-bar example uses AD = 120, AB = 35, BC = 105 and DC = 80 mm. The coupler point lies 4 mm to the left of directed BC at its midpoint, at assembly height 19 mm. Its path is different from that of the hinge itself. A full turn is feasible on this fixture. Verify feasibility and use short ranges on other mechanisms.

`kin_drive_linkage` reads the native command vector, `CurrentValue1` of each hinge, occurrence placements and `GetProductMotion` results. The solver verifies both halves of each hinge in the study frame, including a closure residual limit of 0.0002 mm. The signed triangle BDC guards the initial assembly branch in observed four-bar poses. Hinge centers in the response are axis intersections with a common plane through the assembly origin normal to the first hinge. They are distinct from the full 3D marker coordinates.

## Measurement and export

Example payload for `kin_trace_points` on a two-drive chain. Substitute the actual lease and copied instance path.

```json
{
  "lease": "<lease>",
  "markers": [{"component":"<second link path>", "element":"pub:Tracer"}],
  "commands": [[0,0],[60,30]],
  "max_step": 2
}
```

- Select 1–8 distinct named points on moving study members. For the generated single-joint examples use `Datums/Tracer` on Moving. The measurement is taken with SPA in the assembly frame and compared against the solved occurrence transform. World XYZ and lengths are in mm.
- Supply 2–361 command vectors. Use degrees for revolute commands (±360°) and mm for the single slide (±100,000 mm). The interpolator preserves every waypoint, moving all drives together. The maximum increment on each drive is `max_step`, default 2, allowed range (0, 30]. A path is limited to 361 poses and 1,444 point readings.
- CSV contains command values and point coordinates. JSON additionally records placements, measured points and residuals. `polygonal_length_mm` is a sum of chords. For native curve length use the reopened part's `length_mm`. The pre-trace position is restored after sampling.
- Only a current lease and matching server-issued trace ID are accepted. The server checks the trace file digest and never accepts an arbitrary path. A new part is generated on each successful export.

```json
{
  "lease": "<lease>",
  "trace_id": "<12 lowercase hex digits>",
  "mode": "auto",
  "check_midpoints": true
}
```

| Input | Default output |
|---|---|
| Single prismatic | Line through the first and last samples |
| Single revolute | Trimmed circle through three points or whole circle for one full turn |
| Linkage | Interpolating GSD spline for each marker |

`mode="spline"` requests a spline explicitly. Nonlinear paths need three or more distinct measured points. Closed paths use a single seam point. Split reversals, near-stationary paths, repeated points or sharp turns into separate intervals. A line references its endpoints and a circle references three points. A spline references its ordered interpolation points. All reference samples remain editable in the independent output part.

The exporter checks update state, feature counts, endpoint or closure conditions, analytic lengths where applicable, and distances from samples before and after reopening. `max_error_mm` covers input sample positions only. With `check_midpoints=true`, CATIA solves an extra pose halfway between each adjacent command pair. These independent points never control the curve. `max_midpoint_gap_mm` gives their maximum measured minimum distance to the native geometry. `midpoint_report` contains one row per interval. A zero SPA reading is subject to CATIA tolerance. No finite sample set certifies a continuous bound or a time history.

## Limitations

- An independent GSD curve is a snapshot of solved positions. It has no live DMU trace link to the mechanism.
- Generic construction covers the listed topologies. The dedicated adjustable crank includes a prismatic joint. Arbitrary mixed chains, spatial construction, inverse kinematics and mechanism inference remain outside scope. See [active assembly operations](NATIVE_MOTION.md) for opt-in direct drive.
- For linkage interference, use `kin_check_clash` at selected poses. An isolated result cannot exclude interference between poses. Collision detection does not constrain the solver.
- Command spacing supplies no elapsed time. The installed B32 public Automation interfaces reviewed here did not provide a verified DMU point velocity, acceleration or angular velocity series. No numerical derivative or simulated physical clock is substituted.
- On a failed geometry operation, inspect any open generated part. The code avoids discarding an unsaved document. A successful export reactivates the owned assembly and leaves the original input documents untouched.
