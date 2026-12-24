# Validation and troubleshooting

[Home](../README.md) · [中文说明](../README.zh-CN.md) · [Reference implementations](references/README.md)

## Tested configuration

The 0.4.0 deployment was exercised on 64-bit Windows, CPython 3.12.10, pywin32 312, Python MCP SDK 2.3.0, CATIA V5-6R2022 B32 SP6 and a Codex CLI app-server. The machine reported KIN, SPA, ASD and DMN authorizations. Other releases, license combinations, installations with a renamed B32 folder and headless services have not been validated.

- 67 offline tests cover math, input limits, restoration, topology, interpolation, closure, trace ownership, frame conversion, temporary TOML profiles, registration conflicts and idempotence. Standard discovery checks the exact set of 37 tools.
- The general integration test checks both studies, their saved assemblies, position restoration and 32 rejection cases. The legacy test checks both demonstration mechanisms and 14 rejection cases.
- The registered Codex test builds two independent input fixtures with a nested assembly, differently named local datums, a non-axis-aligned assembly transform and top-level publications. Geometry inspection, copying, joints, driving, clash scanning and finish use actual MCP calls. Source file digests and instance poses are checked after each test.
- The README animation uses viewer captures from the same B32 fixtures recorded for 0.2.0. The table below uses the 0.2.1 deployment's sampled scans. Measurements can change with geometry, tessellation and analysis settings.

| Study | Main poses | Refinement probes | First zero gap | First DMU clash |
|---|---:|---:|---:|---:|
| Lever against stop | 31 | 48 | 31.0605–31.0664° | 31.3535–31.3594° |
| Slider against stop | 56 | 42 | 49.9922–50.0000 mm | 50.3984–50.4063 mm |

For the lever, the analytical first touch solves `43 cos θ − 52 sin θ = 10`, giving about 31.06544°. For the slider, the obstacle starts at 62 mm and the leading edge starts at 12 mm. Their separation reaches zero at 50 mm. A desired 2 mm allowance limits this example to about 48 mm of travel. The difference between zero separation and DMU's first clash classification is not a general engineering tolerance.

## Native trajectories on B32 SP6

An ephemeral Codex thread used the registered server to create and drive independent mechanisms. The trajectory test also verified 33 rejections. The lengths below were read back by SPA from reopened parts. For two-marker paths the reported length belongs to the second marker on the coupler.

| Native mechanism | Drive range | Poses | Additional midpoint poses | Geometry | Length (mm) |
|---|---|---:|---:|---|---:|
| Revolute, radius 85 mm | 0 to 90° | 31 | 30 | Arc | 133.517688 |
| Prismatic | 0 to 100 mm | 51 | 50 | Line | 100.000000 |
| Closed 4R, one drive | 0 to 360° | 121 | 120 | Closed spline | 171.815002 |
| Serial 2R, two drives | [0,0] to [60,30]° | 31 | 30 | Open spline | 102.151248 |

- The 4R test uses the positive intersection of circles centered at B and D to independently predict C and the coupler marker. Serial tests use accumulated link angles. All principal traces restore their pre-existing nonzero commands before the study is returned to its home state.
- A separate −270° major arc measured 400.553063 mm. A full circle measured 534.070751 mm. Full-turn exports retain one seam point.
- On the serial 2R example, increasing the maximum step from 2° to 30° reduced the number of input poses from 31 to 3. The largest measured midpoint gap increased from a reported 0 to 0.617089 mm. SPA zeros are tolerance-dependent. The check is discrete.
- A separate test copied saved, tilted input fixtures in reverse component order. A closed four-bar and 2R, 3R, 4R, 5R and 6R serial chains were built using copy paths and named part publications. All six outputs reopened. Measured points agreed with independent coordinate calculations within 0.00001 mm. Source file digests, occurrence poses and the active source window were checked.

## Native time, recording and editable path on B32 SP6

The registered Codex client ran `tests/native_live.py` through `tests/codex_live.py`. It created new fixtures and used the actual MCP tools to drive, measure, insert trajectories, save time laws, run the player, record, reopen and verify. The test harness also used native Automation to open and close disposable products, and to simulate a user changing one product parameter outside the server.

- 1R and 1T each stored 17 positions, a driven 2R stored 34. The four-bar recorded 3 × 121 matrices and the adjustable mechanism recorded 4 × 121. All timestamps and all 12 components of every recorded position were checked after a reopen. The largest observed matrix component difference was zero.
- In each 6-second four-bar example, all nine designated Replay viewer PNGs matched the nine corresponding solved frames byte for byte on the test machine. The comparison is limited to the captured times and the current viewer configuration. Other graphics drivers can produce small rendering differences.
- A separately reopened 4R was driven directly without a lease. All three moving components changed at 37 degrees and returned to their original poses. An existing-mechanism trace used 73 samples. Insertion, visibility, the saved component link and the unchanged on-disk digest during the active calls were checked.
- The 72-point linked four-bar used 288 part formulas. Each 35 and 42 mm detailed check measured 145 poses including midpoints and the final seam. The largest observed SPA hinge separation in these checks was below 0.0000014 mm. Independent trigonometric marker calculations agreed to within 0.000001 mm. These numerical observations are not a physical tolerance statement.
- After reopen, editing Crank_AB and updating the product changed the same spline from 171.815103 mm at 35 mm to 206.634524 mm at 42 mm and back. No solve was used to generate the changed curve. Old recording playback was refused while its AB no longer matched. Simulating with the new length and replaying at the restored length passed.

## Reproduce

Run commands one at a time from the checkout root in PowerShell.

```powershell
.\setup.cmd --check-only
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -B .\tests\live_mcp.py
```

The next commands require a running licensed CATIA session. The first only reads capabilities through the registered service. The rest generate test files under `workspace/` and temporarily switch the active window. Use a quiet session, finish any other studies first and avoid simultaneous automation. The app-server smoke test uses a temporary thread. `--registered` explicitly chooses the saved Codex profile with no server override.

```powershell
.\.venv\Scripts\python.exe -B .\tests\codex_live.py --registered
.\.venv\Scripts\python.exe -B .\tests\codex_live.py --registered --native-dmu --capture
.\.venv\Scripts\python.exe -B .\tests\codex_live.py --registered --studies
.\.venv\Scripts\python.exe -B .\tests\codex_live.py --registered --trajectories
.\.venv\Scripts\python.exe -B .\tests\codex_live.py --registered --linkage-copies
.\.venv\Scripts\python.exe -B .\tests\study_live.py --live
.\.venv\Scripts\python.exe -B .\tests\live_mcp.py --live
```

Add `--frames` to `study_live.py --live` for actual CATIA screenshots. Add `--pwsh` to either stdio live test to use the optional PowerShell 7 wrapper. Test outputs can include local paths or active document names. Review before sharing. Generated files remain untracked.

## Air-gapped installation

From a connected Windows x64 machine with CPython 3.12, download the approved wheels to a separate folder.

```powershell
py -3.12 -m pip download --require-hashes --only-binary=:all: -r requirements-win-py312.lock -d C:\Temp\kin-wheels
```

Copy that folder and the checkout to the target computer. Run `.\setup.cmd --wheelhouse C:\Temp\kin-wheels --register`, substituting the actual folder. The user still supplies a licensed CATIA installation and a compatible client.

## Troubleshooting · 常见问题

| Symptom | Action |
|---|---|
| Python or wheel mismatch | Use 64-bit CPython 3.12. The locked wheel set targets Windows x64. Use `py -0p` to check interpreter locations. Do not bypass package hash checks. |
| MCP configured but missing | Restart Codex and open a new session. Run `codex mcp get catia_kin_b32`. Check the active `CODEX_HOME`. Existing conversation tool lists can be cached. |
| Different server with the same name | Registration refuses to overwrite. Inspect the old entry first. Use `codex_setup.py --print` to configure a different name manually if necessary. |
| COM unavailable | Start B32 under the same desktop user and permission level. Ensure the installation path contains `B32` and the license authorizations are available. |
| Missing or ambiguous reference | Load the CATPart in design mode and use the exact leaf instance path, publication name or full geometrical set path. Save chosen inputs yourself before requesting a copy. |
| Interrupted study | Return to the owned assembly window and clear selections. Finish through the same server session if available. A restarted server cannot take over a lost lease. Inspect any open generated fixture manually. |
| Path or image errors | Choose a short, writable, local path outside synchronized or redirected folders. Restore the CATIA window before capturing. |

**中文排查**　先运行 `.\setup.cmd --check-only` 区分安装与联机问题。工具发现通过后再打开 B32，执行 `tests\codex_live.py --registered`。出现配置重名时先核对旧入口，不要覆盖。遇到无效引用，请检查装配中零件是否完整加载、已保存、轴线共线、基准面方向正确。
