# CATIA-Kinematics-MCP 中文安装指南

[English](README.md) · [37 个工具和参数](docs/TOOLS.md) · [多连杆与轨迹](docs/TRAJECTORIES.md) · [实测与故障排查](docs/VALIDATION.md) · [MIT 开源许可证](LICENSE)

使用 Codex 或其他 MCP 客户端驱动 CATIA V5 的原生运动学机构。支持单旋转副、单移动副、平面四连杆、2–6 个旋转副的平面串联机构、装配几何引用和测点轨迹。可导出带原生点、直线、圆弧、整圆或样条的 CATPart。独立运行，无需安装其他 CATIA MCP。

![CATIA 四连杆装配和重开后的轨迹零件](docs/linkage.png)

左图是四连杆，右图是独立的轨迹零件，两图均取自 CATIA 视窗。青色是曲柄上的测点轨迹，橙色是连杆上的偏置点轨迹。主动铰每 3° 取一次样，转一整圈得到 121 个姿态。重开后实测连杆的闭合样条长度为 171.815 mm。

![CATIA 真实截图与挡块间隙](docs/motion.gif)

动画来自两组独立的 CATIA 实测画面。黄色是运动件，红色是挡块，蓝色是固定件。播放速度只用于展示。滑块移动到 49 mm 时剩余间隙 1 mm，50 mm 接触，51 mm 报干涉。

## 0.4.0 的原生运动工作流

![可调曲柄在 CATIA 中的两个求解姿态](docs/native-views.png)

打开保存的 CATProduct，在 **Applications → 重放** 下双击 `MCP_Replay_…`，即可使用 CATIA 自带的重放面板。**序列**和 **Experiments** 节点保存的是可由 CATIA 重新求解的时间程序。轨迹以外部 GSD 零件插入装配，移动文件时请保留配套零件。

可直接给 Codex 发送以下指令。

> 使用 catia_kin_b32 的 kin_create_adjustable_four_bar 创建 6 秒、72 点可调曲柄机构。用 kin_set_crank_length 将 Crank_AB 改为 42 mm，报告同一条曲线的长度变化、实测 AB 和闭合误差。恢复 35 mm，调用 kin_create_replay 录制 121 帧，最后 kin_finish_study，给我装配路径和重放名称。

[运动法则、仿真、重放及改杆长操作指南](docs/NATIVE_MOTION.md)说明已有装配的操作条件和两种轨迹的差异。

## 1. 准备环境

- Windows 64 位，安装 [Python 3.12 64 位](https://www.python.org/downloads/windows/)，包含 pip、venv，建议勾选 Python Launcher。当前锁定了此版本对应的 Windows x64 安装包。
- 实机测试需要自行安装并授权 CATIA V5-6R2022（B32）。当前版本要求程序路径含标准 `B32` 目录，创建运动学研究需要 KIN 和 SPA 授权。已在 B32 SP6 验证。其他版本尚未验证。
- CATIA 应与 Codex 在同一 Windows 用户、桌面会话和权限级别运行。离线测试和工具发现可以在未启动 CATIA 时完成。
- Codex 桌面客户端或其他支持 stdio 的 MCP 客户端。只有命令行验证、临时 CLI 启动器以及 CLI 端到端测试需要 Codex CLI。

## 2. 克隆并注册

在 Windows PowerShell 的可写目录内执行以下命令。请使用简短的本地路径，避免网络盘。

```powershell
git clone https://github.com/cooperyff/CATIA-Kinematics-MCP.git
Set-Location -LiteralPath .\CATIA-Kinematics-MCP
.\setup.cmd --register
```

没有 Git 时，可[直接下载 ZIP](https://github.com/cooperyff/CATIA-Kinematics-MCP/archive/refs/heads/main.zip)。完整解压后，在含有 `setup.cmd` 的文件夹打开 PowerShell，执行 `.\setup.cmd --register`。

安装器创建独立的 `.venv`，从 PyPI 下载并按 SHA-256 校验锁定依赖，运行离线测试，再检查 MCP 的 37 个工具。全部通过后才会把 `catia_kin_b32` 追加到 `%CODEX_HOME%\config.toml`，默认位置为 `%USERPROFILE%\.codex\config.toml`。重复执行不会重复注册。已有同名但配置不同的服务会保持原样并收到提示。

| 其他需求 | 在项目根目录执行 |
|---|---|
| 只安装与测试 | `.\setup.cmd` |
| 已安装，只检查和注册 | `.\setup.cmd --check-only --register` |
| 只显示可复制的 TOML | `.\.venv\Scripts\python.exe .\codex_setup.py --print` |
| 在单独的 Codex CLI 临时加载 | `.\open_codex.cmd` |
| 仅核对永久注册路径，需要 Codex CLI | `.\.venv\Scripts\python.exe .\codex_setup.py --check` |
| 验证已注册服务的实时版本和许可证 | 先打开 CATIA，再执行 `.\.venv\Scripts\python.exe .\tests\codex_live.py --registered` |

其他客户端可用 [stdio 配置示例](examples/stdio.json)，将示例中的安装目录替换为自己的绝对路径。无须修改 PowerShell 执行策略。服务只使用本地标准输入输出。

## 3. 在 Codex 中第一次使用

打开 CATIA 后，新建一个 Codex 会话。如果工具还没出现，重启 Codex 桌面客户端。先发送这条只读指令。

> 通过 catia_kin_b32 调用 kin_capabilities，报告 CATIA 版本、KIN 与 SPA 授权、当前文档和 workspace。不要创建或修改模型。

**生成四连杆的闭合轨迹**

> 用 catia_kin_b32 调用 kin_create_study_example，kind 选 four_bar。把返回的 lease 和 linkage_spec 里的 fixed、joints 传给 kin_create_linkage。用 kin_trace_points 跟踪 markers 里的第二个测点，也就是连杆上的 pub:Tracer，commands 为 [[0],[360]]，max_step 为 3。用同一 lease 和返回的 trace_id 调用 kin_create_trajectory_curve，开启 check_midpoints。报告曲线长度、闭合情况、中点偏差和文件路径，最后调用 kin_finish_study。

**生成双关节串联机构的轨迹**

> 用 catia_kin_b32 建立 serial_2r 算例并用 linkage_spec 建副。调用 kin_drive_linkage，将两个驱动角设为 [14,-8]。用 kin_trace_points 跟踪两个测点，commands 为 [[0,0],[60,30]]，max_step 为 2。导出轨迹 CATPart 并开启 check_midpoints。确认导出后驱动角仍为 [14,-8]，再用 kin_finish_study 复位并保存。

**运行旋转副算例**

> 使用 catia_kin_b32。通过 kin_create_study_example 新建 revolute 算例。按返回的实例路径以 Base 为固定件、Moving 为摆臂，固定轴用 pub:Axis，活动轴用 Datums/FollowAxis，固定面用 Frame/Bearing，活动面用 pub:Datum，测点用 Datums/Tracer。调用 kin_create_revolute_joint 创建机构。调用 kin_motion_clash，针对 Stop 从 0° 扫描到 90°，最大步长 3°，间隙阈值 2 mm，细化到 0.01°。分别报告间隙不足、零间隙与原生干涉的临界区间。完成后调用 kin_finish_study，给我装配、CSV 和 JSON 的路径。

**运行移动副算例**

> 使用 catia_kin_b32 新建 prismatic 算例。轴分别使用 pub:Axis 和 Datums/FollowAxis，面分别使用 origin:XY 和 pub:Datum。调用 kin_create_prismatic_joint，以 Base 为固定件，Moving 为滑块。分别驱动至 49、50、51 mm，每次调用 kin_check_clash 比较滑块与 Stop，间隙阈值 2 mm。报告实测间隙和 DMU 分类，最后用 kin_finish_study 回初始位置、保存并重开检查。

**检查自己的装配**

> 只读检查当前活动 CATProduct，使用 kin_components 列出叶实例的完整路径和保存状态，使用 kin_geometry_catalog 和 kin_resolve_reference 核对发布轴线、基准面与测点。先指出能构成运动副的引用和需要补充的几何，暂不进行复制或建副。

核对后，指定固定件、活动件和挡块，调用 `kin_prepare_assembly` 创建研究副本。按返回的 `source_map` 使用副本实例路径建副。需要根装配发布元素时用 `root_publications` 显式列出。详细参数见[工具说明](docs/TOOLS.md)。

## 4. 使用边界

- 默认先检查或复制到 `workspace/`。单独授权的活动装配工具可直接驱动、插入轨迹、切换可见性或播放本项目的运动程序，操作可能留下未保存标记。它们不会自动保存或关闭原件。每次使用新目录。复制 2–18 个已加载、保存的本地 CATPart，保留初始世界位置，生成单层研究装配。原有装配约束、嵌套层级和机构不会一起移植。零件内部的外部设计链接仍可能存在，建议先使用试验件。
- 每个研究仅含一个机构。平面四连杆为一主三从，平面串联机构的每个旋转副各有一个角度驱动，各铰轴相互平行。多连杆可以在指定姿态用 `kin_check_clash` 检查一对零件。`kin_motion_clash` 的批量干涉扫描仅适用于单旋转副或单移动副研究。
- 轨迹输出依赖 CATIA 对应的几何特征授权。常规轨迹为当前测点快照，修改装配后需重新求解并导出。可调曲柄专用模型的关联样条可由装配根参数 Crank_AB 自动驱动。用 `check_midpoints` 检查相邻命令中点处的偏差，样条精度需结合设计公差判断。
- 普通命令采样以度或毫米表示，时间程序以 KINTime 的秒数驱动。当前未提供原生速度、加速度和角速度曲线，也未支持任意三维闭环、动力学或应力计算。
- 默认以不超过 2° 或 2 mm 的步长离散采样，细小结构需要更小步长。零间隙可对应接触或重叠。DMU 接触有容差，需结合 SPA 距离与设计要求复核。
- 每次只允许一个客户端控制 CATIA。不要在扫描期间切换窗口、编辑副本或让第二个 MCP 操控同一 CATIA。结束前调用 `kin_finish_study` 或旧版的 `kin_finish_demo`。重启服务后上轮令牌失效。
- 工程、截图和运行记录只保留在工作目录。对外分享前请检查是否包含项目名称、本地路径和设计信息。仓库的忽略规则会排除 `workspace/` 和常见 CAD 文件。

## 5. 更新与移除

先结束研究，关闭使用中的 MCP 会话。在没有本地修改的仓库执行 `git pull --ff-only`，然后执行 `.\setup.cmd --register`。若移动安装目录，应在新位置重建虚拟环境。卸载前先核对注册路径，再用 `codex mcp remove catia_kin_b32` 或仅移除对应的 TOML 表。删除项目目录前请单独保存需要的 `workspace` 成果。

本项目由 cooperyff 按 MIT 许可证发布。[参考实现和版权说明](docs/references/README.md)列出了检索来源与接口依据。CATIA 软件、许可证和厂商文档均由用户自行提供。
