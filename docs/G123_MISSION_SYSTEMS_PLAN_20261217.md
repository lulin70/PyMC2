# G1-G3 复刻补全立项：任务内容系统 / 过场载入 / 界面补全

日期：2026-12-17 ｜ 性质：DevSquad 三波立项（官方源码 209 文件逐域盘点 → 复刻优先裁决）
触发：用户指令「1-3 都需要补全，功能必须接线非孤儿，每波 e2e 用户旅程 + 截图验证」。

## 0. 非孤儿契约（用户铁律，波级 DOD 前置）

每项功能交付时必须同时满足三条，缺一即打回：

1. **真实调用链**：功能在游戏主流程被触发（脚本动作 / 事件钩子 / 键位路由 / HUD 绘制），
   不允许只存在模块与单测（DevSquad anti-ghost 原则同口径）；
2. **e2e 用户旅程**：模拟真实玩家输入/事件链复演功能生效（event.post / run_frame 全链）；
3. **截图子门禁**：docs/assets/uat_gN/ 留目检证据（像素探针或人工目检）。

## 1. S1 考证结论（2026-12-17 实测）

- **Data/Sound/Pilots = 620 条 per-warrior 无线电语音**（Pilot1-14 子目录，plt1_* 命名：
  acknowledge/deathscream/mechcrippled/hittingmines/airstrikeattack/ejecting/…）——
  radio.cpp 的 messageInfo 真源；G1 radio 波接线主素材。
- **Data/Movies = tga 图标集**（artiller/bubba/chopper…128px Targa，无线电呼叫图标语义），
  **无 .bik 视频**——「过场动画」挂起留痕；Cinema1-5.wav 仅为音轨。
- **Data/Effects/mc2.fx = 二进制特效定义**（Fireball/Missile_Flare 段实测）——格式解析
  工程量大，G1 VFX 走程序化粒子，.fx 解析挂起留痕。
- weather.cpp：任务参数键 MaxRainDrops/StartingRainLevel/ChanceOfRain（pak 直源）。
- gate.cpp：OpenRadius 接近开启 + 阵营判定 + 自动闭合。
- artlry.cpp：任务事件召唤弹幕（team 归属）+ 布雷场引用。

## 2. 波次与接线点（全部经主流程触发）

### G1 任务内容系统（五系统）

| 系统 | 域逻辑 | 接线点（非孤儿证明） | e2e 旅程 | 截图 |
| -- | -- | -- | -- | -- |
| 天气 weather | WeatherState（clear/rain） | 脚本动作 set_weather → service.weather → 经典渲染器雨幕 overlay（粒子探针） | 脚本触发 → 帧推进 → 雨像素出现/消失 | uat_g1/g1_weather_rain.png |
| 雷场 mines | Minefield（tile 武装/触发耗损） | 脚本动作 add_minefield → service.tick 入雷 tile → 伤害 + 无线电 hittingmines | 单位移入雷区 → hull 下降 + tile 耗损 | uat_g1/g1_minefield_armed.png / g1_minefield_crossed.png |
| 炮击 artillery | ArtilleryStrike（delay/弹数/间隔/半径散布） | 脚本动作 artillery_strike → tick 定时落弹 → 半径伤害 + impact FX 钩 | tick_reached 触发 → 单位受损 | uat_g1/g1_artillery_barrage.png |
| 门 gates | Gate（open/close 状态机 + OpenRadius 接近开启 + 离开闭合） | 脚本动作 spawn_gate → tick 邻近判定；关闭门 tile = 移动阻挡（tick 末位校正回退） | 单位接近 → 开 → 穿过 → 离开 → 闭 | uat_g1/g1_gate_closed.png / g1_gate_open.png / g1_gate_closed_again.png |
| 无线电 radio | PilotVoice（Pilots 索引 + 事件映射） | 移动指令 → acknowledge；击毁 → deathscream；重创(<30%) → mechcrippled；触雷 → hittingmines；combat_hook("radio") → AudioBus | 各事件触发 → 假 pack 断言语音 key 消费；键盘移动 acknowledge 旅程 | （语音无像素——结构钉 + uat_g1/g1_formation_move.png） |

### G2 过场与载入

- **LoadScreen**：任务选择确认 → 载入屏（进度步进 + 任务名，≥1.2s，按键/点击可跳过）→ 简报；
  接线点 = main() 战役循环 mission create_game 前（官方 LoadScreen 语义）。
- **开场叙事屏**：新战役起跑首关前 Cinema 音轨（Cinema1.wav）+ 程序化标题卡（Movies 实证
  无 bik 视频——挂起留痕）；接线点 = _run_main_menu 新战役路径。
- e2e：菜单选关 → 载入屏出现 → 跳过 → 简报；截图 uat_g2/load_screen.png。

### G3 界面补全（接线明细 2026-12-17 考证）

| 功能 | 接线点 | e2e 旅程 | 截图 |
| -- | -- | -- | -- |
| 键位帮助 KeyboardRef | H 键浮层（battle 路由；Game.show_keyboard_ref 翻转；任意键关） | 进战斗 → H → 浮层现 → 任意键关 | uat_g3/keyboard_ref.png |
| 编队栏 ForceGroupBar | run_frame 渲染尾（formations 数据驱动，Ctrl+1-9 建队即现；槽位=号+成员数+存活数） | Ctrl+1 建队 → 槽位现成员数 → 成员阵亡灰显 | uat_g3/force_group_bar.png |
| 机甲百科 Mechlopedia | P 键屏（screen_state="mechlopedia" 复用 roster 拦截路由；ESC 退；卡片=id/阵营/hull/热量/武器/驾驶员） | 进战斗 → P → 卡片现 → ESC 退 | uat_g3/mechlopedia.png |
| 选项屏 Options | 主菜单「选项」项（MENU_ITEMS 插「读档」后）→ 音量屏（←→ 调 Music/Betty 0.1 步进，AudioBus.set_volumes 即时生效 + save_volumes 写 prefs 官方键） | 菜单 → 选项 → 调音量 → ESC 返回（prefs 落盘） | uat_g3/options.png |

键位冲突核对（2026-12-17 复核）：H/P 均未绑定（现有 L/R/O/I/F/Q/J/M/Space/[/]/F2-F5/1-9/方向/WASD）。

## 3. DevSquad 评审（S2）

- **architect**：G1 五系统统一入 domain/mission_systems.py（纯域 + service 编排），脚本动作
  走既有 TriggerAction 白名单扩展（触发即调用，天然非孤儿）；radio 走 combat_hook 新 kind
  （fire/impact/destroy 先例），同意。
- **tester**：每系统三件套（unit 状态机 + e2e 旅程 + 截图）；gate 阻挡语义用 tick 末位校正
  （先存前位、越界回退——不动 Mech._advance_move 内核），同意附条件。
- **security**：Pilots/Betty 路径白名单不变（Data/Sound 层内）；脚本新动作参数 loader 严格
  校验（缺参数显式报错），同意。
- **共识**：通过（100%）。G1 → G2 → G3 依次收口，逐波独立 commit + CI。

## 4. 执行跟踪

| 波 | 状态 | 提交 |
| -- | -- | -- |
| G1 | 完成（unit 25 + e2e 5 + uat_g1 截图 8 张目检过；回归修复：击杀扫描去重 + Fall 收口保护） | 见 §5 |
| G2 | 完成（unit 9 + e2e 5 + uat_g2 截图 2 张目检过；接线：main() 战役循环载入屏 + _run_main_menu 新战役开场叙事） | 见 §5 |
| G3 | 完成（unit 12 + e2e 4 + uat_g3 截图 5 张目检过；接线：H/P 键路由 + run_frame 叠加 + 主菜单选项项音量落盘） | 见 §5 |

## 5. 变更记录

- 2026-12-17 初版：S1 考证（Pilots 620/Movies tga/fx 二进制）+ 三波立项 + 非孤儿契约。
- 2026-12-17 G1 收口：commit 8dbd6ab（unit 25 + e2e 5 + uat_g1 8 张；回归修复：击杀
  扫描去重/Fall 收口保护/读档残骸误报）。
- 2026-12-17 G2 收口：commit 5b0662b（unit 9 + e2e 5 + uat_g2 2 张；全量 1503 passed
  + e2e 167 passed 复演）。
- 2026-12-17 G3 收口：H 键位帮助 / P 机体百科 / 编队栏 / 主菜单选项项（音量落盘）；
  指南 §3/§5 同步；测试 unit 12 + e2e 4 + uat_g3 5 张。
