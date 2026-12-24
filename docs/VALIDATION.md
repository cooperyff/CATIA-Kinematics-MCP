# Validation and troubleshooting

[Home](../README.md) · [中文说明](../README.zh-CN.md) · [Reference implementations](references/README.md)

## Tested configuration

The 0.2.1 deployment was exercised on 64-bit Windows, CPython 3.12.10, pywin32 312, Python MCP SDK 2.3.0, CATIA V5-6R2022 B32 SP6 and a Codex CLI app-server. The machine reported KIN, SPA, ASD and DMN authorizations. Other releases, license combinations, installations with a renamed B32 folder and headless services have not been validated.

- 33 offline tests cover math, input limits, restoration, frame conversion, temporary TOML profiles, registration conflicts and idempotence. Standard discovery checks the exact set of 20 tools.
- The general integration test checks both studies, their saved assemblies, position restoration and 32 rejection cases. The legacy test checks both demonstration mechanisms and 14 rejection cases.
- The registered Codex test builds two independent input fixtures with a nested assembly, differently named local datums, a non-axis-aligned assembly transform and top-level publications. Geometry inspection, copying, joints, driving, clash scanning and finish use actual MCP calls. Source file digests and instance poses are checked after each test.
- The README animation uses viewer captures from the same B32 fixtures recorded for 0.2.0. The table below uses the 0.2.1 deployment's sampled scans. Measurements can change with geometry, tessellation and analysis settings.

| Study | Main poses | Refinement probes | First zero gap | First DMU clash |
|---|---:|---:|---:|---:|
| Lever against stop | 31 | 48 | 31.0605–31.0664° | 31.3535–31.3594° |
| Slider against stop | 56 | 42 | 49.9922–50.0000 mm | 50.3984–50.4063 mm |

For the lever, the analytical first touch solves `43 cos θ − 52 sin θ = 10`, giving about 31.06544°. For the slider, the obstacle starts at 62 mm and the leading edge starts at 12 mm. Their separation reaches zero at 50 mm. A desired 2 mm allowance limits this example to about 48 mm of travel. The difference between zero separation and DMU's first clash classification is not a general engineering tolerance.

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
.\.venv\Scripts\python.exe -B .\tests\codex_live.py --registered --studies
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
