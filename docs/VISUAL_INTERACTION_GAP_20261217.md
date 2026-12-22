# PyMC2 复刻版本 vs 原版视觉/交互差异盘点 —— 2026-12-17

> 任务：检查当前复刻版本与原版（MechCommander 2）在视觉和交互上的差异。
> 依据：官方源码实证 `~/.pymc2/mc2-assets/`（只读，零入库）+ PyMC2 代码现状（G1/G2/G3 收口后，commit 2f5c158，基线 1519 测试）。
> 规范：ASD-STE100；每条差异给证据（原版 文件:行号 / PyMC2 文件）。

## §1 视觉差异

| # | 维度 | 原版（证据） | PyMC2 现状 | 差距 |
|---|---|---|---|---|
| V1 | 分辨率 | 800×600 默认视口（Viewer/View.cpp:719 screenWidth=800/screenHeight=600） | 1280×720 窗口（renderer.py:88-89） | 有意现代化，留痕 |
| V2 | 默认相机 | 3D 俯仰相机（SHIFT+方向 旋转/俯仰、±缩放，missiongui.cpp:236-239/232-235） | 默认 top 2D 投影；`--projection true3d` 才对齐原版相机链（camera3d 语义=高复现） | 中——默认投影不一致 |
| V3 | 机体渲染 | TGL/ASE 3D 网格实时渲染（tgl.h:660 listOfTriangles；highlanderIdle.ase） | ASE 网格直绘（资产在场）+ 程序化色块回退（无资产）；walk 相位已接 | **A3 补收（2026-12-22）**：受击/起身官方 gesture 轨迹接通——轻击 Hit{Front/Back/Left/Right} 四向踉跄帧（hit_dir 四象限直源）、击倒 Fall{Forward/Backward}、起身 GetUp{Front/Back}（mech.h:97-122 gesture 全表；fall 管线泛化同构）；3D 管线程序化脉冲留痕 |
| V4 | 特效 | Data/Effects/mc2.fx 单一二进制特效定义（粒子/弹道/爆炸全在 fx 描述） | FXDirector 程序化粒子（烟/火/尾迹）；mc2.fx 未解析 | **已收口**（2026-12-20 V4 波）：mc2.fx 全流直源解析（mc2_fx.py，904 spec 到 EOF，EffectLibrary.cpp::Load 同构；首命中=Find 语义、复合 Effect 经 event effectID 按索引引子特效）→ FXDirector 直源消费（Effects.csv 弹种映射 ENERGY→Generic_Hit/BALLISTIC→AC_10_Hit/MISSILE→Swarm_LRM_Hit、miss→Ground_Hit_Small；子特效聚合计数/寿命/初速×0.6 标定/RGBA 颜色）；无库/名字缺失逐字节回退程序化。**A1 补收（2026-12-22）**：官方贴图粒子直源渲染——纹理名（spec 基类 MLRState MString：Smoke→FX00/Fireball/Sparks→FX01，Data/TGL/128/*.tga）+ AlphaMode 位域（>>14：火系 OneOne 加色 blit/烟尘 AlphaInvAlpha alpha 淡出）+ 渲染尺寸（2×halfHeight×pScale×0.6，CardCloud.cpp:565-596 + SpinningCloud.cpp:578 直源）；贴图缺失圆点回退。**A2 补收（2026-12-22）**：弹道飞行体三弹种官方 WeaponBolt 观感
  （weaponbolt.h:53-84 直源语义：ENERGY beam 双层线束+beamWiggle 横摆/BALLISTIC
  前亮后暗拉长弹体/MISSILE 弹体+尾焰）+ 拖尾按弹种分色 + fire 枪口焰；修复 V4 隐性
  缺陷（wtype 大小写不一致致真实对局直源 hit 特效从未命中——查表归一化） |
| V5 | UI 绘制 | 官方 fit 位图 UI：buttonlayout.fit + Icons + LogisticsScreen FIT 构造（GUI/LogisticsScreen.cpp:93-220） | 全程序化绘制（HUD/菜单/简报/百科/选项均为代码画） | **部分收口**：底栏（H1/Wave V3）+ 装配 Lab mcl_mc.fit（V5）+ 主菜单 mcl_mm.fit / 任务简报 mcl_mn.fit（V5b）+ 任务选择 MCL_CM_Layout.fit / 机库 MCL_MB_Layout.fit / 购买 mcl_m$.fit / 驾驶员 MCL_PR_Layout.fit（V5c 2026-12-21：前缀泛化管线 + 整备壳 GUI——机库/购买/驾驶员为新建屏，购买交互化复用 refit.hire；无资产回退 print 流程）。剩余：选项屏/百科/载入屏仍程序化（留后续） |
| V6 | 底栏结构 | 三页签 TACMAP/INFO/VEHICLE（controlgui.cpp:2779-2808 buttons 12-14）+ helpText 悬停说明（:971-980） | 单页 HUD + 编队栏（G3 新增）+ 键位帮助浮层 | 中 |
| V7 | 过场视频 | 任务选择/简报播 .bik 视频（MissionSelectionScreen.cpp:141-259） | 本库 Movies 0 bik / 32 tga（资产缺）→ 程序化标题卡（G2） | 资产制约，留痕 |
| V8 | 天气/光照 | weather.cpp MaxRainDrops/ChanceOfRain + lightening 天气光 + 动态光源旋转（missiongui.cpp:241-244 rotateLight） | 二态 rain（G1 脚本动作）+140 雨丝；光照标定+实时动态影已收口（T6-1） | 中——无雪/雷暴/昼夜光联动 |
| V9 | 部位瞄准反馈 | 小键盘 2/5/8 瞄腿/臂/头（missiongui.cpp:219-221） | 无部位瞄准指令 | 大（交互+视觉双重） |

## §2 交互差异

### 2.1 键位语义对照（核心差异）

原版战斗热键全表（missiongui.cpp:197-290 commands[]）vs PyMC2：

| 键 | 原版语义 | PyMC2 现状 | 判定 |
|---|---|---|---|
| S/M/L | 短/中/远程攻击模式 | S=移动（WASD）、L=装配 Lab | **冲突** |
| A/D/W | 能量武器/默认攻击/省弹 | A/D=移动、W=移动 | **冲突** |
| SPACE | 跑/走切换 | 暂停 | 语义不同 |
| P | 暂停 | 机体百科（G3） | **冲突**（原版 P=暂停） |
| M | 中程攻击模式 | 静音 | **冲突** |
| I | 信息指令（info） | 快速读档 | **冲突** |
| E/F/G | 选可见敌/强制射击/Guard 姿态 | 无（F=火力姿态近似） | 缺口 |
| J | 跳跃 | 跳跃 | 一致 ✅ |
| F2-F5 ± CTRL | 视图召回/赋槽 | 一致（F-B 直源） | 一致 ✅ |
| 方向键/SHIFT+方向 | 相机滚动/旋转俯仰 | 方向键=单位移动 | **冲突**（我们做移动） |
| ESC | 暂停 | 菜单/退出各屏 | 部分 |
| TAB | 底栏页签切换 | 无 | 缺口 |
| F9 | 目标面板开关 | 常显 | 缺口 |
| 小键盘 2/5/8 | 瞄腿/臂/头 | 无 | 缺口 |
| PageUp/Down | 停机/启机 | 无 | 缺口 |
| End | 弹射 | 无 | 缺口 |
| 小键盘 * / ÷ | 空袭/传感器打击 | 脚本动作只有 artillery_strike | 缺口 |
| BACKSPACE | 移除指令 | 无 | 缺口 |
| N / V | 航点跳转/载具指令 | 无 | 缺口 |
| F1 | 热键浮层 | H 键浮层（G3 近似对齐） | 近似 ✅ |
| [ / ]、O/I 快存读、1-9 编队、Q 托管 | 原版无 | PyMC2 有 | 有意增强（D1/用户反馈留痕） |

### 2.2 鼠标/战术指令集

| # | 维度 | 原版 | PyMC2 | 差距 |
|---|---|---|---|---|
| I1 | 右键指令 | 直接上下文下单：move/guard/repair/salvage/attack/capture（missiongui.cpp:1278-1449），无弹层菜单 | 右键移动/攻击一致；repair/salvage/capture 无 | 中 |
| I2 | 框选/拖拽 | 左键框选（同款） | 一致 ✅ | — |
| I3 | 战术指令全集 | TACTICAL_ORDER 全集：MOVE/ATTACK/GUARD/CAPTURE/WITHDRAW/STOP/EJECT/POWERUP-DOWN/瞄准部位/航点（warrior.cpp:4448-4454 + commands 表） | TacticalOrder = MOVE_TO_POINT/FIRE + 自由/停火姿态 + 跳跃 | **大** |
| I4 | 战役/后勤屏 | LogisticsScreen 完整后勤（打捞/维修/购机/雇佣）+ 主菜单含 Mechlopedia 入口（MainMenu.cpp:710-802） | 文本整备摘要 + 装配 Lab + 驾驶员面板（MVP）；主菜单无百科入口（百科在战斗内 P 键） | 中 |
| I5 | 简报屏 | 播 bik + 目标镜头切换（MissionBriefingScreen.cpp:118-189） | 三区块文本简报（2.33） | 资产制约 |
| I6 | 语音字幕 | Code 全库无 comText/subtitl 命中——语音纯音频 | G1 radio 纯音频 | 一致（目检复核项） |

## §3 补全优先级建议（官方语义边界内）

| 优先级 | 项 | 说明 | 依赖 |
|---|---|---|---|
| P1 | 官方 UI 位图复用 | buttonlayout.fit/Icons 已可解析（V5）——底栏/按钮/面板换官方位图，观感代差最大项 | fit 解析链已通 |
| P1 | 原版攻击模式键组 | S/M/L/A/D/G/E/F 映射；WASD 冲突需裁决（保用户移动键 → 原版语义键位重排留痕） | 键位路由表化 |
| P2 | 战术指令集扩全 | Guard/Stop/Capture/Withdraw/Eject/Power/部位瞄准/航点（I3）——warrior.cpp 语义直源 | TacticalOrder 扩展 |
| P2 | 右键 repair/salvage/capture | 官方后勤指令三件（I1） | 指令集先行 |
| P3 | 底栏页签化 + helpText | 三页签 + 悬停说明（V6） | UI 位图先行 |
| P3 | 昼夜/雷暴天气光 | weather.cpp 联动（V8，A4 方向） | 光照管线 |

## 变更记录

* 2026-12-17 初版：G1/G2/G3 收口后全量盘点（视觉 V1-V9 / 交互 I1-I6 + 键位全表对照 + 补全优先级）。
