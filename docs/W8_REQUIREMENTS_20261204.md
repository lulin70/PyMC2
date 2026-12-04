# W8 需求文档：ABL 脚本引擎（2.10）+ 驾驶员分配界面（2.11）

日期：2026-12-04 ｜ 波次：W8 ｜ 模板：串行 S1 需求 → S2 设计 → S3 测试计划 → S4 实现 → S5 测试 → S6 收口
触发：W7 收口门通过（2026-12-03，计划 §7.10）；W8 为 M3 里程碑波（任务深化）
取证基调（用户指令）：多参考原版源码、验收标准量化复刻程度——本波验收逐条挂原版源码证据。

## 1. 背景

### 1.1 原版 ABL 引擎证据（mc2-engine-ref 克隆，全源码在位）
- **语言面**（mclib/ablexec.h L189-221）：Pascal-like——if/case/for/repeat/while/switch/
  trans（状态迁移）语句 + 函数递归（栈帧 StackFrameHeader）+ 表达式求值（factor/term/
  simple-expression）；任务脚本 = **状态机**（ablrtn.cpp L1140-1149 getCurrentState/
  transState；transBack 返回态）。
- **脚本载体（S2 PoC 修正 2026-12-04）**：ABL 脚本**不在任务 pak 内**——原版运行时从
  missionPath 直接打开独立 .abl/.abx 文件（mission.cpp:2254/2279 + ablmc2.cpp:6454
  File::open 回调；tut_01.fit [Script] `st ScenarioScript = "tut_01"` 佐证）；运行时
  源文本编译进内存 codeBuffer（ABLi_preProcess），**无落盘字节码格式**——STATEMENT/
  ADDRESS_MARKER（0x70/0x71）是内存映像标记（abldbug.cpp 断点用），初版需求此处误读
  已修正。本地资产无 .abl/.abx → PoC 判定走计划 §4.5 退路：**语义文档手工重写**。
- **宿主函数面**（code/ablmc2.cpp L6693 起）：**238 个内建函数**（getid/gettime/
  getenemycount/settarget/ordermoveto/objectcreate/setobjectivestatus/settimer/
  getglobalvalue/setsalvage/...，全清单已取证）+ 全局变量注册（ABLi_registerInteger/
  registerReal，ablrtn.cpp L1082-1105）。
- **计划 §4 约束（PoC 后定案）**：「字节码逆向」前提证伪（无字节码）——复刻口径 =
  按原版引擎语义手工重写任务脚本（准 ABL 源），FR-3 对照表以引擎语义推导序为基准。

### 1.2 原版驾驶员模型证据（code/warrior.h）
- 三技能（L183-188）：MWS_PILOTING / MWS_SENSORS / MWS_GUNNERY（NUM_SKILLS=3）。
- 五军衔档（L199-205）：GREEN / REGULAR / VETERAN / ELITE / ACE。
- 双计数成长（L705-706）：numSkillUses / numSkillSuccesses（PyMC2 Pilot 已复刻此模式）。
- 特伤技能 20+ 种（L207-215 起）与性格特质（L191-196）——远期池，本波不做。

### 1.3 PyMC2 现状
- 脚本：Trigger DSL（5 条件 5 动作白名单，trigger.py）+ ScriptEngine（registration order
  + once/cooldown，mission_script.py L180-254）+ ObjectiveSet（W1）；**无变量/无分支/
  无状态机/无宿主函数面**——gap §2.10 判定「任务逻辑受限」成立。
- 驾驶员：Pilot（gunnery 单技能 + 派生 rank 0-5，pilot.py）挂 Mech.pilot；命中率消费点
  弹道 hit_probability(skill_rank)（M4）已接通；**无技能差异可视/无分配交互**——gap
  §2.11 判定成立。
- 数据源现成：CampaignState.roster（名册即编制）、RefitService（修理/雇佣/携带）、
  mission_chain 快照参战（roster 顺序即参战顺序）。

## 2. 目标（DOD）

1. 准 ABL 解释器落地：Pascal-like 语法子集（状态机 + 分支 + 变量 + 全局变量 + 函数调用）
   可运行；语句面与原版 ablexec.h 清单对照达标（FR-1）。
2. 宿主函数白名单复刻：原版 238 函数按任务实际使用分级复刻 P0 集；每函数行为对照
   ablmc2.cpp 对应 exec* 实现（FR-2）。
3. mc2_01 关键事件链以准 ABL 重写并在 PyMC2 跑通：增援/计时器/目标状态迁移时序与原版
   脚本逻辑一致（FR-3，复刻程度主验证点）。
4. 驾驶员分配界面：三技能 × 五军衔档可视 + 拖拽分配生效（gunnery 进弹道消费点，统计
   采样验证差异显著）（FR-4）。
5. 四门禁绿 + E2E 截图落盘 uat_w8 + Phase 3 阶段级 E2E 切片（计划 §3，W8 收口后执行）。

## 3. 功能需求

### FR-1 准 ABL 解释器（2.10，12 人天口径）
- FR-1.1 语法子集（对照 ablexec.h 语句清单）：assignment / compound / if / while /
  repeat / for / case-switch / **state-transition（trans）**；不达标项逐条在设计 §对照表
  记录（复刻程度可审计）。
- FR-1.2 表达式：算术四则 + 比较 + 逻辑 + 整/实两型（对齐 ABL_PARAM_INTEGER/REAL，
  ablexec.h L35-37）。
- FR-1.3 符号表与全局变量：脚本内局部变量 + 跨触发器/跨帧全局（对齐 ablsymt.h 符号表
  语义 + getglobalvalue/setglobalvalue）；全局可被宿主侧读写。
- FR-1.4 函数调用：脚本内自定义函数（含参数/返回）+ 宿主函数调用统一入口。
- FR-1.5 状态机：多状态（state）+ 显式迁移（trans）+ 状态内持续评估（每 tick 执行当前
  状态体）；对齐原版 getCurrentState/transState 语义（ablrtn.cpp L1140-1149）。
- FR-1.6 与存量并存：Trigger DSL / ObjectiveSet 继续工作（存量 880 测试零语义改动）；
  准 ABL 可经同一 tick_hook 驱动，两类脚本不互斥。

### FR-2 宿主函数白名单（复刻分级）
- FR-2.1 P0 集（mc2_01/tut_01 实际用到，S2 从 pak 提取定清单）：每函数实现 + 单测 +
  对照 ablmc2.cpp 对应函数语义留对照表（函数名/签名/行为/差异）。
- FR-2.2 P1 集（任务常用泛化）：objectcreate/objectexists/getenemycount/settimer/
  checktimer/setobjectivestatus/getglobalvalue/setglobalvalue 等（≤15 个，S2 定案）。
- FR-2.3 未复刻函数调用 → 显式运行时错误（不静默 no-op）——复刻边界可审计。
- FR-2.4 复刻率留痕：P0 复刻率 100%、P1 复刻率 100%（清单内）；全量 238 复刻率在
  设计文档落数字（不做全量为明示决策，非缺陷）。

### FR-3 mc2_01 事件链复刻验证（PoC 后口径定案：语义手工重写）
- FR-3.1 mc2_01 增援/计时器/目标链以准 ABL 重写；脚本逻辑依据 = 原版引擎语义
  （ablmc2.cpp 宿主函数行为 + mission.cpp 装载流程）+ .fit 任务布置实测数据
  （单位/目标/触发点均在 fit/pak 可提取）；无官方脚本文本 → 逐条对照项标注
  「语义推导」来源，复刻程度诚实可审计。
- FR-3.2 时序断言：重写脚本在 PyMC2 的事件触发 tick 序 == 需求期推导的原版事件序
  （每事件误差 ≤1 tick，30FPS tick 口径）；结果留对照表（事件 → 推导序 → PyMC2 序 → PASS）。
- FR-3.3 tut_01 作为第二样本（结构不同则加验，同则并入 FR-3.2 表）。
- FR-3.4 FR-2.1「P0=任务实际用到」修正为：P0 = 重写脚本用到的宿主函数（重写完成后
  S2 定清单）。

### FR-4 驾驶员分配界面（2.11，6 人天口径）
- FR-4.1 技能面板：三技能（piloting/sensors/gunnery，对齐 warrior.h L184-186）× 五军衔
  （green/regular/veteran/elite/ace，对齐 L199-205）卡片化显示；驾驶员名 + kills +
  use/success 双计数可视。
- FR-4.2 拖拽分配：驾驶员卡片拖到名册机甲槽位（或反向）→ 换绑 Mech.pilot；名册
  参战顺序语义不变（mission_chain 快照口径）。
- FR-4.3 技能生效闭环：分配后 gunnery rank 变化 → hit_probability 消费变化；验收 =
  高 rank 与 green rank 各 ≥50 次开火采样，命中率差统计显著（方向正确即可，阈值 S3 定）。
- FR-4.4 入口：整备界面（W2 mech_lab 同层交互模式）或独立热键面板（S2 定案，键位避让
  WASD/方向键/F/Q/L/O/I/M）。
- FR-4.5 降级：无鼠标拖拽环境（headless）→ 服务层分配 API 直测路径必通。

### FR-5 非功能
- FR-5.1 存档兼容：campaign_state 序列化扩展含新全局变量/技能字段，读档恢复
  （W4 快存快读链零破坏）。
- FR-5.2 性能：准 ABL 评估每帧 ≤1ms（40 单位战局 ≤33ms 预算不破）。
- FR-5.3 健壮性：脚本语法/运行时错误 → MissionScriptError 式显式报错（含行号），不崩
  主循环。

## 4. 非目标（本波不做）

- 官方字节码逆向/直接加载 pak 内编译脚本（计划 §4 约束；以「准 ABL 源重写」复刻）。
- 238 宿主函数全量复刻（P0+P1 清单外记远期池；复刻率数字明示）。
- 特伤技能（specialty 20+）/ 性格特质 / wounds 伤害系统（warrior.h 远期面）。
- ABL 多模块/递归栈帧全量（单模块 + 非深递归即可覆盖任务脚本）。
- 音频类宿主函数（playbetty/playspeech 等，W7 音频为程序化口径）。

## 5. 验收标准（映射 E2E）

| # | 场景（真实用户模拟） | 断言 |
|---|---|---|
| E1 | 整备→打开驾驶员面板→拖拽换绑→出击 | 三技能×五档卡片正确；换绑后参战驾驶员变化；面板键位零冲突 |
| E2 | 分配高/低 gunnery 驾驶员各 ≥50 次开火采样 | 命中率差方向正确且显著（S3 定阈值）；面板 rank/双计数与 Pilot 同源 |
| E3 | mc2_01 事件链战局推进 | 准 ABL 事件触发序 == 对照表原版序（≤1 tick 误差）；增援单位按脚本时机出现 |
| E4 | 脚本错误注入 | 非法脚本显式报错不崩主循环；无脚本战局走 Trigger DSL 路径零变化 |
| E5 | 存档读档回归 | 全局变量/技能/分配状态恢复；W4 快存快读链零破坏 |
| P3 | **Phase 3 阶段级切片**（计划 §3，S6 后执行） | 原版 mc2_01.pak + ABL 全流程：增援按脚本时机、目标链推进、分配影响命中率（≥50 采样） |

## 6. 依赖与约束

- 原版证据源：mc2-engine-ref（mclib/abl*.cpp + code/ablmc2.cpp 238 函数 + warrior.h）；
  官方资产 ~/.pymc2/mc2-assets/Data/missions（mc2_01/tut_01）零入库（计划 §2.3）。
- 消费点现成：hit_probability(skill_rank)、Mech.pilot、tick_hook、ObjectiveSet、
  CampaignState.roster、RefitService。
- 硬约束沿用计划 §2（四门禁 + E2E + 截图 + 留痕）；人天 18 = ABL 12 + 界面 6。
- 风险（计划 §4.5）：若 S2 提取 pak 内脚本失败（字节码不可读），FR-3 改以「原版脚本
  语义文档手工重写」口径并留痕——不阻塞波次。
