# 缺陷弥补总方案（Defect Remediation Plan）——2026-12-22

> 任务：终版审计缺陷 3-7 后续优化弥补，按项目生命周期推进。
> 依据：官方源码/资产实证（~/.pymc2/mc2-assets，只读零入库）+ PyMC2 现状
> （缺口总方案 17 波收口 commit 0ee46f5，全量 1784 passed 2 skipped）。
> 规范：ASD-STE100；每项给直源依据与验收口径；每波独立 commit+CI success。

## §1 缺陷总账（终版审计 §5 缺陷清单 3-7 项）

| # | 缺陷 | 直源依据（S1 已考证） | 现状 |
|---|---|---|---|
| 缺3 | CJK 官方字形未接（挂起留痕） | gos_DBCS（Font3D_DBCS_Storage.hpp）= 运行时表面渲染；Font3D.hpp FontInfo.hFontTTF = GDI TTF 句柄；d3f CharCount 33-256 单字节 | 系统已走系统 TTF——语义考证待闭环 |
| 缺4 | d3f 多纹理扫描挂起（dwSize 语义未定） | Font3D.hpp:35-56：D3DFontData1（sig "D3F4"）+ D3DFontTexture{dwSize;bPixels[]} + bTexture[256] 每字符纹理索引 | 单纹理文件尾反推口径在用；dwSize=纹理边长实证（256↔65536=256²、128↔16384=128²） |
| 缺5 | bolt .obj RGB 未解析（程序化色系） | weaponbolt.cpp:156-162（MidEdge/Middle 缺省 0x00ffffff）+ :224-238 四段 RGB 读取 + :304-306 bgrTorgb 官方 BGR→RGB；真值在武器 .fit [BoltProjectileData]（ac5 FrontRGB=65535 等） | 三弹种程序化色系在用 |
| 缺6 | 3D 管线 gesture 程序化脉冲 | ASE Hit/Fall/GetUp CONTROL 轨迹已解析（A3）；mech3d.cpp gesture 帧步进语义（mech3d.py:9 留痕） | renderer3d.py:606 hit_pulse 正弦近似 |
| 缺7 | 树模式任务内容程序化循环 | 官方任务 .fit 24 个（Data/Missions/mc2_XX.fit）：[Part N]（TeamID 0=玩家 PlayerPart/1=敌方、CSVFile=机甲名、PositionX/Y/Rotation/Damage、ObjectProfile pv=载具/PM=机甲）+ [MissionSettings]（ResourcePoints/DropWeightLimit）+ [Cameras]（Day/Sunset/Night 光照 + LightDirPitch/Yaw——可反哺 A5） | mission_chain 程序化编制循环 |

## §2 分波弥补计划（五波 + 终审）

| 波 | 范围 | 直源依据 | 验收 |
|---|---|---|---|
| 波1 | d3f 解析器收口：dwSize=纹理边长语义 + 多纹理块遍历（头表 + N×(4+dwSize²)）+ bTexture 每字符纹理选择 + 旧格式 D3DF 兼容 | Font3D.hpp:35-56 + 28 个真实 d3f 实证（20 新 / 11 旧） | 解析器过全部真实 d3f 定向测试（挂起消除） |
| 波2 | CJK 官方语义闭环：gos_DBCS 全消息运行时渲染语义实证 + 混排整串回退口径钉测 + 留痕升级（挂起→已考证） | gos_DBCS（m_msg 整条消息）+ Font3D hFontTTF | 语义测试钉住「纯 ASCII→d3f 字形 / 含 CJK→整串系统 TTF」双口径 |
| 波3 | 弹种色直源：武器 .fit [BoltProjectileData] 四段 RGB（BGR→RGB 官方转换）→ bolt 渲染渐变取色；缺字段回退官方缺省 0x00ffffff | weaponbolt.cpp:156-162/224-238/304-306 + ac5/snipercannon/gauss_lt/flamer 真值 | 三弹种开火观感区分 + 真实弹色 uat 截图 |
| 波4 | 3D 管线 gesture 接入：hit 方向四象限 → ASE Hit/Fall/GetUp CONTROL 轨迹幅度 → pitch/roll 偏移（替换正弦脉冲）；GetUp 接起身相位 | A3 gesture 管线 + mech3d.cpp 帧步进语义 | 3D 视角受击/起身观感 uat 截图 |
| 波5 | 树模式任务 .fit 回放：mission_fit.py 解析 [Part N]/[Warrior N]/[MissionSettings] → 敌方编制/位置/损伤官方直读（替换程序化循环）；[Cameras] 光照 → A5 set_light 接线 | mc2_01.fit 实证（TeamID 语义/CSVFile/光照字段） | 树模式关卡用官方编制 e2e（敌方阵容打印取证）+ uat |
| 终审 | 全流程模拟真实用户 e2e（官方任务全旅程）+ 性能基准 + 评估报告 | 缺陷 3-7 全部闭环 | 四门禁 + e2e + 报告落档 |

## §3 排序原则与依赖

1. **波1 先行**：d3f 解析器是字体基础设施，波2 依赖其正确性。
2. **波2 随后**：字体语义闭环收尾，消除挂起留痕。
3. **波3/4 独立**，观感收益直接（每次开火/受击可见）。
4. **波5 收尾**：任务内容最大波，依赖前四波不动其口径。
5. 终审 = 用户规则 3（发布前模拟真实用户 e2e）。

## §4 统一验收口径（每波）

DevSquad 五步工作流：S1 官方直源考证（文件:行号留痕）→ S2 裁决（范围+回退口径）→
S3 实现 → S4 四门禁（ruff format/check、mypy、全量 `.venv/bin/python -m pytest`）+
uat 截图目检 + e2e 旅程 → S5 commit+push+CI success。全程：官方资产零入库（只读）、
无资产逐字节回退、incidental 截图还原（排除当波 uat 目录）。

## §5 范围外（裁决留痕）

- 缺陷 1（.bik 视频）/ 缺陷 2（TextID 字符串表）：资产制约不可弥补，维持既有近似口径。
- 缺陷 8（雪程序化）：官方无雪系统实证，维持近似口径。
- 缺陷 9（main.py 拆分/性能优化）：工程债非玩家体验项，维持不优先（性能 7.12ms/帧已达标）。
- 波5 范围限敌方编制+光照+任务元数据（ResourcePoints/DropWeightLimit）；官方 ABL 脚本
  逻辑（Objectives/Conditions/Actions 触发器）超单机复刻范围，不做。

## 变更记录

* 2026-12-22 初版：终版审计缺陷 3-7 五波排程；S1 直源考证完成
  （Font3D.hpp d3f 双格式语义 / gos_DBCS 运行时渲染 / weaponbolt.cpp 四段 RGB
  bgrTorgb / ASE 轨迹幅度 / mc2_01.fit TeamID-Part 语义 24 任务实证）。
* 2026-12-22 波1 收口（945f696/CI 51078873404）：d3f 双格式解析——dwSize=纹理
  边长官方语义实证（AgencyFB20 总长 67161 = 1621+4+256²、bX max 254/bY max 196
  > 127 → 128×128 装不下；Arial Narrow 18009 同构 128²）；旧口径 128×128×4 为
  字节量巧合（65536 双解释等量）字形实际错切 → 1 字节 alpha 掩码 + 白底着色渲染
  （官方 drawText 调用时着色语义）；多纹理 bTexture[256] 选块（Font3D.hpp:44）；
  旧格式 D3DF 兼容（5136 头表，Impact11/LucidaConsol7/abbey14 实证）；真资产 28
  件全解析 + 'A' ink 密度一致性；全量 1789 passed 2 skipped。
* 2026-12-22 波2 收口（07ed1e5/CI 51079001540）：CJK 官方语义闭环——gos_DBCS
  m_msg 全消息缓冲直源（官方 CJK 不在 d3f，双字节消息整条走运行时系统字体渲染
  ——PyMC2 系统 TTF 口径即官方语义）；render_text 任一 ord>255 → 整串 None（混排
  丢字缺陷修复：旧口径 'A甲B' 渲染为 'AB' 静默丢甲）；缺陷3 挂起留痕升级为已考证
  闭环。
* 2026-12-22 波3 收口（79c502c）：弹种色官方直源——武器 .fit [BoltProjectileData]
  四段 RGB（weaponbolt.cpp:156-162 缺省 0x00ffffff + :304-306 bgrTorgb 官方 BGR
  →RGB）；25 件全量扫证（ac10 黄/lrm 灰弹头红橙尾焰/gauss 青等）；五武器 id 映射
  缓存 + renderer 弹体/弹束官方色消费；parse_fit_sections 扩 ul/uc 前缀；缺陷5
  挂起收敛为激光系 ProjectileLaserData 调色板反查（uc f0Color=233 索引——无独立
  调色板文件留痕）。
* 2026-12-22 波4 收口（e59fe06）：3D 管线 gesture 接入——_gesture_pose 方向化
  姿态（front→后仰 recoil/back→前倾/left-right→侧倾 roll，mech.h:97-122 官方
  语义）+ 快起缓衰包络（官方 Hit 单次 jolt，替换 A3 正弦振荡）+ 击倒方向化
  （A3 ASE_FALL_SUFFIX_BY_DIR 直源）+ scene3d roll_deg 局部 Y 轴；uat_wave4
  三姿态同框目检通过；缺陷6 收口。
* 2026-12-22 波5 收口（0129496）：树模式任务 .fit 官方回放——mission_fit.py
  解析（Part/TeamID/CSVFile/ObjectProfile/Damage/MissionSettings/Cameras 光照）；
  官方坐标 bbox 归一化 tile 域留痕；官方编制全量入场（mc2_01 = 3 玩家+26 敌方、
  mc2_05 = 41 敌方官方名显形）+ pv*→Vehicle 分派 + Damage→hull 扣减；rp_reward
  经济换算挂起留痕（官方 22000 vs 消费端 40 尺度差 500×）；uat_wave5 开局目检
  通过；缺陷7 收口。
* 2026-12-22 终审：全量四门禁 + 五波 CI success + 评估报告
  GAP_DEFECT_ASSESSMENT_20261222.md 落档（缺陷 3-7 全部闭环；挂起留痕余激光系
  调色板反查/经济换算/雪系统等口径项）。
* 2026-12-23 波 R1 收口（4194b23/CI 51254992749）：选项屏鼠标点击——用户实机
  缺陷（点取消/确定无响应）；handle_options_click 官方几何命中 + main.py 接线
  + 6 例钉测；C2 键盘-only 验收盲区承认。
* 2026-12-23 波 R2 收口（127eec8/CI 51258806267）：选项屏页签点击切换——用户实机
  缺陷（页签纯装饰）；selected_tab 四页签状态 + 点击/TAB 双路径 + 四页内容
  （热键页官方键位表真数据、画质/玩法页诚实说明）+ 音量键页门控 + 24 例钉测。
* 2026-12-23 波 R3（用户实机反馈：战斗是顶部视角非 MC2 后方俯视）：
  - S1 考证：MC2 官方战斗呈现 = 真 3D 斜俯视（GameOS Direct3D + MCLib
    mech3d.cpp；官方参照 mc2_screenbusy_scene.jpg pitch≈30 机位）；PyMC2 缺省
    projection="top" 顶视正交即用户所见。花斑疑点排除：MadcatRGB.tga 洋红 0%
    非 chroma、UV 渐变 GL 实验平滑（r3_uv_debug.png 留痕）= UV 管线正确；
    V 底起/贴图同源（sprite 逐字节=TGA）、faces/tfaces 对齐、面质心采样
    蓝主 12/275 红——「花斑」实为官方 128×128 图集放大观感（MC2 同源同清度）。
  - S3 实施：① main.py --projection 缺省 top→true3d（top 保留显式选项）；
    ② create_game true3d 开局相机对准玩家编队质心（MC2 机降点镜头语义；
    top/iso 保持 (0,0) 存量红线）；③ 机甲独立环境光 MECH_AMBIENT=0.45
    （观感调优如实留痕非官方直源——地形 0.12 下机甲 flat 法线背光面近黑）。
  - 留痕：r3_battle_start/r3_battle_zoom/r3_uv_debug 目检截图 docs/assets/uat_r3/。
  - R3 追加（交互启动段崩溃修复，exit 134 实证留痕 2026-12-23）：真实驱动上对
    2D 窗口 moderngl.create_context() 段崩溃——GLScene.create(surface=窗口) 路径
    与 main.py 2D 菜单体系互斥（OPENGL 窗口不接纳 blit）。修复：Renderer3D 统一
    standalone 离屏 FBO 渲染 + 帧尾 _present 读回 blit（GLScene.create
    surface=None）；交互/菜单/CI readback 三路径兼容，2D 窗口实测
    r3_interactive_2dwindow.png 斜俯视正常呈现。
  - R3 收口（6d0b83b/CI 51280772824 success）：全量 1827 passed 2 skipped +
    ruff/mypy 绿；实机验证启动→战斗→结算→退出全链 exit 0（战役失败收局=
    正常游玩流程）。遗留已留痕：机甲涂装队伍变体（官方绿灰 vs MadcatRGB 蓝
    图集）、3D 雾效/阴影强度打磨、iso 地形接缝。
* 2026-12-23 波 R4（用户实机反馈：Mac 无右键——操作须符合触控板人体工学）：
  - S1 缺陷考证：①renderer3d.handle_camera_drag 自 T3-5 起从未接线（右键拖拽
    旋转实为未生效——孤儿方法留痕）；②macOS 触控板滚动只发 MOUSEWHEEL、
    不合成 button 4/5——Mac 上缩放/旋转实际全部不可用。
  - S3 实施：①OPTION+左键拖拽 = 相机旋转/俯仰（Mac Option 单指拖主手势，
    不与框选冲突）；②右键拖拽接线修复 + 拖拽/点击阈值分派（>4px=旋转、
    抬起未拖=上下文指令——missiongui cameraClicked 同构，指令派发自 DOWN
    移至 UP=真实点击语义）；③MOUSEWHEEL 分流（true3d 相机档距 / top·iso
    三档缩放 camera_ctl.zoom_wheel）；④键位帮助/HUD 提示同步（热键页自动
    继承 KEYBOARD_REF_LINES）。
  - 存量测试同步：右键单 DOWN 断言 7 处补 UP（真实点击语义——测试即用户）。
  - 钉测：test_r4_mac_camera 9 例（OPTION 拖拽/框选零扰动/右键拖拽/未拖派
    指令/阈值抑制/MOUSEWHEEL 双路/iso 三档/top no-op）。
  - R4 收口（2f761dc/CI 51361740457 success）：全量 1835 passed 2 skipped
    （g3_ui 键位表行数钉 19→21 同步）+ ruff/mypy 绿。
* 2026-12-24 波 R5（用户实机反馈三连：开局流程/选择框/难度判定）：
  - Q1 考证：出击确认机制存在——主菜单→任务→载入屏（任意键跳过）→简报屏
    （ENTER/SPACE/PLAY 出击；确认前战斗推进与敌方 AI 全挂起）。误触根因 =
    载入屏连按穿透简报确认。修复：简报打开首 24 帧（0.4s）确认零消费
    （briefing_open_frame 锚点）。
  - Q2 选择框三层错位修复（true3d）：①拖框绘制把世界坐标当屏幕像素 →
    world_to_screen 投影后绘制；②框选判定世界 AABB ≠ 屏幕框（旋转/缩放相机
    漏选/错选）→ 屏幕空间「所见即所选」MC2 语义；③点击阈值世界拖距随缩放
    失真 → 屏幕 px。top/iso 世界坐标存量口径不变（渲染逐字节红线）。
  - Q3 难度判定：默认局 2v1（ppc+mlaser vs mlaser）、玩家侧无托管需手操
    （Q 键可托管）——战败主因 = 操作未熟未下达指令（敌 AI 自动进攻、玩家
    原地挨打）。口径留痕不动数值；如需平衡另立项考证官方 mc2_01 编制。
  - 钉测：test_r5_selection_briefing 4 例（屏幕空间双选/阈值单击/拖框投影
    smoke/简报冷却）。
* 2026-12-24 波 R6（用户实测反馈「框选可以，移动很麻烦」——Mac 单指全流程）：
  - 左键单击语义升级 _left_click_action（down/up 路径共用）：模式确认（空袭/
    攻击/瞄准与右键执行同语义）> 点己方单位 = 选择 > 选中时点地面/对象 =
    上下文指令（移动/占领/打捞/维修——_handle_right_click 同路由）> 无选中
    点空地 = 存量 select_at 空点口径。拖拽 = 框选（R5 屏幕空间）不变；右键/
    双指点按原语义全保留。
  - 键位帮助 +1 行（左键点地面）；g3_ui 行数钉 21→22。
  - 钉测：R6 四例（选中点地面移动/点单位选择零指令/无选中空点 no-op/攻击
    模式左键确认）。
  - Q3 难度考证（进行中转留痕）：战役链走官方 .fit 编制回放——mc2_01 全量
    26 敌方入场（8 步兵+7 LRM 载具+4 centipede+4 harasser+2 urbanmech+
    1 starslayer）vs 2 玩家机甲，无波次/休眠语义 → 战败主因 = 编制全量
    （非数值错配）。平衡另立项考证官方触发器/波次（ABL 范围边缘，需裁决）。
  - R5+R6 收口（e3b05f4/CI 51538513245 success）：全量 1844 passed 2 skipped
    + ruff/mypy 绿。
* 2026-12-24 波 R7（用户裁决：Q3 难度根因要修——「源代码是怎么管理的？」）：
  - S1 直源考证：官方任务管理 = 主脚本 mc2_01.abl 触发器布尔分波激活
    （patrol1/2/3_triggered、Starslayer_Trigger、infantry1_triggered）+
    Data/Missions/Warriors/mc2_01_*.abl 每组 FSM——setTargetPriority 接触
    半径 125-300px、CONTACT_CRITERIA_VISUAL_OR_SENSOR、巡逻路径、
    poweredDown/poweredUp 关机待机、willRequestHelp。敌方并非开局全量冲锋。
  - 实现（最小官方语义，不引入 ABL 解释器）：AiCommander 增 defensive
    参数——True 时 _is_activated 接触激活 latch：玩家进入 max(300px
    CONTACT_RADIUS_PX 直源 mc2_01_Pat1.abl 半径上限, 武器射程) 内才激活转
    常规 AI；未激活 propose 跳过（不下发任何指令）；射程+视线内自动交战
    （battle._auto_engage SELF 源）不受影响 = 官方「待机位火力自由、不主动
    追击」观感。main.py 交互模式 + 任务会话两处敌方指挥官注入 defensive=True；
    玩家侧指挥官（Q 托管）defensive=False 存量口径不变。
  - 钉测：test_r7_defensive_ai 7 例（远距待机/接触激活 latch/射程扩展接触
    半径/300px 兜底/玩家侧存量两例/main 接线源码 pin ×2）。
  - 门禁：ruff/mypy 绿；全量回归见 CI。
* 2026-12-24 波 R8（用户实测反馈：多选移动只走一机 + 再点「崩溃」+ 自动开火
  疑问——无头全链考证 12 轮战斗连点压力复现）：
  - R8-1 已证缺陷修复：true3d 点击视野越图边 → 世界坐标越界 → 玩家移动目标
    走出地图（机甲走出边界永不返回；stress 复现 targets 负坐标实证）→
    _issue_context_order 目标 tile 钳制地图内。
  - 考证留痕（未修，观察项）：①「只有一机移动」候选根因 = 点击落点 32px 内
    残骸 → RECOVER 单位指令劫持（仅首选中单位动）/ 2 单位 < 散开下限 3 同点
    堆叠被让路协商阻塞（存量钉定契约）/ 过热停机拒绝移动（官方语义）；
    ②「再点击崩溃」无头全链不复现异常——旧实例日志 exit 0 战败终局（名册
    全灭 → 战役终局窗口关闭）高度吻合，如复现需终端报错文本定位。
  - Q2 答复：自动开火 = M7 自动交战存量语义——FREE 姿态（缺省）机甲对射程 +
    视线内最近敌机甲自动锁定开火（origin=SELF）；F 键切 HOLD 停火；显式指定
    目标优先。
  - 钉测：test_r8_input_polish 2 例（远角外点击钳制/负坐标点击钳制）。
  - 存量测试前提修正（R7 语义波及）：test_p3_mission_pak_slice 简报会话端到端
    原依赖「敌方 AI 主动接敌」收敛——R7 待机后敌方不接敌 → 改为玩家推进到
    「敌接触半径外（载具 400px）、己方射程内（PPC 420px）」火力窗口（站位
    416px，待机敌不还手）自动交战全歼；thor-02 原地打无武器炮塔。官方语义
    「玩家主动接敌、待机位火力自由」正例钉测。
  - R7+R8 收口（42feebf/CI 51570494495 success）：全量 1853 passed 2 skipped
    + ruff/mypy 绿。
* 2026-12-24 波 R9（用户反馈：①战败/战胜不清楚——战斗详情供 debug 将来可关；
  ②战斗结束应进结算再看下一关，APP 突然结束 = BUG）：
  - R9-① 战报追踪浮层：combat_hook 事件环形队列（maxlen 6）——击毁/重创警告/
    阵亡/回收残骸 RP/摧毁对象；左上角半透明底条 CJK 渲染；V 键开关（缺省开，
    键位冲突核对 V 空闲）；键位表 R/P/M/V 行改写（22 行不变——g3_ui 钉维持）。
    H4 键位钉测同口径（c23f979 教训：KEYBOARD_REF_LINES 改动需全仓 grep 钉）。
  - R9-② 结算屏防误触（APP 突然结束根因实锤）：_show_settlement 对任意
    MOUSEBUTTONDOWN/确认键立即返回——战斗连点余波「即开即关」。修复：打开首
    SETTLEMENT_MISCONFIRM_GUARD_FRAMES=24 帧（0.4s）确认零消费（R5 简报冷却
    同口径）；QUIT 恒受理；misconfirm_guard_frames 注入口保留存量测试即时确认
    语义（0 帧）+ 守卫钉测（余波点击被丢弃超时继续）。
  - R9-③ 终局回主菜单：战役循环抽 _campaign_session（True=终局回菜单，
    False=QUIT）；外层 while True——名册全灭/同关 3 败/战役完成 → 主菜单可
    重开战役；--demo 单轮语义不变（终局即退）；QUIT 全路径收口不变。
  - 钉测：test_r9_settlement_battlelog 9 例（destroy/recover RP/重创阵亡/
    环形上限/V 开关/绘制 smoke/关闭态 no-op/源码 pin ×2）+ settlement 守卫
    新例；demo 25s 冒烟（菜单跳过 → 任务循环 → 无崩溃）。
  - R9 收口（c9fef6a + E501 修复 d6f225a/CI 51604824849 success）：全量
    1862 passed 2 skipped。教训：KEYBOARD_REF_LINES 改动需全仓 grep 钉测；
    提交前 lint 覆盖全部改动文件（含 tests——g3_ui 注释 E501 漏检实证）。
* 2026-12-24 波 R10（用户五问考证落地）：
  - Q1 官方探索范围考证：mc2_01.abl L83-84 sensorTrigger1/2 传感器触发器布尔 +
    Warrior FSM setTargetPriority CONTACT_CRITERIA_VISUAL_OR_SENSOR 半径
    125-300px——官方 = 传感器/视觉探索范围 + 分组触发器，非一并激活。R7 逐单位
    接触半径即该语义近似；分组整队激活（willRequestHelp/sensorTrigger 区域语义）
    留 R11 候选。
  - R10-① 战报分级配色（「不明显」反馈）：击毁橙/阵亡红（px- 前缀判己方）/
    重创黄/回收绿/对象灰 + 底条加深 130→160。
  - R10-② 3D HUD 补战术 minimap（「下方没有缩略图」——true3d 无底栏面板根因）：
    程序化高程分档底图 + bake_minimap 水域/森林叠加链复用 + draw_minimap_overlay
    （视野框/单位点/雷达三态/目标星标）；按 service 身份缓存；HUD 条上方左下。
  - R10-③ 速度官方直源（「速度偏快」）：单位表 MaxRunSpeed 23 m/s（mech_talon/
    bushwacker/madcat.csv）× tile 10m → 跑 73.6 px/s = 走 49 × 1.5；载具 66
    （scoutcopter 31 m/s → 跑 99）。旧机甲 96/载具 120 px/s 超官方全部上限
    （Anubis 35 = 112）。全局运动数学不变（单常量改）。
  - R10-④ 出击部署缓冲（「点击出击就已开始战斗」——官方简报后 deploy 摆位阶段）：
    简报确认 → 3s 冻结期（tick/特效/AI 挂起、倒计时 overlay、玩家可下令摆位
    ——指令即刻受理开战生效）；归零自动开战；demo 无简报不受影响。
  - 钉测：test_r10_feedback 8 例（战报双色/minimap 烘焙+smoke/速度常量+1s 位移
    /部署期冻结→自动开战全链）+ R9 钉测元组化同步。
  - S4 全量回归波及清零（速度减半 25 失败→修复 9 文件）：帧预算扩容（m1 60→150
    帧/battle_service 20→30 tick/elevation 下坡 10→20 帧）；期望值常量化重推
    （order_replay 272+7×49×DT、t65 变速下界 2×MOVE_SPEED_PX_S）；时序语义重钉
    （p4 fixture px-02 HOLD——行军放缓后 px+px-02 合火力会在南移途中击毁 ex-01
    致锁清除；p1b 高点开火改「弹丸在飞或已落地（hull 75）」二态——73.5px/s 下
    tile 进入与到达间隔 ≈ 弹丸飞行时长；w9_phase4 击发记账 (13,11)→(11,11)
    ——新时间线热惩罚临界弹/浪费弹不再出现）。yield/mech/chassis/vehicle/u7/
    道路/高程 18 例按 2.45px/帧步长换算。ruff 全仓过、mypy src 过（CI 口径）。
* 2026-12-26 波 P0（方法论门禁，方案 .trae/documents/pymc2_mac_replication_roadmap_
  20261226.md 用户裁决首批）：
  - W1 原版数值快照门禁：extract_units_baseline.py 直读 Data/Objects/*.csv 34 单位
    → tests/data/units_baseline.json 入库 + test_units_baseline 8 例（速度换算链
    49×1.5≈23×3.2=73.6 绑定、谱系钉测、篡改拦截实证 96→红）。
  - W2 公式差分 harness：extract_oracle_tables.py 三源（heat.csv 31 行全表 +
    compbas 武器主表 37 行 + Code/mech.cpp 部位命中表 12×11/BodyStateHeat/
    heatShutdown=30）→ oracle_tables.json + test_formula_oracle 20 例 + 数据自洽
    （单位武器名 ⊆ 主表名全遍历）。
  - 新发现与 8 条偏差清单（tests/data/replication_deviation_manifest.json 钉住，
    R12 收口）：热量纲 0-30/Move Mod/Fire Mod 渐进/弹药殉爆/热伤/部位命中弧向表/
    状态产热/武器双层口径——详见 docs/P0_ORACLE_FINDINGS_20261226.md。
    教训：脚本/测试改动同样过 ruff（SIM102/E501/I001 三类即时修）。
* 2026-12-27 波 P1-W3（mc2.fx 贴图渲染收尾——GAP_CLOSURE_PLAN G1/A1 剩余面）：
  - S1 考证修正：纹理 id→tga 映射链 A1 已通（pack._sprites + FXDirector
    texture_source 直连，GAP 总账 G1「待考证」前提过时）；真库 UV 实证——
    0 个 animated spec 但 UV 窗口在用（Sparks offset (0,0.5)/size (0.25,0.5)
    子窗口、Glow/Fireball 半幅）、Tube = 弹道拖尾类（PPC_Trail/AC_10_Trail/
    LRM_Trail，Rings→Gauss_trail 属 W4 弹道飞行体）。
  - W3 实现：①Card/CardCloud/Tube UV 四曲线 + animated + index 直源捕获
    （mc2_fx.py FxSpec 新五字段）②_particle UV 子窗口 subsurface 渲染 +
    缓存键 @uv 档（_uv_rect 合法性：size∈(0,1] 且全落 0-1 域——Tube 滚动
    语义整幅）③官方拖尾直源：TRAIL_EFFECT_BY_WTYPE（ENERGY→PPC_Trail/
    BALLISTIC→AC_10_Trail/MISSILE→LRM_Trail）→ 首个 UV 合法带纹理子特效
    贴图拖尾粒 + memo（程序化分色回退口径不变）。
  - 钉测：test_w3_fx_uv 13 例（解析器 roundtrip/_uv_rect 拒绝域/真库
    Sparks(0,0.5)(0.25,0.5)+Rings 3.668/1.2s 实测钉/子窗口像素级渲染/
    拖尾映射+memo/程序化回退）。uat_fx_uv 4 帧截图留痕。
  - 门禁：ruff 过、mypy src 过。教训：_uv_rect 合法性防线（FX_PPC offset
    (0,1) 越界实证）先于 subsurface 写码。
  - S4 波及修复：a2_bolt/wave3_colors 两 e2e——①贴图拖尾 16px 粒精确覆盖弹体
    4×4 官方色像素（LRM_BODY count=0）→ 贴图拖尾 spawn 弹丸后方（半径+4px，
    官方拖尾本在弹后——语义修正而非测试放宽）②a2 拖尾断言升级为「官方贴图
    拖尾在池」（程序化分色保留为无资产回退口径）。
* 2026-12-27 波 P1-W4（弹道飞行体直源——Effects.csv 武器级映射 + bolt 几何）：
  - S1 考证：Data/Objects/Effects.csv = 官方武器→fx 全映射表（78 行；列序
    weaponId/Effect/Flare/Hit/ObjectNumber/Miss/WeaponName；键名与 mc2.fx
    spec 名大小写不一致——csv 'gauss_trail' vs fx 'Gauss_trail' → 大小写
    不敏感查找）；[BoltProjectileData] 几何段直读（lrm P=50/B=15/W=1.5/V=250、
    gauss 20/5/2.5/500、ac10 30/10/2/550；ppc 无段 = beam 类）；
    weaponbolt.h:58-60 官方字段印证。
  - W4 实现：①mc2_assets.WeaponBoltParams dataclass + weapon_bolt_params()
    （ac→ac10/autocannon→ac10 定位链，四字段全数值否则 None）+
    weapon_fx_effects()（Effects.csv 78 行直读，NONE/表头过滤）②renderer
    弹体几何直源：MISSILE 尾焰长 = bulge_length×0.6（钳 6-16）、BALLISTIC
    胶囊半长 = projectile_length×0.3（钳 3-20）、宽 = bulge_width×2（钳 2-5）
    ③particles 武器级特效名：set_weapon_effects 注入 + _effect_name_for
    （trail/flare/hit/miss 列序索引）+ _spec 大小写不敏感查找；impact 事件
    payload 增 weapon 名（battle_service）④main.py 接线 asset_pack 注入分支。
  - 钉测扩：test_w3_fx_uv 13→15 例（武器级覆盖 + 缺行回退）；探针实证
    per-weapon trail texs = {'FX00','FX02','FX03'}（gauss→Gauss_trail 芯
    FX00、lrm→LRM_Flare FX02）。
  - uat：scripts/test_w4_bolt_screenshots.py → docs/assets/uat_w4/ 4 帧
    （三弹种全景目检：beam 青/胶囊贴图拖尾串/尾焰橙可辨 + 三特写）。
  - 门禁：ruff 过、mypy 89 文件 0 error（_fx_library 局部守卫修 union-attr
    2 处）、相关钉测 46 passed + 全量回归（见 CI）。
* 2026-12-27 波 P1-W5（gesture 姿态行为直源——掷骰击倒 + fall 方向 + 分级脉冲）：
  - S1 考证：mover.cpp:347-350 hitLevel {10,20} 分级（weak<10/moderate<20/
    heavy≥20）；mech.cpp:3482/3531 驾驶检定 roll(0-99) >= skill → 失败 →
    4820-4830 fall（方向：被背打→FORWARD、被正打→BACKWARD）；skill 百分刻度
    实证（Warriors/*.fit Piloting=50 普通/100 精英、gamesys.fit:778 SkillMin=30、
    SkillMax=80 成长域）；mech.cpp:7519 hit gesture 分级触发（MODERATE 才播）。
  - S2 裁决：击倒从「单发 ≥25 必倒」改官方概率制——battle 层 ShotRng 掷骰
    （存档随机序列连续口径）+ HEAVY 触发主干；官方组件受击修正表（gyro/腿/髋
    +30/+100/+10，mech.cpp:3488-3512）依赖组件毁坏态，PyMC2 无组件 inventory
    → 简化留痕（无修正项）；五档 rank→skill 映射 (30,50,70,85,100)（50/100
    为 fit 实证锚点，中间档 SkillMin-SkillMax 域内插值留痕）；renderer3d
    pitch 公式已与官方向一致（仅 2D ASE 映射表反向）。
  - W5 实现：mech.py（HIT_LEVEL_MODERATE/HEAVY + PILOTING_SKILL_BY_RANK +
    begin_knockdown 入口；register_hit 收敛为四象限+分级 pulse）；battle_service
    ._piloting_check（PilotSkill.PILOTING 消费点接通——pilot.py 预留点落地）；
    mc2_assets FALL/GETUP 方向映射修正（back→fallforward/getupfront）。
  - 钉测：test_fd_knockdown 重写（分级 pulse/掷骰边界/rank 映射锚点）+
    integration 掷骰 4 例（SequencedRng 命中+roll 序列控制；ACE 100 恒不倒/
    MODERATE 跳过掷骰）+ a3 映射钉测更新——42 passed。
  - uat：scripts/test_w5_gesture_screenshots.py → docs/assets/uat_w5/ 3 帧
    （掷骰失败倒/检定通过站姿/weak 无脉冲；行为断言硬证据——程序化回退模式
    倒地视觉幅度有限，A3 轨迹帧真资产模式命中）。
  - 门禁波及：fd_knockdown_e2e 旧语义（register_hit 直接触发击倒）→ 新口径
    register_hit+begin_knockdown 修复；ruff 过、mypy 0 error、全量回归（见 CI）。
* 2026-12-27 波 P1-W6（昼夜循环时钟 + renderer3d 光照联动）：
  - S1 考证：天气/雷暴/雪/静态昼夜天光 A5/H6/G1 已收口（WEATHER_MODES/闪电链/
    night+sunset 因数 camera.cpp 直源式）；剩余缺口 = ①light_pitch 静态（无循环
    演化）②renderer3d 全管线零昼夜/闪电消费（shader u_ambient/u_light_dir 静态
    官方标定）。官方昼夜演化参数不公开（updateDaylight 注释态 gamecam.cpp:402、
    day2NightTransitionTime 概念实证 :566）→ 同构近似裁决。
  - W6 实现：①mission_systems 昼夜循环时钟——set_day_cycle(period_s,
    start_pitch) + _tick_day_cycle 太阳弧 pitch(t)=90·(1+cos(2πt/T))/2（t=0 正午
    → T/2 午夜，平滑无尖点；None=静态存量零改动）②trigger set_day_cycle 动作
    ③renderer3d._apply_day_light 帧级派生注入——环境光缩放 (1-0.6×night)×
    (1+1.2×flash)（夜暗 60% 与 2D 天光同量级 + H6 闪电白升）+ 光向 z=sin(仰角)
    （TERRAIN_LIGHT_DIR pitch=22.5 标定同公式；掠射下限 0.05；shadow map 光向
    保持静态留痕）④GLScene.set_light_params + 7 处上传点接入（terrain grass/
    road 两 pass/water/mech/decal/decorations）。
  - 钉测：TestDayCycle 4 例（缺省关零改动/T-半全夜/T-四午夜过渡+红晕/周期校验）+
    TestDayLight 3 例（恒等守卫/夜暗 ambient+光向 z/闪电白升 2.2）+ trigger
    动作 1 例——67 passed。
  - uat：scripts/test_w6_daycycle_screenshots.py → docs/assets/uat_w6/ 3 帧
    （正午恒等/日落向掠射/午夜近黑目检——ambient 0.4 硬断言）。
  - 门禁：ruff format/check 过、mypy 89 文件 0 error、全量回归（见 CI）。
* 2026-12-27 波 P1-W7（官方屏幕位图化——跳过裁决，零代码改动）：
  - S1 盘点：roadmap W7 计划项 = 载入屏/选项屏/百科屏/splash/结算屏位图化。
    对照缺陷治理总表：C1-C4/B3 波（2026-12-22）已收口 G12-G16 全部——载入屏
    官方位图 + 进度条、选项/百科/splash/结算屏位图化与布局直源均在册。
  - S2 裁决：W7 内容已提前完成，无剩余缺口 → 如实跳过（roadmap 现状分析
    过时留痕：成文时点早于 C1-C4/B3 收口）。波推进直接进入 W8。
* 2026-12-27 波 P1-W8（全 UI 官方字体换装——d3f 适配器 + renderer 换装）：
  - S1 考证：d3f_font.py 双格式解析（D3F4/D3DF sig，Font3D.hpp 直源）波1
    已落地、load_screen 单点消费；剩余缺口 = 战斗 UI（HUD/面板）全量走系统
    字体，官方 agency fb 观感未覆盖。官方语义：CHAR_RANGE=(33,256) 单字节
    域（Font3D.hpp:71）；gos_DBCS（Font3D_DBCS_Storage.hpp m_msg 8192 缓冲）
    = 中文全消息运行时系统字体渲染（无逐字符混排）。
  - S2 裁决：OfficialFontAdapter（继承 pygame.font.Font——fallback=基类
    系统字体自身）泛化 load_screen 口径：ASCII 串走官方字形、中文串整条
    回退（gos_DBCS 语义钉死，不做混排）；档位映射 pack.official_font
    （size≤15→agencyfb14、16-18→17、≥19→20）。
  - W8 实现：①d3f_font.OfficialFontAdapter——render() 覆写（render_text
    成功走官方面、None → super().render 回退；rgb=color[:3] 着色）②
    renderer.__init__ 换装块——pack 可用时 _font(16)/_font_bold(20) 双槽
    替换为适配器（bold 状态经基类构造重置 → slot.get_bold() 检查恢复）；
    无资产包路径渲染输出零改动。
  - 钉测：TestOfficialFontAdapter 3 例（ASCII 官方宽度/CJK 整串回退/bold
    保持）——test_c5 合计 18 passed。
  - 探针/uat：真资产实证（isinstance 换装、"REQUISITION 12" 官方字形
    118px、中文回退 15px）；scripts/test_w8_font_screenshot.py →
    docs/assets/uat_w8/w8_font_swap.png 1 帧（HUD agency fb 细窄大写字形
    目检）。
  - 教训留痕：官方 d3f 无空格字形（CHAR_RANGE 33 起、code 32 空槽不入表）
    ——宽度直算须 `if c in official.glyphs` 防 KeyError。
  - 门禁：ruff format/check 过、mypy 89 文件 0 error、全量回归（见 CI）。
* 2026-12-27 波 P1-W9（Betty 全量直源 + 数字音乐 DMS 直源接线）：
  - S1 考证：①Betty——mclib/sounds.h:170-226 BETTY_0..53 枚举（MAX=54）
    × betty.rsp 行序（soundsys.cpp:829-847 playBettySample → seekPacket(id)
    packet 序 = rsp 直序；单通道占先 :831 bettySoundBite==NULL 门）；官方
    触发点全景（objective.cpp:1919/1932 目标完成/不可成、controlgui.cpp
    :381/386 部署倒计时、missionresults/mechcmd2:2162-2164 结算、promo
    四档 pilotreviewarea:1504-1520 等）。②音乐——SOUND.SND [DigitalMusic]
    NumDMS=34（st DMS{i}=music{NN} + DMSLoop{i} + DMSVolume{i} 官方值
    0.8/0.7/1.0）；主菜单 mcl_mm.fit:26 [Tunes] TuneId=27（mainmenu.cpp
    :102/:476 直源）；结算 mission.cpp:684-688 WIN/LOSE_TUNE_0=DMS8/9；
    任务曲链 mission fit `uc scenarioTuneNum`（mc2_01.fit:1620=0 实证）→
    abl playDigitalMusic(MissionStartTune) → DMS{id}。
  - S2 裁决：①Betty 池全量 54 条（key=stem），play_betty(id) 官方单通道
    占先（pygame reserved 0 号通道 get_busy 门——老 play_voice 统一走门）；
    ②事件挂接只做 PyMC2 已有对应点：objective 完成（MissionScript._update_
    objectives 状态翻转 → betty_requests 队列 → main.py drain——objective
    .cpp:1932 官方同构；CANNOT_COMP_OBJ/SECOND_OBJ_NO_COMP 无 FAILED 写入
    点不挂接留痕）、部署倒计时 30s/2min 不挂接（PyMC2 DEPLOY_FREEZE_S=3s
    ≠ 官方分钟级摆位窗口——阈值永不触发，留痕）；③音乐三 API 替换旧
    start_bgm(mc2_XX)（mc2_XX.wav 非官方 DigitalMusic 块内容——DMS 直源
    退役旧链）：start_menu_music(27 loop)/start_mission_tune(scenarioTune
    Num)/play_result_tune(win→8/lose→9)；音量 = music_volume × DMSVolume
    （soundsys.cpp:529 直源乘积）。
  - W9 实现：①audio.py——_BETTY_SAMPLES 54 stem（枚举注释对照）+ _DIGITAL_
    MUSIC 34 三元组 + MENU/WIN/LOSE/BETTY_* 常量 + play_betty/_play_betty_
    stem 占先 + _play_dms 统一出口 + 三 API；_load_voices 全量；set_volumes
    保留 DMSVolume 乘积；start_bgm 退役。②mission_script.py——ScriptEngine
    .betty_requests + _update_objectives 完成翻转 append（BETTY_OBJECTIVE_
    COMPLETE=4 本地常量，不反向依赖 presentation）。③mission_pak.py——
    scenario_tune_from_fit 正则读取（缺文件/无字段 → None）。④main.py——
    菜单进 start_menu_music + 两出口 stop_bgm（mixer 全局实例丢弃不停音）、
    任务曲 start_mission_tune(pack fit 读取缺省 0)、结算 stop_bgm +
    play_result_tune + play_voice、战斗循环 betty_requests drain。
  - 钉测：test_fc_bgm_voice 重写（DMS 三 API 6 例 + TestBettyDirectSource
    直序锚点/越界静默 4 例 + TestScenarioTuneFit 2 例）+ test_mission_script
    betty_requests 2 断言（完成入队/不可逆不重复）——43 passed。
  - 探针实证（真资产）：DMS 曲在册 34/34、Betty 在册 54/54、mc2_01
    scenarioTuneNum=0、占先门过、menu stem=music27、result stem=music08。
  - 门禁：ruff format/check 过、mypy 89 文件 0 error、全量回归（见 CI）。
* 2026-12-27 波 P1-W10（屏切换过渡 InAnim/OutAnim——跳过裁决，零代码改动）：
  - S1 盘点：roadmap W10 计划项 = InAnim/OutAnim 屏切换过渡。对照在册：
    A4 波已完成屏切换过渡——presentation/screen_transition.py（ScreenSwitch/
    ScreenTransition 状态机 + mcl_mm.fit [InAnim]/[OutAnim] 官方剪辑解析 +
    黑罩插值）+ mc2_assets.screen_transition_clips + main.py 接线
    （:526-527 注入/:1032/:1390 消费）+ tests/unit/test_a4_screen_transition.py。
  - S2 裁决：W10 内容已提前完成，无剩余缺口 → 如实跳过（同 W7 口径）。
    P1 波次（W1-W10）至此全部收口，推进 P2-W11。
* 2026-12-27 波 P2-W11（Mac 画面包——高 DPI 上屏 + 全屏切换 + 键位重映射）：
  - S1 考证：①官方 prefs 键（prefs.cpp:183-191）ResolutionX/ResolutionY/
    FullScreen 直源面；官方键位为源码固定常量（keydefinitions.h），无用户
    重绑档。②PyMC2 现状——set_mode 固定 1280×720 无 flags；键位已集中
    main.py:142-225 常量区（FIRE_MODE/AUTO_COMMAND/MOVE_KEY_DIRECTIONS
    八键 dict）；选项屏四页签骨架在册（画质页占位说明「全屏切换未开放」、
    热键页只读键位表——W11 正是收这两页的口）。
  - S2 裁决：①逻辑分辨率恒 1280×720（布局硬编码零扰动）+ pygame.SCALED
    物理上屏（Retina 2x 渲染——第一感知项）；SCALED 不支持环境（dummy/
    旧 SDL）回退普通窗口功能零损失。分辨率三档留痕（官方 ResolutionX/Y
    键存档备用、非法值钳缺省——SCALED 负责物理清晰度，不做假档位）。
    ②键位重映射收窄 6 动作（WASD 四向 + F 开火 + Q 托管——main.py 现行
    缺省直源）：箭头组固定保留（防失联）、武姿 S/M/A/D 与暂停 SPACE 官方
    固定语义不开放；BINDINGS 单例原地更新（重绑即时生效，模块级快照
    MOVE_KEY_DIRECTIONS 存量钉测兼容）；prefs "KeyBindings" 节同文件并存。
  - W11 实现：①infrastructure/keymap.py 新建——DEFAULT_BINDINGS/BINDINGS
    单例/key_name↔key_by_name 往返（字母域）/load_key_bindings 容错 merge/
    set_binding 冲突检测（arrow/invalid/占用动作名三分支——箭头检查先于
    字母域）。②prefs.py load/save_window_prefs（官方键直源 + 三档钳制）。
    ③main.py——main() 入口 load_key_bindings；set_mode SCALED|FULLSCREEN
    容错路径；Alt+Enter 全屏切换 _toggle_fullscreen（prefs 翻转落盘 +
    set_mode 重建）；战斗键消费点查表化（BINDINGS["fire_mode"/"auto_
    command"] + _move_key_directions() 每帧派生——重绑即时生效）；_run_
    options display_changed 分支（开关翻转落盘 + 重建 screen）。
    ④options_menu.py——OptionsMenuState 增 full_screen/hotkey_selected/
    rebinding/bind_message；画质页真控件（全屏开关行）；热键页六动作重绑
    列表（↑↓ 选择 + ENTER 监听 + ESC 取消 + 冲突提示）+ 官方键位表下移
    共存；handle_options_click 画质/热键页点击行直源。
  - 钉测：test_w11_keymap_window 新建 17 例（缺省锚点/往返/容错 merge/
    冲突三分支/单例即时生效/窗口键往返钳制/画质页开关/热键页四流程/SCALED
    容错回退）+ test_r1_options_click 画质页口径更新（K_RIGHT → display_
    changed 新语义）——合计 53 passed；门禁波及 main_keyboard/存量子集
    72 passed。
  - 门禁：ruff format/check 过（SIM105 三处 contextlib.suppress）、mypy
    90 文件 0 error、全量回归（见 CI）。
  - 遗留留痕：菜单循环 Alt+Enter 未挂（战斗屏 MVP）；ResolutionX/Y 档位
    消费待 P4 终审裁决（SCALED 已覆盖物理清晰度第一感知）。
* 2026-12-27 波 P2-W12（后处理管线 A2——bloom + Reinhard tone mapping + MSAA，开关化缺省关）：
  - S1 考证：GLScene moderngl 管线为 standalone 离屏 FBO 渲染 + readback 呈现
    （R3 架构）；HUD NDC quad 构造式可复用为全屏 pass；simple_framebuffer
    附件为 Renderbuffer——不可 use()/采样（moderngl 5.13 实测留痕）。
  - S2 裁决：①开关化缺省关（env PYMC2_POSTPROCESS=1 / PYMC2_MSAA=1）——
    存量渲染逐字节恒等红线；②bloom 三 pass 链：亮部提取（luma step 0.7）
    → 9-tap 高斯双向（半分辨率 ping-pong，weights [0.227027,...]）→
    Reinhard c/(1+c) 合成（RGBA8 域内近似 HDR，strength 0.35 缺省）；③
    MSAA 与 post 链互斥（moderngl 5.13 无 Framebuffer.blit——ms 纹理无
    resolve 路径，post 开启时 msaa 强制回 0 留痕，待 W14 wgpu/Metal 裁决）。
  - W12 实现：①scene3d.py——_build_scene_fbo 重构 texture 色附件 + 深度
    renderbuffer（samples>0 → MSAA texture，失败回 0）；_build_post_fbo
    （post 链中间/输出 FBO——texture 附件无深度）；_PostChain dataclass
    （三 program + 三 VAO + bloom_a/bloom_b 半分辨率 + out_fbo）；set_
    postprocess/_apply_msaa/render_post/read_pixels 分派/resize 分派；
    _color_texture 守卫（mypy union 收窄——运行时 isinstance moderngl.
    Texture）。②renderer3d.py——__post_init__ env 读取注入 set_postprocess；
    render() 粒子后插 render_post()。
  - 钉测：test_w12_postprocess 新建 10 例（缺省态恒等 0.5→128/开启建档+
    半分辨率 160×120/Reinhard 0.9→121±3 vs 关态 230±2/释放/开关重建/
    MSAA 建档或回退/零档恒等/resize 保留档位）+ t41 回归 25 passed。
  - 教训留痕：①simple_framebuffer 的 Renderbuffer 附件不可采样——post 链
    所有 FBO（含 bloom 中间缓冲）必须 texture 附件；②TYPE_CHECKING 别名
    （_moderngl）不能进运行时 isinstance——守卫内局部 import moderngl；
    ③ruff format 对三元组/循环多行有既定折行口径——手写格式需先过
    --check。
  - 门禁：ruff format/check 过、mypy 90 文件 0 error、全量回归（见 CI）。
* 2026-12-27 波 P2-W13（高帧率 B2——固定逻辑步长与渲染解耦 + 插值呈现）：
  - S1 考证：主循环三处战斗循环 `clock.tick(60)` + 实测帧时长直入
    `service.tick(dt)`——模拟步长随时钟抖动漂移（确定性/回放/锁步前提缺失）；
    存量测试 run_frame dt 传参分布（1/60×195、0.05×32、0.016×7、1/30×9 等）
    ——直接改造 run_frame 为 accumulator 会波及 ~50 处期望值（R10 期望值
    重推教训）。
  - S2 裁决：①双入口架构——run_frame(game, dt) 存量语义零扰动（一次调用 =
    一步模拟 + 一帧渲染，测试/回放确定性输入域红线）；新 run_frame_fixed
    (game, elapsed) 主循环专用（accumulator 固定 SIMULATION_DT_S=1/60 子步
    ——模拟只吃固定步长序列，实测抖动不入模拟）。②渲染插值——机甲/物影
    lerp(prev, cur, alpha)（battle_service.tick 首行 prev_mech_positions
    快照；alpha>=1/快照缺省直通恒等；经典 2D 渲染器同协议接受忽略留痕；
    弹丸/粒子插值留痕后续）。③--fps 新 CLI（缺省 0 解锁——高刷屏满速；
    --fps 60 回退口径留痕）；菜单/结算/编辑器循环保持 tick(60) 省电。④
    螺旋钳制 MAX_SIM_STEPS_PER_FRAME=6 超限残量清零。⑤帧预算基准脚本
    （真机口径不入 CI——软渲数值无意义）。
  - W13 实现：①main.py——SIMULATION_DT_S/MAX_SIM_STEPS_PER_FRAME 常量 +
    Game.tick_accum/render_alpha 字段 + run_frame 拆分（_draw_nonbattle_
    screen 四分支共用/_sim_step 模拟段收敛守卫同源/_render_battle 渲染收尾
    域——paused 拖框预览/部署期无拖框原分支直源保持）+ run_frame_fixed +
    --fps + 三处战斗循环替换。②battle_service.py——prev_mech_positions
    快照。③renderer3d.py——render(render_alpha=1.0) + _unit_render_pos
    lerp（机甲绘制/贴地高度/物影批同步插值位）。④renderer.py——2D 同协议
    参数接受忽略。⑤scripts/benchmark_frame_budget.py（p50/p95/60Hz/120Hz
    预算占比 + 解锁帧率上限口径）。
  - 钉测：test_w13_highfps 20 例（存量直调恒等三例/accumulator 子步切片/
    高频帧残量延迟补齐/螺旋钳制/_sim_step 三守卫+部署落穿开战/插值 lerp
    四例+确定性锚（固定两子步位移 == 直调 1/30 单步位移——线性守恒）/
    源码 pin 三例（run_frame_fixed×3 消费/旧锁帧退役/菜单循环不动））。
  - 门禁：ruff format/check 过、mypy 90 文件 0 error、全量回归（见 CI）。
  - 遗留留痕：弹丸/粒子插值（60Hz 逻辑步进感——高刷下可辨）；2D 渲染器
    插值（经典路径存量红线）；--fps 0 无 vsync 时 CPU 全速（SDL vsync
    控制留痕 W14）。
* 2026-12-27 波 P2-W14（Metal/wgpu 评估 spike——推迟裁决，零代码改动）：
  - S1 考证（docs/W14_METAL_WGPU_ASSESSMENT_20261227.md 全量留痕）：
    ①生态——wgpu-py 0.33.0（2026-11 活跃）+ Metal 后端 10.13+ 可用 +
    GUI canvas 无 pygame 后端；②迁移面——17 个 GLSL shader + ≈3000 行
    GL 管线代码 + 52 个测试文件 read_pixels 回归防线。
  - S2 裁决：**推迟实施**——观感收益已被 W11 SCALED/W12 后处理/W13 固定
    步长+插值覆盖（P2 三波收口）；唯一实质收益（MSAA 与 post 互斥解除，
    W12 留痕）影响面有界（MSAA 缺省关）；API 未冻结 + CI 双栈（Vulkan
    软驱）改造风险。Reopening 条件四条留痕（MSAA 观感不达/API 冻结/
    OpenGL 弃用信号/超 GL4.1 特性需求）。
* 2026-12-27 波 P3 内容深度盘点（W15-W20——五波提前收口确认 + W17 缺口收口）：
  - S1 盘点（GAP_CLOSURE_PLAN 阶段 B 对照实仓）：①W15/B1 campaign.fit
    战役树解析 ✓（infrastructure/campaign_fit.py + test_b1 13 组战役树
    取证）；②W16/B2 Operation 选择屏 ✓（presentation/operation_select.py
    + test_b2_operation_e2e）；③W18/B4 C-Bills 单货币 ✓（C_BILLS 单点
    映射——面板槽位/结算/简报/修复/雇佣五处同源）；④W19/B5 驾驶员雇佣
    市场 ✓（pilot_pool + refit.hire + test_b5_pilot_market_e2e）；⑤W20/B6
    购买屏机甲立绘 ✓（artwork 注入 + test_b6_purchase_artwork_e2e）。
    五波如实跳波（roadmap 成文时点早于 B 阶段收口——W7/W10 同口径）。
  - S1 缺口考证（W17/B3）：打捞屏 ✓（salvage_screen + MCUI_MR_Layout
    SalvageArea 前缀族）已收口；**PilotReview 驾驶员检阅屏未消费**——官方
    MissionResults.cpp:71-91 结算流双屏序（打捞 → PilotReview 同 fit），
    PilotReviewScreen.cpp:125-126 四前缀族（Static/Text/Rect/Button）+
    :138 rects[0] 列表区 + DeadPilotListItem.cpp:375-381 KIA 框。官方无
    独立「结算位图屏」——B3 结算位图化语义 = 本双屏序（裁决修正留痕）。
  - S2 裁决（W17）：①MVP 范围 = 官方布局渲染（Static 铺底 + Rect0 列表
    29,75-586,569 直源 + Button0 DONE @641,512）+ 条目双态（幸存 = 名/
    kills/rank 徽标；阵亡 = KIA 前缀深红行）+ 确认收口；②晋级（promotePilot
    /SkillTypeIcon/SkillMeter）留痕——PyMC2 无技能选择系统，rank 徽标 =
    gunnery_rank 派生展示口径；③任务数（官方 ActivePilotListItem）留痕
    ——Pilot 模型无 missions 计数；④skipPilotReview 门控 = demo 跳过
    （官方开关语义同构）。
  - W17 实现：①mc2_assets——pilot_review_layout/pilot_review_list_rect/
    pilot_review_kia_rect 三属性（_read_fit_rect 泛化）+ 缓存哨兵；②
    presentation/pilot_review.py 新建——PilotReviewEntry/PilotReviewState/
    draw_pilot_review_screen 双路径（官方铺底/程序化回退）；③main.py——
    _run_pilot_review_phase（幸存 roster 序 + 阵亡 lost_ids 取 pilot 名）
    + 战役链接线（complete_mission 后 victory 分支、refit 前——官方结算
    流时序）。
  - 钉测：test_w17_pilot_review 10 例（确认/选择/空表/双路径绘制/KIA
    分行/接线条目构建/源码 pin/真资产 Rect0+KIABox 官方位实证）。
  - uat：scripts/test_w17_pilot_review_screenshot.py → docs/assets/
    uat_w17/w17_pilot_review.png（官方金属铺底 + 四条目 + KIA 深红 +
    DONE 完成按钮目检通过）。
  - 门禁：ruff format/check 过、mypy 91 文件 0 error、全量回归（见 CI）。
* 2026-12-27 波 P4-W21（发布前终审——docs/W21_FINAL_REVIEW_20261227.md 全景）：
  - 覆盖面自证 e2e：test_w21_finale_e2e 5 例（结算流官方时序 AST 语序 pin
    ——complete_mission → 打捞 → PilotReview → 整备 + demo 门控位序；
    12 系统全消费 src 域 pin；e2e 旅程 ≥12 文件在册 + W17 接线参数面）。
  - 终审报告：21 波全景表（实现 13 + 跳波 6 + 推迟 1 + 终审）+ 性能口径
    （真机基准不入 CI 裁决）+ Mac 实测走查清单 12 项（发布签字项）+
    遗留六项如实留痕 + 发布裁决（当前 main 形态）。
  - 门禁：ruff format/check 过、mypy 91 文件 0 error、全量回归（见 CI）。
* 2026-12-27 波 R12（平衡修复——用户 Mac 实测「战役始终失败」根因考证 + 裁决 C 双修）：
  - S1 直源考证：①编制差——官方 mc2_01.fit `b PlayerPart = TRUE` ×3
    （Part1=Werewolf、Part2/3=Bushwacker，st ObjectProfile="PM207300"）vs
    PyMC2 start_campaign 2 台（火力/吸伤 -33%）；敌方 26 台（`c TeamID = 1`）
    ABL patrol1/2/3 分组分波激活 vs PyMC2 R7 逐单位接触激活；fit 每单位
    `ul SquadNum`（:116=2/:149=4/:182=5/:230=8…）未透传。②武器直源——
    compbas.csv（`EnergyWeapon PPC 3 6.67 10.00 6.00 7.00` 列序实证）。
  - 排除项：时钟频率（W13 固定 1/60 与真实时间线性对齐，模拟内容不变）、
    命中/热量表（W2 oracle 钉）——平衡无偏差；根因 = 编制 + 分波激活缺失。
  - R12-A 实现：start_campaign 三机甲名册（px-01 Werewolf=llaser 14/420/1.8、
    px-02 Bushwacker=ppc 25/420/2.0、px-03 Bushwacker=ac10 21/400/2.5——
    PPC 25 基准 × 官方 dmg 比例，冷却保持现役节奏口径留痕）；
    CHASSIS_SPRITE_NAMES 官方映射（werewolf/bushwacker，hire px-04+ 回退
    madcat）；refit_service 武器目录 + ac10 弹种键（BALLISTIC 链直通）。
  - R12-B 实现：`ul SquadNum` 全链透传（mission_fit.MissionPart.squad /
    mission_pak.FitPart.squad_num → mission_chain.EnemyUnitSpec.squad →
    main 会话注入 AiCommander.squad_map）；组级共享 latch（同 SquadNum 组内
    任一接触 → 整组激活，跨组独立；未编组单机独立 = R7 存量口径）——
    官方 ABL patrol 区域触发器分组语义近似。
  - 钉测：test_r12_balance 14 例（名册 3 台/武器数值/CHASSIS 映射/SquadNum
    双解析器透传/组级 latch/跨组独立/空表 R7 等价）；波及钉测重推 13 文件
    （映射换官方机 + 名册 2→3 + hire 编号后移 + px-01 主武器口径）；
    e2e 重推：phase4 确定性时间线按三名册新编排（px-02 ppc 接管推进位、
    px-03 原地火力自由承接敌唯一命中、px-01 西撤）逐值重钉。
  - 门禁：ruff check/format 过、mypy 91 文件 0 error、全量回归（unit 1767 +
    e2e 见 CI）。
* 2026-12-28 波 R13（用户指令「按源代码做复刻，不要想当然」——R12 差分审计
  三缺陷修正 + 架构/代码/测试想当然全面排查）：
  - S1 直源考证：①敌方型号数值——Data/Objects/*.csv 机甲档案（行键
    BaseInternalStructure/BaseArmorPoints 部位求和；werewolf 131/starslayer 195）
    + {Name}.fit 载具/步兵（部位段 CurInternalStructure/MaxArmorPoints；
    Infantry 装甲 1 点/部）+ compbas.csv 武器主表（PPC dmg 7/recycle 6.67/
    medium；列名带注释后缀须前缀匹配）——旧口径敌方 26 台全员 100 血
    mlaser 同质化 = 想当然，非官方。②分波——官方 abl mc2_01.abl:237-241
    patrol 区域触发器（进区 patrol1/2/3 同时置 True）+ fit SquadNum 每台唯一
    （8..106 无分组信息）→ R12-B 组级 latch 在真实数据退化单机（缺陷实证）。
  - 架构/测试审计（双路 Explore）：代码侧想当然点 = create_m2/m3/m4_battle
    硬编码、Vehicle 缺省 autocannon、assets_scripts/mc2_01.py _ENEMY_WEAPON、
    射程换算无钉测；测试侧 = 钉测自证式占绝对多数（仅 test_r12_balance 有
    官方依据注释）——R13-C 差分审计钉测入 CI 防复发。
  - R13-B 实现：infrastructure/official_units.py 新建——compbas 前缀匹配解析
    + 机甲 csv/载具 fit 双解析器 + 换算刻度锚点（HULL_SCALE=100/131、
    DAMAGE_SCALE=25/7、COOLDOWN_SCALE=2.5/6.67 下限 1s、RANGE_BY_LABEL
    short 300/medium 420/long 600——long 无官方数字直源按 1.43×medium
    语义近似留痕）；mission_chain._official_enemies 逐型号直源消费（缺档案
    回退旧口径留痕）；LRMC→LRMCarrier 别名（fit CSVFile 短名）。
  - R13-A 实现：mission_fit.MissionPart.world_pos 官方世界坐标直读 +
    cluster_enemy_waves 并查集单链聚类（WAVE_CLUSTER_RADIUS_UNITS=1024
    = 8 tile，与 CONTACT_RADIUS_PX 300 同量级）→ 波次号 1 起编替代 SquadNum
    透传——真实 mc2_01 实证波次 {1:8, 2:4, 3:6, 4:8}。
  - R13-C 钉测：test_r13_official_source 16 例（合成 compbas 前缀匹配/坏行/
    非武器过滤/刻度锚点/mech+fit 双解析/聚类单链传递/断链/边界 1024 严格
    小于/首遇序 + 真实资产差分：Infantry hull≤10/LRMC 600 远程/26 台 6 型号
    构成/Starslayer 中坚/波次≥2）；test_r12_balance squad→wave 语义同步。
  - 排查中三 bug 修正（探针发现）：compbas Damage 列名后缀取值失败 → 前缀
    匹配；结构键驼峰比对永不命中 → 小写常量；LRMC 短名缺档案 → 别名表。
  - 范围外留痕（排查发现不动）：Warrior Brain AI 档、ABL 胜负条件（占区/
    防守）、经济 500× 尺度、assets_scripts/mc2_01.py 增援武器硬编码。
  - 门禁：ruff format/check 过、mypy 92 文件 0 error、全量回归（见 CI）。









