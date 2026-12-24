# CATIA-Kinematics-MCP

**[中文安装指南](README.zh-CN.md)** · [Tool reference](docs/TOOLS.md) · [Validation](docs/VALIDATION.md) · [MIT](LICENSE)

A Windows stdio MCP server for native **CATIA V5-6R2022 (B32)** kinematics. Solve planar linkages, track points and export editable GSD curves from Codex or another local MCP client. Single revolute and prismatic studies also support clearance and interference scans.

![CATIA four-bar assembly and reopened trajectory part](docs/linkage.png)

These two CATIA views show a four-bar and its independent trajectory part. Cyan follows a point on the crank. Orange follows an offset point on the coupler through 121 poses. The closed coupler spline measured 171.815 mm after reopen. See [trajectory inputs and limits](docs/TRAJECTORIES.md).

![Real CATIA viewer frames of the revolute and prismatic fixtures with measured clearance](docs/motion.gif)

The preview pairs recorded CATIA frames from two independent studies. Numbers are measured gaps to the red obstacle. Playback timing is illustrative. In the slider test, 49 mm travel leaves 1 mm clearance, 50 mm gives contact, and 51 mm produces a DMU clash.

## Native timed motion in 0.4.0

Create a time law on the mechanism's commands, build a SIM sequence and experiment, run it with CATIA's player, and record top-level tracks into a native Replay. Double-click the Replay under **Applications → Replays** in the saved assembly. The [motion guide](docs/NATIVE_MOTION.md) explains solver playback, trajectory insertion, opt-in active operations and scope.

![Two solved positions of the adjustable crank-rocker in CATIA](docs/native-views.png)

**Try the adjustable assembly**

> Use catia_kin_b32 to create an adjustable four-bar at 6 seconds and 72 points. Set Crank_AB to 42 mm with kin_set_crank_length. Check the native curve and measured pin spacing, restore 35 mm and record a 121-frame Replay. Finish the study. Give me the CATProduct and recorded name.

## Requirements

- Windows x64 and [CPython 3.12 x64](https://www.python.org/downloads/windows/) with pip and venv. A short, writable local folder is recommended. Git is optional when using the ZIP.
- For live operations, run CATIA V5 B32 from its standard `B32` installation tree in the same Windows desktop session and at the same privilege level as the client. The study tools check KIN and SPA authorization. CATIA and licenses are supplied by the user.
- A local stdio MCP client. Codex CLI is optional for configuration verification and the temporary CLI launcher. Setup and tool discovery also run without CATIA open.

## Install on Windows

In PowerShell, clone the repository and run the installer. Alternatively [download main as ZIP](https://github.com/cooperyff/CATIA-Kinematics-MCP/archive/refs/heads/main.zip), extract it, open PowerShell in the folder containing `setup.cmd` and run the last command.

```powershell
git clone https://github.com/cooperyff/CATIA-Kinematics-MCP.git
Set-Location -LiteralPath .\CATIA-Kinematics-MCP
.\setup.cmd --register
```

Setup creates a local `.venv`, installs 29 hash-locked wheels from PyPI, checks dependencies, runs offline tests and confirms all 37 MCP tools over stdio. `--register` then appends `[mcp_servers.catia_kin_b32]` to the user's Codex configuration. Repeating registration with identical settings is safe. An existing different entry stops registration. Setup does not launch CATIA or change PowerShell execution policies.

**For installation without registration**, run `.\setup.cmd`. To preview the exact TOML settings, run `.\.venv\Scripts\python.exe .\codex_setup.py --print`. The temporary CLI launcher is `.\open_codex.cmd`.

**For other MCP clients**, use the checkout's absolute `.venv\Scripts\python.exe` for the command, the checkout root for `cwd` and `["-E", "-s", "-B", "-X", "utf8", "-u", "<absolute path to src/server.py>"]` for arguments. A [JSON example](examples/stdio.json) is included. The server runs locally, with no listening socket or API key.

## First run

1. Open CATIA B32. Start a **new Codex session**. Restart the desktop app if it still displays the old tool list.
2. Ask the client to call `kin_capabilities` on `catia_kin_b32`. Check the returned release, product authorizations and workspace. Only one CATIA automation client should operate the session at a time.
3. Try a generated fixture before selecting any production geometry.

**Trace a four-bar linkage**

> Use catia_kin_b32. Call kin_create_study_example with kind four_bar. Pass the lease and both fields from linkage_spec to kin_create_linkage. For kin_trace_points pass the second marker only, commands [[0],[360]] and max_step 3. Pass the returned trace_id and lease to kin_create_trajectory_curve with check_midpoints true. Report the coupler path length, midpoint gap and output paths. Finish with kin_finish_study.

The [trajectory guide](docs/TRAJECTORIES.md) includes joint order, vector inputs, coordinate conventions and independent verification. GSD geometry requires the corresponding CATIA feature authorizations. The exported CATPart contains named point features and editable native geometry. Re-run a general trace after changing the assembly. The special adjustable crank example has a linked curve.

**Inspect a slider**

> Use catia_kin_b32. Call kin_create_study_example with kind prismatic. Use the returned Base and Moving instance paths as fixed and moving. Call kin_create_prismatic_joint with fixed_axis pub:Axis, moving_axis Datums/FollowAxis, fixed_plane origin:XY, moving_plane pub:Datum and marker Datums/Tracer. Drive to 49, 50 and 51 mm, calling kin_check_clash between Moving and Stop at each position with clearance_mm 2. Report the SPA gap and native DMU class separately. Finish this study with kin_finish_study and give me the saved assembly path.

For existing assemblies, inspect the exact active document with `kin_components` and `kin_geometry_catalog`. Select the required parts explicitly using `kin_prepare_assembly`. Use its **copy paths** to create and drive the joint. See [the workflow, selectors and limits](docs/TOOLS.md).

## Scope and safety

- The server attaches to a running B32 session. It creates its own studies in `workspace/`. Inspection and the copy workflow leave inputs alone. The four explicit active tools can change the in-memory product with prior consent. They never save or close it. Selected saved local CATParts are copied using `Documents.NewFrom`. A copy may still contain external design links. Start with disposable test parts.
- One mechanism per new study with 2–18 explicitly selected leaf components. Choose a single revolute or prismatic joint, an open planar chain of 2–6 driven revolute joints, or a planar four-bar with one input. Selected instances retain their initial world transforms in a flat study. Source constraints, assembly hierarchy and mechanisms are omitted. The legacy cylinder fixture supports rotation plus translation.
- Point trajectories use absolute driver commands. Timed motion uses a separate KINTime program. No native speed or acceleration output is claimed. Use `kin_check_clash` at individual linkage poses. `kin_motion_clash` supports single-joint studies.
- A scan restores the previous drive value. Finishing a study restores the original position, saves and reopens the study to verify it, then closes the study. A lease belongs to one server process. Do not edit a controlled study or switch CATIA windows mid-run.
- Discrete sample checks can miss collisions between poses. A zero SPA gap can indicate touching or overlapping. Native DMU contact has a tolerance band. Inspect both readings. This tool does not establish continuous clearance or perform force or stress analysis.

## Verification and maintenance

```powershell
.\setup.cmd --check-only
.\.venv\Scripts\python.exe .\codex_setup.py --check
.\.venv\Scripts\python.exe .\tests\codex_live.py --registered
```

The last two commands require Codex CLI. The last one also needs CATIA running. For a complete test that creates independent fixtures, see [validation and troubleshooting](docs/VALIDATION.md).

To update, close active studies, run `git pull --ff-only` in an unmodified checkout, then rerun `.\setup.cmd --register`. If you move the checkout, recreate its virtual environment in the new folder. To unregister this server after checking the configured path, run `codex mcp remove catia_kin_b32`, or remove only its table from the user configuration. Keep any needed results in `workspace/` before removing a checkout.

## License and credits

[MIT](LICENSE) © 2026 cooperyff. [Reference implementations, pinned revisions and notices](docs/references/README.md). This independent project does not require CAD-Agent-Hub or another CATIA MCP. CATIA is a trademark of Dassault Systèmes. This project is not affiliated with or endorsed by Dassault Systèmes.
