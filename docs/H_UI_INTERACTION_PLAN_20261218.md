# H 波：视觉/交互补全立项 —— 2026-12-18

> 上游：docs/VISUAL_INTERACTION_GAP_20261217.md §3 优先级（P1-P3 六项）。
> 用户指令：逐一补全；输入设备按本机 Mac 键盘 + touchpad（无鼠标）考虑。
> 铁律：官方资产零入库（只读 ~/.pymc2/mc2-assets/）；四门禁全绿；逐波 commit+push+CI；
> 非孤儿契约（真实调用链 + e2e 用户旅程 + uat_hN 截图，缺一打回）。

## §1 S1 考证（2026-12-18 实证）

| 主题 | 结论 | 证据 |
| -- | -- | -- |
| 战术指令枚举全表 | TacticalOrderCode：MOVETO_POINT/GUARD/STOP/CAPTURE/WITHDRAW/EJECT/POWERUP/POWERDOWN/ATTACK_OBJECT/ATTACK_POINT 等 | Code/tacordr.h:129-158 |
| 指令参数结构 | code + moveParams + attackParams（AttackMethod RANGED/DFA/RAMMING；TacticType STOP_AND_FIRE/TURRET/JOUST/FLANK_*）+ targetWID | tacordr.h:96-120/201-225 |
| CAPTURE 判定 | 可占领目标右键 → TACTICAL_ORDER_CAPTURE（占领语义挂目标对象） | missiongui.cpp:1803-1863 |
| 跑/走切换 | KEY_SPACE changeSpeed → controlGui.toggleDefaultSpeed（速度档切换） | missiongui.cpp:226/2273-2301 |
| 停机/启机/弹射 | KEY_NEXT/PRIOR=powerDown/powerUp、KEY_END=eject | missiongui.cpp:223-225 |
| 部位瞄准 | 小键盘 2/5/8 = 腿/臂/头（aimLeg/aimArm/aimHead） | missiongui.cpp:219-221 |
| 底栏页签 | TACMAP_TAB/INFO_TAB/VEHICLE_TAB 三页签互斥 + TAB 键循环（switchTabs） | controlGui.cpp:1594-1605/2777-2813 |
| 按钮数据源 | ControlButton.initButtons() 从 .fit 读 ID/helpText/文件名/纹理坐标 | controlGui.cpp:2241；controlGui.h:63-104 |
| UI 布局直源 | Data/Art/buttonlayout{640,800,1024,1280,1600}.fit——**1280 与本窗宽同源**；144 段（TabRects/HelpText/VehicleButtons/VideoWindow…） | Data/Art/buttonlayout1280.fit |
| 界面位图 | Data/Art 663 文件（Cursors1-6a.tga、MCL_GN_SmallIcons、MCUI_GN_MechIcons 等） | Data/Art 盘点 |
| 底栏含编队栏 | ControlGui init 含 force group bar（官方有此栏——G3 编队栏语义对齐官方） | controlGui.cpp:2751-2758 |
| helpText | 悬停 → helpTextHeaderID/helpTextID → 底栏 HelpText 区绘制（HelpTextLeft=250/Bottom=601） | controlGui.cpp:971-980/1194-1216 |

### Mac 键盘 + touchpad 适配要点（用户约束）

- 无鼠标：右键 = touchpad 双指点按（macOS 系统映射，pygame 原生收 BUTTON_RIGHT——零改动）；中键 = 三指点按（不可靠）→ 相机中键拖拽已有键盘替代（SHIFT+方向，true3d），留痕；
- 无小键盘：原版小键盘 2/5/8 部位瞄准、\*/÷ 空袭/传感器打击 → 键位重排（S2 裁决）；
- PageUp/Down/End：Mac 键盘 fn+↑↓/fn+→ 可发原生键值 → 保留原键。

## §2 六波矩阵（接线点/非孤儿证明）

| 波 | 内容 | 接线点 | e2e 旅程 | 截图 |
| -- | -- | -- | -- | -- |
| H2 | 原版攻击模式键组 + Mac 重排 | handle_event 键位路由表化（commands 直源）；H 帮助浮层同步 | 各键下发对应 TacticalOrder | uat_h2 |
| H3 | 战术指令集扩全 | TacticalOrder 扩 STOP/GUARD/CAPTURE/WITHDRAW/EJECT/POWER/AIM/RUN；Mech/Service 语义执行 | 每指令一条旅程 | uat_h3 |
| H4 | 右键后勤指令三件 | _issue_context_order 分派 repair/salvage/capture（载具实体承接） | 右键维修/打捞/占领 | uat_h4 |
| H1 | 官方 UI 位图复用 | buttonlayout1280.fit 解析 → 底栏/按钮/页签官方位图渲染（资产只读直引） | 战场 HUD 官方观感 | uat_h1 |
| H5 | 底栏三页签 + helpText | 页签状态机（TAB 循环）+ 悬停说明区（fit HelpText 直源） | TAB 切页签 + 悬停 | uat_h5 |
| H6 | 天气光联动 | rain → 场景光照 dim + lightening 闪帧（weather.cpp 语义） | 雨天变暗 + 闪电帧 | uat_h6 |

依赖：H3 → H4；H1 → H5。执行序：H2 → H3 → H4 → H1 → H5 → H6（逐波独立 commit + CI）。

## §3 DevSquad 裁决（S2）

- 键位冲突裁决：**用户跳过提问 → 采用推荐方案（2026-12-18）**——保留 WASD/方向键移动
  （用户历史反馈 touchpad 移动不便）；原版攻击模式组重排 ALT+S/M/L/A/D；部位瞄准
  ALT+2/5/8（Mac 无小键盘）；空袭 ALT+U、传感器打击 ALT+K；M=静音保留、P=百科保留
  （暂停走 ESC/Space）、I=快读保留（信息指令 CTRL+I，信息指令 H3 波并入）。原版语义
  全保留，ALT 前缀留痕；全表进 H 帮助浮层（H2 同步）。
- architect：指令集按 tacordr.h 枚举直源扩展，TacticalOrder 单类多 code（与原版同构）；UI 位图走 fit 解析既有链（ButtonLayout 先例）扩展。
- tester：每指令 e2e 旅程 + 键位逐键断言；截图子门禁逐波。
- security：fit/位图只读直引不入库；路径白名单不变。
- ui-designer：Mac touchpad 语义映射表进指南 §2；帮助浮层标注 Option(ALT) 键。

## §4 执行跟踪

| 波 | 状态 | 提交 |
| -- | -- | -- |
| H2 | 完成（unit 9 + e2e 3 + uat_h2 3 张目检过；sensor strike 挪 H3——视野系统改造单独做透） | 见 §5 |
| H3 | 完成（unit 21 + e2e 5 旅程 + uat_h3 5 张目检过：停机/弹射 Fall 残骸/占领驻留/传感器 blip/撤离离场） | 见 §5 |
| H4 | 完成（unit 15 + e2e 2 旅程 + uat_h4 3 张目检过：残骸回收 RP 入账/维修站驻留修满） | 见 §5 |
| H1 | 完成（unit 6 + e2e 1 旅程（资产 skipif 门控）+ uat_h1 2 张目检过：官方命令按钮区/三页签位图/blip.tga 直引） | 见 §5 |
| H5 | 完成（e2e 2 旅程 + uat_h5 4 张目检过：三页签内容切换/TabRect 金色高亮/INFO 提示/编队清单） | 见 §5 |
| H6 | 完成（unit 7 + e2e 1 旅程 + uat_h6 4 张目检过：clear 基线/rain dim/storm 白闪/clear 回归） | 见 §5 |

## 变更记录

* 2026-12-18 初版：S1 考证（tacordr.h 全表/fit 直源/控制页签）+ 六波立项 + Mac 输入适配要点。
* 2026-12-18 S2 裁决收口：用户跳过提问 → 采用推荐方案（WASD 保留 + ALT 重排）。
* 2026-12-18 H2 收口：攻击模式键组（ALT+S/M/L/A/D 射控层）+ 部位瞄准（ALT+2/5/8）+
  空袭（ALT+U）；TacticalOrder.aim_location 字段（attackParams 同构）+ fire_at 部位
  锁定 + dispatcher 透传；模式提示行 + 键位浮层 13 行 + 指南 §2/§3 同步；
  sensor strike 挪 H3（视野系统改造单独做透）。
* 2026-12-18 H3 收口：战术指令集扩全（tacordr.h TACTICAL_ORDER_* 直源）——停机/启机
  （PageDown/PageUp， Mech.powered_down 入 move/jump/fire 拒绝链）+ 弹射（End，
  ejected 免 deathscream + CT 全毁走 Fall 残骸）+ 撤离（CTRL+SHIFT+W 重排留痕，
  最近边缘 tile 抵达离场转 withdrawn_units 不结算）+ 占领（右键 captureable 建筑
  驻留判定 → captured + object_captured 事件）+ 传感器打击（ALT+K，SensorStrike
  8s 脉冲 + 渲染层黄点 blip——blip.tga 直引挪 H1）+ 跑/走档（SHIFT+SPACE，
  dt_sim×1.5）；OrderType 扩 5 枚举 + dispatcher 5 case + Unit 协议扩 3 字段
  （Vehicle/Turret 恒 False 缺省）；键位浮层 18 行 + 指南 §3 同步。
* 2026-12-18 H4 收口：右键后勤（tacordr.h TACTICAL_ORDER_RECOVER/GETFIXED 直源
  warrior.cpp orderRecover/orderGetFixed）——右键残骸 → 单位进驻 → 残骸回收离场 +
  object_recovered 事件（RP 按完好度即时入账，main 层 combat_hook 消费，与战后
  SalvageService.salvage_value 同式）+ 右键维修站（BattleObject.refit）→ 驻留
  恒速恢复 hull（REPAIR_HULL_PER_S=6，MechChassis.repair_hull 按出厂快照先装甲后
  结构，摧毁部位不修——官方 mechBay 载具 bay 挪后续波留痕）；OrderType 扩 2 枚举
  + dispatcher 2 case；键位浮层 19 行 + 指南 §3 同步；测试隔离：其他友军远置防
  占位阻挡（px-02 默认站位 = 维修站选址冲突）。
* 2026-12-18 H1 收口：官方 UI 位图复用——buttonlayout1280.fit 解析扩展（Button0..N
  命令按钮段与 Static 统一进 pieces 预合成画布 + HelpCaption/HelpDesc 随段收集
  button_helps（H5 悬停消费）+ TabRect0..2 三页签高亮区直源 tab_rects）+ 官方
  blip.tga 直引传感器显形（H3 程序化黄点收口，无资产回退圆点）；真实资产下底栏
  官方观感（三页签/警示纹托盘/命令按钮区/官方 mech 精灵）；e2e 资产 skipif 门控
  （CI 跳过；create_game 需显式传 asset_pack——主入口同链）。
* 2026-12-18 H5 收口：底栏三页签 + helpText——TAB 键循环 TACMAP/INFO/VEHICLE
  （controlGui.cpp buttons 12-14 页签语义 + Mac 键位重排 TAB）；Game.panel_tab
  状态机 → render(panel_tab) → _draw_tactical_hud 三分支（tab0 存量地图+信息窗
  D1 互斥 / tab1 信息窗常显+未选中提示 / tab2 编队清单 roster）+ TabRect 金色
  描边高亮（官方 blink MVP 静态化）+ 悬停说明（鼠标入 TabRect → helpText 槽位
  本地文案——官方 HelpCaption id 无字符串表留痕）；Renderer3D 同协议接受忽略；
  回退模式（无资产）页签内容同样生效。
* 2026-12-18 H6 收口：天气光联动——weather 三态扩 storm（weather.cpp rainLevel≥2.0
  雷暴档直源）+ lightening 判定链（weather.cpp:280-336 直源同构：check 1.0s 掷闪
  → level 64..255（64+RandomNumber(192)）→ >192 flicker 随机升/降否则只降；
  非 storm 归零）；渲染层 rain/storm 全屏 dim 暗层（weatherNightFactor=
  rainLightLevel/4 同构——rain α60/storm α110 两档）+ storm 闪帧白闪（level×0.8
  α 上限 200）；tick_systems 尾编排 _tick_lightening（渲染层只消费）；3D 光照
  联动留后续波（2D overlay 闭环先行留痕）。
