# Reference implementations

The following MIT-licensed projects document CATIA joint geometry, assembly reference paths, command types and the line/line/plane/plane argument order. Both inspected snapshots have identical Git blobs for the kinematics tools, assembly tools and kinematics tests. Their notices are retained here. No third-party MCP server is installed by the bootstrap.

- [daiemon12/catia-v5-mcp-server](https://github.com/daiemon12/catia-v5-mcp-server/tree/8d35361d71c4edd3b89cce183d66735d33921de5) · [MIT notice](daiemon12-MIT.txt)
- [iFouder/catia-v5-mcp-plus](https://github.com/iFouder/catia-v5-mcp-plus/tree/a5f5480d5cc115bd4067009aaeb1201224eb417a) · [MIT notice](iFouder-MIT.txt)
- [Pinned revisions and blob IDs](sources.json)

The B32 implementation also uses the locally installed CATIA V5 Automation help for Mechanism / Mechanisms, Product / Publications, SPAWorkbench / Measurable, Clash / Clashes / Conflict and Viewer. Dassault Systèmes software, licenses, help files and sample files are not bundled. The parts used by the examples are generated from geometry in this project.

## Trajectory research, 2026-12-24

Public GitHub repository, tree and code searches included CATIA MCP, DMU Kinematics, CATKinRevoluteJoint, PutCommandValues, GetProductMotion, velocity, acceleration and Chinese equivalents. The query `catia mcp in:name,description,topics is:public` returned 42 repositories at review time. These search results can change and omit unindexed code. No reviewed MCP supplied a verified B32 implementation covering these trajectory and rate requests.

| Inspected source | Relevance |
|---|---|
| [CAD-Agent-Hub · CATIA](https://github.com/Cai-aa/CAD-Agent-Hub/tree/d0916db46db2dd59d61d4ebfdaf1354f1d7bc8f0/MCP/CATIA) | Separate modelling MCP. No new runtime dependency |
| [PyCATIA mechanism wrapper](https://github.com/evereux/pycatia/blob/779ecc2ecfc4d1a0f4f5bffe8d40341715073e74/pycatia/kinematics_interfaces/mechanism.py) | Cross-check of the public Automation method surface |
| [Mriris · kinematics example](https://github.com/Mriris/catia-v5-aircraft-automation/blob/aad4d2ded361e37e9ad44c727b9345fccdc4f192/scripts/03_kinematics_sim.vbs) | Driving an existing mechanism with multiple command values |
| [KxHartl · mechanism repair](https://github.com/KxHartl/roms-table-robot/blob/f2c1547f6da127ca133e67605bc26abd655e877d/src/02_vb/src/Catia/MechanismRepair.vb) | Assembly publication references and joint creation |
| [Kryova · DMU command guide](https://github.com/Achraf-bhl/Kryova-backend/blob/45751bacb8c994bfa6e9915f09ced67a8c969310/app/catia_kb/commands/dmu.py) | Describes interactive commands including Speed and Acceleration. This alone provides no callable Automation contract |

The implementation uses Dassault Systèmes' installed B32 `V5Automation.chm`, including the mechanism creation and solve samples, `KinTypeLib`, SPA in-context point measurement, `HybridShapeFactory`, `HybridShapeCircle`, `HybridShapeSpline` and `VisPropertySet`. The mechanism is solved with `PutCommandValues`. Native joint readings, `GetCommandValues`, `GetProductMotion` and occurrence positions are checked separately. The output is built from measured point coordinates with `AddNewLinePtPt`, `AddNewCircle3Points` or `AddNewSpline`.

The review included 102 installed B32 type libraries. We did not verify a DMU Kinematics Automation method for retrieving velocity, acceleration or angular velocity series. Robot motion settings, NC trajectory endpoints and replay positions serve other purposes. This finding is limited to the inspected Automation surface. It makes no claim about interactive workbenches or separate commercial SDKs. No third-party code from this trajectory search was installed or bundled.

## Native timed motion and Replay review, 2026-12-24

This follow-up used eight public GitHub repository queries and forty code queries. The review inspected 71 repository trees, including forks and related Automation resources. Search terms included KINTime, PutCommandValues, CATKinAngleCmd, SimulationWorkbench, LoadAgent, SIMSequences, SIMExperiments, ReplayWorkbench and AddProductMotion. This is a bounded review of public, indexed material. It cannot establish that no other implementation exists.

| Reference | What was useful |
|---|---|
| [daiemon12 kinematics tools](https://github.com/daiemon12/catia-v5-mcp-server/blob/8d35361d71c4edd3b89cce183d66735d33921de5/catia_mcp/tools/kinematics.py) and [iFouder fork](https://github.com/iFouder/catia-v5-mcp-plus/blob/a5f5480d5cc115bd4067009aaeb1201224eb417a/catia_mcp/tools/kinematics.py) | Joint and mechanism commands. The two inspected files have identical contents |
| [CAD-Agent-Hub simulation](https://github.com/Cai-aa/CAD-Agent-Hub/blob/d0916db46db2dd59d61d4ebfdaf1354f1d7bc8f0/MCP/CATIA/src/catia_mcp/simulation.py) | Analysis workflows, distinct from a DMU time program |
| [dchamerski backend](https://github.com/dchamerski/catia-mcp/blob/3c806252751fd88634c454bc7532ebefe953f914/src/catia_mcp/backend/replay_backend.py) | Replays tool operations, a different use of the word Replay |
| [KxHartl command laws](https://github.com/KxHartl/roms-table-robot/blob/f2c1547f6da127ca133e67605bc26abd655e877d/src/03_macros/15_command_laws.CATScript) | Use of KINTime in robot command formulas. Apache-2.0 reference only |
| [PyCATIA Replay](https://github.com/evereux/pycatia/blob/779ecc2ecfc4d1a0f4f5bffe8d40341715073e74/pycatia/simulation_interfaces/replay.py) | Channel, sample and position interfaces. MIT reference only |

No complete verified MCP implementation for all seven requested capabilities was identified. No source files from the follow-up were installed or copied into the server. This implementation uses the installed B32 V5Automation.chm, official CAAKiiMechanismCreation / CAAKiiMechanismSolve examples, and live tests of installed type libraries.

- KinTypeLib supplies mechanism and joint operations. Knowledgeware formulas use the parameter from the mechanism's KINTime sublist.
- SIMTypeLib exposes SIMSequences, SIMExperiments and the SimulationWorkbench player. The verified agent is the scenario returned by the experiment. No claim is made for the legacy Edit Simulation dialog object.
- SimulationTypeLib provides ReplayWorkbench, Replays and Replay. Native channel samples survive reopening. Product names and stored sample counts can be inspected without reading the matrices.
- The closed variable-length path is a GSD spline driven by part formulas linked to a root dimension. This avoids relying on a generic automatic DMU trace refresh. A plain change to a fixed 4R pin reference left inconsistent hinge locations in one B32 test despite an update. The shipped adjustable example explicitly models a telescopic crank instead.

See [operating instructions](../NATIVE_MOTION.md) and [reproduction steps](../VALIDATION.md).
