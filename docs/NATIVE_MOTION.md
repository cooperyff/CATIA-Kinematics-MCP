# CATIA B32 原生运动、重放与可调曲柄

[安装指南](../README.zh-CN.md) · [工具与参数](TOOLS.md) · [验证结果](VALIDATION.md) · [接口依据](references/README.md)

## 先看保存下来的装配

打开研究目录的 `Study_….CATProduct`。装配引用同目录或 `trace_…` 子目录中的 CATPart。不要只复制一个 CATProduct。需要转移时可用 CATIA 的保存管理，转移后核对链接，尤其是原件和副本同时存在时。

| 在本机 B32 中找到的位置 | 内容 | 能回答的问题 |
|---|---|---|
| Applications → 机械装置 | 机构、运动副和驱动命令 | 哪些零件通过什么副相连 |
| 根装配的公式编辑器 `f(x)` | `MCP_TimeLaw_01` 等实际命令公式及 `KINTime` | 在指定秒数应该转多少度或移动多少毫米 |
| Applications → 序列 → `MCP_MotionProgram` | 机构作为一个原生 SIM 动作 | 时间轴驱动哪个机构 |
| Applications → Experiments → `MCP_MotionExperiment` | 绑定上述序列的 SIM 实验 | 重开后能否按法则重新求解 |
| Applications → 重放 → `MCP_Replay_…` | 每个运动构件各一条带时间的位姿记录 | 当时录到的画面是什么 |
| 根装配下的 `Trajectory_…` 零件 | 装配坐标系中的可编辑 GSD 曲线 | 跟踪点走过哪条路径 |

**只想看它动**，双击重放树下的 `MCP_Replay_…`，在 CATIA 重放面板点击向右的播放键。工作台、语言及树显示选项可能影响标签。播放速度受查看器设置影响。工具的时间以秒表达，不能用屏幕播放耗时推断物理速度。

**想检查改尺寸后的结果**，使用实时仿真。原生 Replay 是固定记录，改尺寸后要重新录制。`kin_inspect` 的 `include_motion=true` 可列出时间、命令公式、实验和本项目保存的录像名。可调算例同时报告录制时及当前杆长。MCP 会阻止用不匹配的旧记录代表新尺寸。CATIA 界面的旧录像仍然存在。

![同一可调曲柄在 0 秒和 1.5 秒的 CATIA 视窗](native-views.png)

## 用 Codex 创建与播放

### 创建带轨迹的普通四连杆

> 通过 catia_kin_b32 创建 four_bar 研究。用返回的 linkage_spec 建立机构。用 kin_trace_points 跟踪第二个测点 pub:Tracer，命令 [[0],[360]]，最大步长 3°。用 kin_create_trajectory_curve 开启 check_midpoints，再用 kin_insert_trajectory 将返回的曲线插入当前研究装配。隐藏、显示各一次并检查状态。创建从初始位置到 [360]、6 秒、linear 的原生运动法则，创建仿真，在 0、1.5、3、4.5、6 秒读取角度和闭合误差。用 kin_create_replay 录 121 帧，再用 kin_play_replay 播放。最后 kin_finish_study，报告重开的通道、矩阵数量和路径。

先完成手动试驱动和轨迹采样，再调用 `kin_restore` 回到初始位。分配运动法则以后由 KINTime 控制，不再直接覆写机构命令。省略独立导出步骤时，`kin_insert_trajectory` 会自动为当前 trace_id 生成曲线。重复插入同一 ID 仅调整可见性。对应的曲线零件是测量快照，改机构后要重新采样。

`kin_run_simulation` 和 `kin_play_replay` 允许给出 1–361 个时间，开启 `capture` 时最多 61 个时间。`pace=true` 按时差尝试等待，单次总行程限 30 秒，计算与截屏耗时可能超过目标。需要停在某时刻时对实时仿真使用 `restore=false`，完成后调用 `kin_restore`。重放始终回到开头。若临时切到其他窗口，先恢复原研究窗口再继续。

### 在重开后的装配中播放

> 我授权对当前打开的测试装配进行一次实时仿真并回到零时刻，不保存文件。先用 kin_capabilities 核对活动文档，调用 kin_inspect 并设置 include_motion=true。使用返回的 document、mechanism.name、values、motion.experiment 调用 kin_play_existing，kind 为 simulation，expected 使用刚读取的 values，confirm_active=true。从 0 到 6 秒每 0.05 秒播放，pace=true。报告中间角度和复位状态。

上面示例对应 6 秒程序，其他程序以 `upper_bound_s` 为准。看记录时把 `kind` 改成 `replay`，名称来自 `motion.replay.name`。客户端或服务器重启后无需旧研究令牌。活动文档播放限一个机构、时间零位，以及本项目创建的可识别程序。输入中的 `expected` 是命令向量，装配移动后应重新检查。

### 可改杆长的专用模型

> 创建 kin_create_adjustable_four_bar，duration_s=6，path_points=72。把 Crank_AB 从 35 改到 42 mm，调用 kin_set_crank_length 开启详细校验。分别报告更改前后的曲线长度、实际铰点距离、曲柄与连杆铰点的间隙、中间点的偏差。恢复 35 mm 以后再录制 Replay 并完成研究。

1. 这个装配有四个旋转副和一个移动副。套筒与滑块改变有效铰距 AB。固定铰距 AD 为 120 mm，BC 为 105 mm，CD 为 80 mm。输入 AB 范围是 32–44 mm。额外移动副只负责调长，转动时保持指定行程。测试件用于运动学验证，不能直接当加工图。
2. 在研究结束后重开装配，激活根产品，通过 `f(x)` 查找用户长度参数 `Crank_AB`。在这里改值并更新根产品。避免编辑 `LinkInput`、`MCP_RecordedAB` 或各采样点公式。默认跟踪点在从 B 指向 C 的连杆中点左侧 4 mm，高度 19 mm。
3. 装配根参数关联滑块行程和轨迹零件的 `LinkInput`。每个采样点由四个原生公式求两圆交点的指定分支及跟踪点坐标。闭合样条仍引用原来的点，更新无需运行 Python 重新建曲线。详细检查先在 `Product.Update` 后测量同一个特征，然后用独立的 CATIA 运动学求解与 SPA 比较两侧铰点、实测标记及曲线。
4. B32 在时间仍为 0 秒时可能暂留上次构件姿态。推进原生时间轴后几何才会跟随新命令。`kin_play_existing` 在可调算例开始实时求解时会先推进 1% 行程再回零，`synchronized_home` 表示这次同步是否移动了构件。曲线在此之前就已随根装配更新。
5. 在参与编辑的受控研究里，先定长度再录制。录制后需另建研究才能用 `kin_set_crank_length` 保存其他长度。外部编辑不会修改旧录像。可在新参数下直接运行实时仿真。常规装配没有这套专用闭环几何公式。

## 直接操作已有装配

操作前需明确授权目标及是否允许插入组件。`confirm_active=true` 是防误用开关，调用者仍需取得用户实际授权。保留原文件时优先操作独立副本。活动装配工具不调用原件的保存或关闭，但求解、重放和显隐都可能留下未保存标记。

- `kin_drive_existing` 接受原生角度和长度命令，允许 1–6 个驱动，按 `kin_inspect` 的顺序传值。默认恢复命令并逐构件比较位姿。`restore=false` 会停在指定位置。已带公式的命令拒绝覆盖。即使原生求解返回成功，也需检查是否满足机构设计目标。
- `kin_trace_existing` 对无运动法则的顶层 CATPart 测点求解并复位。支持同单位的角度向量或单个长度驱动，至少三个不同点。取样可能因重复点或尖锐折返被拒绝。`insert=true` 会在活动装配中增加一个指向工作目录的外链曲线零件。请明确保存意图，再由操作者自行保存。
- `kin_existing_trajectory_visibility` 仅作用于明确指定的本工具命名格式的顶层曲线实例。其他组件不会被批量切换。
- 原装配的生产数据、材料、动力学、载荷及应力均不在上述验收范围内。对任意已有机构只能验证命令、固定件及位姿，不能由此保证任意拓扑闭合。

## Implementation notes

CATIA owns the mechanism, commands, KINTime, SIMSequence, SIMExperiment and Replay data. `SimulationPlayer.LoadAgent(experiment.GetScenario())` followed by `PlayJump` drives a timed solve. The server verifies the actual clock, commands, joint readings and member transforms. This implementation does not claim to create the separate legacy **Edit Simulation** recording or a DMU associative Trace object. The editable graphic is a GSD feature.

A Replay contains native channel samples from that simulation. Playback changes the displayed positions while the underlying solved product can stay at home. Measure the live simulation for engineering checks. On B32, reading stored sample values can mark a document dirty. Full matrix verification runs inside server-owned studies. The read-only inspection path reads names and counts. Bounds, results and reproducible commands are in [validation](VALIDATION.md).
