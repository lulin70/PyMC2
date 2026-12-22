# 缺口弥补总方案（GAP Closure Plan）——2026-12-22

> 任务：视觉/体验欠缺 1-8 全做 + 内容深度 W1-W4 全做 + 补全剩余欠缺清单。
> 依据：官方源码/资产实证（~/.pymc2/mc2-assets，只读零入库）+ PyMC2 现状
> （V5c 波收口 commit 36c35dd，全量 1632 测试）。
> 规范：ASD-STE100；每项给直源依据与验收口径；每波独立 commit+CI success。

## §1 缺口总账（完备清单，16 项）

| # | 项 | 源 | 资产/依据在场性 | 用户感知 |
|---|---|---|---|---|
| G1 | 特效贴图渲染（Card 纹理/UV 动画/Shape 形状如 Blast_Ring 冲击环） | 欠缺1 | mc2.fx 904 spec 已解析；贴图经 MLRState 纹理 id（低 14 位）索引，id→tga 映射待考证；Textures tga 全集在场 | 每次开火 |
| G2 | 受击/起身 gesture 姿态 | 欠缺2 | ASE Hit/Getup 轨迹（F-D 留痕项）；ASE 解析器已通 | 每次受击 |
| G3 | 弹道飞行体（激光束/导弹模型/炮弹） | 欠缺3 | 按弹种 wtype 分派；mc2.fx 拖尾 spec 已解析 | 每次开火 |
| G4 | 屏切换过渡动画（InAnim/OutAnim） | 欠缺4 | mcl_mm.fit 已见 InAnim/OutAnim 块；aAnimObject.cpp 源码在场 | 每次切屏 |
| G5 | 天气光照（雪/雷暴环境光/昼夜） | 欠缺8 | weather.cpp 直源（H6 闪电链已通） | 恶劣天气关卡 |
| G6 | campaign.fit 战役树解析器 | W1 | Data/Campaign/campaign.fit 在场（未解析） | 战役结构 |
| G7 | Operation 分支选择屏 + 分支逻辑 | W2 | MCL_CM_Op1/2/3*.fit + mcl_cm_opgeneric*.fit 在场；CM_Layout 管线已通 | 战役地图 |
| G8 | 打捞屏（残骸回收玩家选择权） | W3前 | MCUI_MR_SalvageAreaEntryBox.fit 在场；官方 skipSalvageScreen 语义（LogisticsData.cpp:2645） | 每关结算 |
| G9 | 货币口径重构（C-Bills 官方单货币化） | W3后 | 结算/整备/简报三处 RP 消费端（campaign_state.py:31 C_BILLS 仅显示标签） | 全局经济 |
| G10 | 驾驶员雇佣市场 | W4 | PilotReadyScreen 语义（MissionBegin.cpp:302）；PR_Layout 管线已通 | 整备期 |
| G11 | 购买屏机甲立绘 | 新发现 | MCL_MC_*_A/B.tga 60+ 台机甲双角度立绘在场 | 购买屏 |
| G12 | 结算屏位图化 | 新发现 | MCUI_MR_Layout.fit（MissionResults.cpp:57/75 直源） | 每关结算 |
| G13 | 载入屏位图化 | 新发现 | mcl_loadingscreen.fit + Bar/BarEmpty 进度条资产（MissionBegin.cpp:357） | 每关开局 |
| G14 | 选项屏位图化 | 欠缺7部分 | mcl_options*.fit 五面板（gameplay/graphics/audio/hotkeys） | 选项 |
| G15 | 机体百科位图化 | 欠缺7部分 | mcl_en*.fit 五分类（mechs/wep/person/bldg/sub）+ 人物/历史 tga | 百科 |
| G16 | 开场 splash 官方化 | 新发现 | mcl_splashscreenintro.fit + 行星/星空 tga 序列（bik 缺→tga 序列替代） | 启动首屏 |
| G17 | 字体直源（官方字形渲染） | 欠缺6部分 | font.tga 字形图集 + Font3D/AFONT 源码（含 DBCS 双字节支持） | 全 UI 文字 |

**资产制约留痕（不可弥补）**：.bik 过场视频 0 个文件（Movies 仅 32 tga）→ G16 用 tga 序列近似；TextID 字符串表库内 0 命中 → 官方英文文案不可直源，G17 字形可用后渲染现有本地文案。

## §2 分波弥补计划（五阶段 17 波）

### 阶段 A：动态表现（感知最强，先行）

| 波 | 范围 | 直源依据 | 验收 |
|---|---|---|---|
| A1 | mc2.fx 贴图渲染：纹理 id→tga 映射考证 + MLRShape→surface 渲染 + Card UV 动画帧 | MLRState 纹理分支（MLRState.cpp:124-203）+ GameOS 纹理管理 | Generic_Hit 火球/冲击环贴图显形（uat 截图目检） |
| A2 | 弹道飞行体：激光束/导弹/炮弹按 wtype 分派 | Effects.csv 弹种映射（V4 已通）+ mc2.fx 拖尾 spec | 三弹种开火观感区分（uat） |
| A3 | 受击/起身 gesture 姿态 | ASE Hit/Getup 轨迹（warrior.cpp 语义） | 受击踉跄姿态播报（uat） |
| A4 | 屏切换过渡动画：InAnim/OutAnim 解析 + alpha 淡入淡出 | mcl_mm.fit InAnim/OutAnim 块 + aAnimObject.cpp | 菜单进出淡入淡出（uat） |
| A5 | 天气光照：雪粒子 + 雷暴环境光 + 昼夜光联动 | weather.cpp（H6 闪电链复用） | 雪关/雷暴关观感（uat） |

### 阶段 B：内容深度（玩法补全）

| 波 | 范围 | 直源依据 | 验收 |
|---|---|---|---|
| B1 | campaign.fit 战役树解析器 + 结构考证 | campaign.fit + LogisticsMissionInfo.cpp | 官方战役树数据直读（打印取证） |
| B2 | Operation 选择屏 + 分支逻辑 | CM_Op*.fit + MissionSelectionScreen.cpp:141-259 | 玩家选作战线起跑（uat+e2e） |
| B3 | 结算屏位图化 + 打捞屏（回收选择权） | MCUI_MR_Layout.fit + SalvageAreaEntryBox.fit + MissionResults.cpp | 打捞交互可见（uat+e2e） |
| B4 | 货币口径重构：C-Bills 官方单货币化 | 官方经济语义（salvage→C-Bills→修/买/雇） | 三消费端口径统一（全量回归） |
| B5 | 驾驶员雇佣市场 | PilotReadyScreen.cpp + PR_Layout | 雇佣交互（uat+e2e） |
| B6 | 购买屏机甲立绘 | MCL_MC_*_A/B.tga | 立绘显形（uat） |

### 阶段 C：UI 位图收尾（低频屏）

| 波 | 范围 | 直源依据 |
|---|---|---|
| C1 | 载入屏位图化 | mcl_loadingscreen.fit + Bar 资产 |
| C2 | 选项屏位图化 | mcl_options*.fit 五面板 |
| C3 | 机体百科位图化 | mcl_en*.fit + 人物/历史 tga |
| C4 | 开场 splash 官方化 | splashscreenintro.fit + 行星/星空 tga |
| C5 | 字体直源（font.tga 字形图集渲染，全 UI 换装） | Font3D/AFONT.cpp（DBCS 支持——中文字形可用性为波内裁决项） |

### 阶段 D：终审打磨

| 波 | 范围 |
|---|---|
| D1 | 全流程模拟真实用户 e2e（战役三线打通+全屏位图走查+性能基准）+ 评估报告终版 |

## §3 排序原则与依赖

1. **A 先行**：特效/弹道每次开火可见，单位工作量观感收益最大。
2. **B1→B2 强依赖**（先解析后选择屏）；B3/B4 相邻（打捞屏展示口径随货币重构定）；B5/B6 独立可穿插。
3. **C 各波独立**，可随时插入；C5 字体影响全 UI 文字渲染，放阶段末集中验收。
4. D 终审在全部波后（模拟真实用户全流程 = 用户规则 3 的 e2e 发布前口径）。

## §4 统一验收口径（每波）

DevSquad 五步工作流：S1 官方直源考证（文件:行号留痕）→ S2 裁决（范围+回退口径）→
S3 实现 → S4 四门禁（ruff format/check、mypy、全量 `.venv/bin/python -m pytest`）+
uat 截图目检 + e2e 旅程 → S5 commit+push+CI success。全程：官方资产零入库（只读）、
无资产逐字节回退、incidental 截图还原（排除当波 uat 目录）。

## §5 范围外（裁决留痕）

- 多人模式（mcl_mp_* 全套资产）：超单机复刻范围，不做。
- .bik 视频直播：资产缺，G16 tga 序列近似替代。
- 性能优化/main.py 拆分：工程债非玩家体验项，用户已明确不优先（本方案不动；D1 顺带跑性能基准仅取证不优化）。

## 变更记录

* 2026-12-22 初版：欠缺 1-8 + W1-W4 合并盘点，新增 G11-G17 七项；五阶段 17 波排程。
* 2026-12-22 A1 收口：G1 贴图渲染落地——纹理名/AlphaMode/scale 尺寸三直源
  （MLRState 纹理分支 MString + AlphaMode 位域 >>14（MLRState.hpp:73-75/115-121：
  火系 FX01/FX02 OneOne 加色、烟尘 FX00 AlphaInvAlpha）+ CardCloud 四角
  scale×halfX/halfY（CardCloud.cpp:565-596）×SpinningCloud pScale（:578）→
  全高 2×halfHeight×pScale×0.6 标定）；UV 滚动留痕（FX00 四象限亮度均匀，
  静态整贴图裁决）；lead 贴图子特效优先（AC_10_Hit 实证）；e2e uat_a1 截图目检通过。
* 2026-12-22 A2 收口：G3 弹道飞行体落地——官方 WeaponBolt 三形态语义直源
  （weaponbolt.h:53-84：ENERGY beam=isBeam/beamDuration/beamWiggle 双层线束+
  正弦横摆；BALLISTIC=projLength/bulgeWidth 前亮后暗拉长弹体；MISSILE=弹体+
  反向尾焰三角）；Effects.csv trail/flare 列语义 → 拖尾按弹种分色 + fire 事件
  枪口焰（battle_service 载荷加 wtype）；**V4 隐性缺陷修复**：impact 载荷 wtype
  为 enum .value 小写而映射键大写——真实对局从未命中直源 hit 特效，查表侧
  归一化 .upper()。bolt .obj（LASER.FIT 等）RGB 未解析留痕（程序化色系口径）；
  e2e uat_a2 三弹种开火目检通过。
* 2026-12-22 A3 收口：G2 受击/起身 gesture 落地——官方 gesture 全表直源
  （mech.h:97-122：WALK_HIT_B/F、WALK_FALL_B/F、GETUP、FALLEN_F/B）+ 资产命名
  实证（MadcatHitFront/Back/Left/Right、FallForward/Backward、GetUpFront/Back.ase
  均 8×20 CONTROL 轨迹组）；T-C1 fall 管线泛化为 gesture 管线（suffix 参数化 +
  独立 stem 预算 ASE_GESTURE_MAX_STEMS=8）；register_hit hit_dir 四象限 →
  Hit/Fall/GetUp 轨迹选向映射（FallBackward/GetUpBack 随 hit_dir 接通）；
  2D 主战管线三态分支（轻击踉跄/击倒倒地/起身帧），无资产逐字节回退站姿；
  3D 管线程序化脉冲留痕不动；e2e uat_a3 四态截图目检通过。
* 2026-12-22 A3 波 CI 修复：H6 闪电电平钳制上限 256→255——官方 RandomNumber(192)
  是整数 0..191（64+191=255），flicker 升路径旧钳制 256 在 CI Python 3.12 浮点
  顺序下越过断言面（255.32 实证）；LIGHTENING_LEVEL_MAX 统一钳制（61f7d1d，
  CI run 50976827657 success）。
* 2026-12-22 A4 收口：G4 屏切换过渡动画落地——官方三直源（aanim.cpp:68-139 init
  键序 AnimationTimeStamps/Time/Pos/Color/Scale + :189-260 getXDelta/getYDelta
  区间线性插值与末帧保持 + mainmenu.cpp:162-176/254/479-481 切屏时序/按钮按下
  endAnim.begin/isDone 才切屏 + :744-785 黑罩 interpolateColor 0x00→0x7f→0x00）；
  mcl_mm.fit [InAnim]（6 帧 0.66s 衰减回弹滑入 Pos0Y=-550）/[OutAnim]（2 帧 0.3s
  上滑出）直读；fit 段解析器扩 f 浮点键；ScreenTransition 状态机（out 收口单次
  交付切屏载荷 + take_switch）；main.py 五切换点统一 _request_screen 入口 +
  过渡期输入屏蔽（官方 isAnimating 语义）+ _finish_frame 收尾（平移/黑罩/flip）；
  无资产 → 过渡禁用直切（逐字节回退红线）；e2e uat_a4 三截图目检通过
  （out 中帧战场屏上滑渐暗 / in 中帧 Lab 屏滑入露黑 / settled 归位）。
* 2026-12-22 A5 收口：G5 天气光照落地——官方三直源（weather.cpp:192-255 雨量趋势
  掷骰 + :257-278 rainLightLevel 官方速率 0.01/s 缓动与 weatherNightFactor=
  rainLightLevel/4 夜因数 + :285 闪概率 BASE_LIGHTENING_CHANCE×rainLevel 官方式
  （MVP 固定 0.5 退役）+ :294-309 雷声 THUNDER1-4 四档分级（档号非单调直源保序）
  + camera.cpp:78-79/1188-1197 nightFactor 仰角线性（>25° 昼/<10° 夜）+ :1209-1215
  日落 <35° 红晕 + :279-289 日落/夜色缺省 RGB）；雪=官方无雪系统实证——程序化
  近似留痕（snow 档 2.0 弱暗 + 白点粒子）；set_light_pitch + night_factor/
  sunset_factor 属性；trigger 动作 set_light；audio thunder 四档合成样本；
  renderer 天光层（夜色/红晕/雨暗官方式/雪花）；e2e uat_a5 三截图目检通过
  （雪关白点弱暗 / 雷暴白闪雨丝 / 黄昏红晕夜色）。
* 2026-12-22 B1 收口：G6 campaign.fit 官方战役树解析器落地——官方直源
  （LogisticsMissionInfo.cpp:77-261 init 缺省链：ABLScript="NONE"/OperationFile=
  "mcl_cm_opplayer.fit"/PurchaseFile="purchase_All"/PlayLogistics·Salvage·
  PilotPromotion·Purchasing=true/PlaySelection=false/Video 组级必有（:152 Assert）
  + :785-868 setMissionComplete 官方进组规则（完成数≥NumberToComplete 且全
  Mandatory 完成 → stage++，否则解 Hidden + VideoOverride 覆盖组视频）+
  :263-340 readMissionInfo（DropWeightLimit 缺省 300、八 EnabledDefault、TextID
  缺字符串表 → MissionName 回退 FileName 留痕））；campaign_fit.py 新增
  CampaignDef/GroupDef/MissionDef/MissionSettingsInfo 冻结 dataclass +
  parse_campaign_fit（缺段 continue 同官方）+ read_mission_settings +
  load_campaign_tree；mc2_assets fit 解析器扩 b 布尔前缀（TRUE/1 → bool）+
  FitValue 类型别名统一签名 + campaign_tree 缓存 property（TYPE_CHECKING+
  延迟 import 防循环）；真资产实证：13 组/24 任务/CBills=80000/首关
  play_logistics=False/四分支组 [5,7,8,10]（CHOICE_1..4）打印取证；无资产 →
  campaign_tree None → demo 单指针原路径（逐字节回退红线）。
* 2026-12-22 B2 收口：G7 Operation 选择屏 + 分支逻辑落地——官方双直源
  （LogisticsMissionInfo.cpp:785-868 setMissionComplete 纯函数重实现：完成数
  ≥NumberToComplete 且未完成全非 Mandatory → 进组 currentMission=0 / 达标但
  Mandatory 未完 → 全组 hidden=0 + Hidden 视频覆盖组视频 + 续
  nextAvailableMission（不感知 Hidden 同官方）/ 不足 → 续关；:786-789 终局
  早退 + MissionSelectionScreen.cpp:236-310 按钮 MSG_FIRST_MISSION+i 语义）；
  CampaignState 扩 group_index/completed_missions（旧档缺键零迁移，树模式
  mission_index=组内下标）；MissionChain 双口径（tree=None demo 逐字节不变 /
  树模式程序化内容循环——官方任务 .fit 战斗回放超范围留痕）；Operation 选择屏
  官方合成口径（MCL_CM_Layout 底图 + 组 OperationFile.fit 覆盖层 +
  Button{i} 地图标记序号 + CMRect3 官方列表区完整标题——标记小防文字溢出）+
  程序化回退面板；Data/Art fit 大小写不敏感索引（mac 宽容/CI Linux 严格双端
  一致）+ mission_display_name（[MissionSettings] MissionName → FileName 回退）；
  战败重试不重进选择屏（failed_mission_id 指针）；e2e uat_b2 双截图目检通过
  （官方合成屏：行星标记 1/2/3 + 列表三线 / 程序化回退面板）；真资产实证：
  组 5（CHOICE_1）4 任务 NumberToComplete=2 初始 1 Hidden → 3 线可选。
* 2026-12-22 B3 收口：G8 结算/打捞屏落地——官方直源（SalvageMechArea.cpp
  :129-207 SalvageMechScreen::init（SalvageArea 前缀族 + Rect3 列表区
  salvageListBox + CBills 读数差额跟踪）+ :217-235 handleMessage（按钮 101=
  DONE → 下一屏）+ MissionResults.cpp:41-105 双屏门控（skipSalvageScreen →
  SalvageMechScreen@MCUI_MR_Layout.fit、skipPilotReview 序贯））；salvage_
  service.collect 扩 selected 勾选过滤（None=全收存量口径逐字节；空集=全弃）
  + MissionChain.complete_mission salvage_selected 透传（D7 单一入口保持）；
  salvage_screen.py 双路径（MCUI_MR_Layout 位图铺底 + Rect3 列表行勾选 +
  CBills 读数 @Rect14 官方位（右移避图标件）+ SalvageAreaButton0「完成」叠加
  / 程序化面板回退）；资格规则映射留痕（官方 disabled 未摧毁非 2 级移动 →
  本引擎已摧毁敌方残骸）；main.py 胜利+资产+非重试 → 打捞屏接管（树模式任务
  PlaySalvage=False 官方门控跳过；demo/无资产/战败自动全收回退红线）；
  e2e uat_b3 双截图目检通过（官方勾选态：残骸甲 [x] +29 / C-Bills 129(+29)
  / 完成钮显形 / 程序化面板）。
* 2026-12-22 B4 收口：G9 C-Bills 单货币化审计落地——官方直源（LogisticsData.cpp
  单账本 CBills：:1328 任务奖励 addCBills(ResourcePoints) / :457-462
  purchaseMech 余额门槛 / :503 sellMech 入账 / NOT_ENOUGH_RESOURCE_POINTS
  拒绝反馈）；PyMC2 口径审计：存储键 requisition_points 单账本（旧档零迁移）
  已是官方单货币语义——本波收口三消费端展示层 RP→C_BILLS 单点（整备壳机库
  修理行/购买行/页脚 + main 整备 print + renderer3d 3D HUD）+ 官方拒绝反馈
  文案（购买屏「C-Bills 不足（需 40）」可推进不阻塞）；单账本全链审计测试
  （打捞+奖励入账 → 修理/购买消费/余额不足三端口径拒绝零副作用 + 展示行
  RP 命名清零断言）；既有 U22 展示单点钉 + 全量回归确认。
* 2026-12-22 B5 收口：G10 驾驶员雇佣市场（池指派）落地——官方直源
  （PilotReadyScreen.cpp:22-24 PR_MSG_ADD=62/REMOVE=63 + :546-551
  addSelectedPilot/removeSelectedPilot 指派/撤编免费 + :285 LogisticsData::
  newPilotsAvailable 战后池补充 + mcl_gn_deploymentteams.fit 图标/
  mcl_pr_availablepilotentry.fit 条目框）；CampaignState 扩 pilot_pool
  （{"name","rank"} 条目，旧档缺键零迁移）；RefitService 扩
  replenish_pilots（战后 +1 程序化呼号轮转/军衔 rookie-veteran 档）+
  assign_pilot_from_pool（弹池指派，被替换驾驶员回池——人员不丢失）+
  unassign_pilot（撤编回池）；整备壳驾驶员阶段交互化（_pilot_stage_rows
  候选/在册行 + 行光标 ↑↓/点击 + ENTER 指派·撤编 + PLAY 收口原语义；
  MCL_PR_Layout 底图沿用 + 行高亮）；指派目标 MVP = 首台存活名册机甲
  （官方图标选中语义留后续）；无池无册 → 通用推进原语义（回退红线）；
  e2e uat_b5 双截图目检通过（官方撤编态：候选 Falcon/old-hand/Havoc +
  官方驾驶员头像件 + 在册 px-01 空驾 + 跳过/完成钮；程序化回退面板）。
* 2026-12-22 B6 收口：G11 购买屏机甲立绘落地——官方直源
  （MechLabScreen.cpp:289-311 立绘键 = 变体 FileName stem →
  Data/Art/MCL_MC_{stem}_{A,B}.tga，CharLower 归一；A=待机 statics 50、
  B=第二姿态 statics 51-53；资产实测 256×256 RGBA 四机齐备）；mc2_assets
  扩 mech_artwork(chassis_kind)（候选链复用 _sprite_name_candidates：
  px-01→madcat / ex→urbanmech / hire 产出 px-NN 剥编号回退 px→madcat；
  仅精确匹配不走包含链防误命中 Selection/组件图；独立 _artwork_cache）；
  整备壳购买阶段画布右侧 (500,110) blit A 姿态（_draw 闭包提为模块级
  _draw_refit_stage——e2e 截图消费点）；artwork=None → 现状逐字节不变
  （回退红线）；e2e uat_b6 截图目检通过（官方 MadCat A 线稿立绘落屏
  商品区，行文本/角按钮无遮挡）。
* 2026-12-22 C1 收口：G12 载入屏位图化落地——官方直源
  （LoadScreen.cpp:116-123 mcl_loadingscreen.fit 入口 + :344-346
  LogisticsScreen::init(file,...,"AnimObject") 前缀族 + :486-566
  ProgressTimer 按 loadProgress% 横向裁切合成；fit 实证：AnimObject0..17
  statics 四边条带拼底 800×600（门合拢初帧）+ AnimObject18 文本槽
  (249,171)「LOADING... NN%」+ [LoadingBar] (251,203) 297×32 前景
  MCL_LoadingScreen_014/底图 _013 双 TGA；AnimObject17 官方脏数据
  VHeight=48d 容错跳过）；mc2_assets 扩 loading_screen_layout
  （AnimObject 前缀泛化，复用 _fit_button_layout 共享管线）+
  loading_bar（LoadingBarParts dataclass：dest/size/fill/back + _art_tga_surface
  索引兜底 helper）；draw_load_screen 位图双路径（官方件齐 → 铺底 +
  LOADING% 文本槽 + 双 TGA 裁切进度条；任一缺失 → _draw_load_screen_procedural
  现状逐字节不变——回退红线）；main._run_load_screen 接 asset_pack 注入
  （画布 800×600 居中 240,60 与整备壳同源）；门滑入/滑出动画挂起留痕
  （静态初帧口径）；单测合成 fit fixture + e2e uat_c1 双进度截图目检通过
  （35%/80% 官方舱门底图 + 蓝条裁切 + 任务名叠加）。
* 2026-12-22 C2 收口：G13 选项屏位图化落地——官方直源
  （OptionsScreenWrapper.cpp:36 mcl_options.fit 入口 + OptionsArea.cpp:115
  LogisticsScreen::init Static/Text/Rect/Button 前缀族；fit 实证：
  Static0..38 机框铺底 + Button0..3 四页签 @95/247/399/550,132 +
  Button4 cancel @144,525 / Button5 accept @481,525 176×40；按钮 tga
  无内嵌文字——官方 TextID 字体渲染语义）；mc2_assets 扩 options_layout
  （默认前缀泛化，复用共享管线）；draw_options_menu 位图双路径（官方
  件齐 → 铺底 + 页签/取消/确定文案中心叠加 + 音量控件入页签内容区；
  layout 缺失 → _draw_options_procedural 现状逐字节不变——回退红线）；
  main._run_main_menu/_run_options 接 options_layout 注入（画布 800×600
  居中 240,60）；单测合成 fit fixture + e2e uat_c2 截图目检通过（官方
  机框 + 四页签文案 + Music/Betty 音量条 70%/40% + 取消/确定）。
* 2026-12-22 C3 收口：G14 百科位图化落地——官方直源（Mechlopedia.cpp:55
  mcl_en.fit 入口 + :67 listBox.init(rects[0])——fit 注释「subheading
  list box」实证；fit 实证：Static0..34 机框 + 6 官方分类图标框（机甲/
  建筑/武器/兵种/驾驶员/装备）+ Button0..7 + Rect0 列表区 (25,268)
  240×243）；mc2_assets 扩 mechlopedia_layout（默认前缀泛化）+
  mechlopedia_list_rect（Rect0 直源 lazy 哨兵）；draw_mechlopedia 位图
  双路径（官方件齐 → 铺底 + 名册叠进 Rect0 + 体卡叠加内容区；任一缺失
  → _draw_mechlopedia_procedural 现状逐字节不变——回退红线）；Game 字段
  mechlopedia_layout/mechlopedia_list_rect 注入（create_game + P 键绘制
  路由传参；画布 800×600 居中 240,60）；mcl_en_mechs.fit 机甲详情子屏
  挂起留痕（MVP 主屏口径）；单测合成 fit fixture + e2e uat_c3 截图目检
  通过（官方底图 + 分类图标 + 名册/体卡叠加）。
* 2026-12-22 C4 收口：G15 开场 splash 位图化落地——官方直源
  （MainMenu.cpp:56 SplashIntro::init → mcl_splashscreenintro.fit；fit
  实证：AnimObject0 黑幕 rectfade + AnimObject1 logo 件「// logo」=
  mcl_splashscreenintro_1.tga @0,0 256×256 logofade0 + AnimObject2 白闪
  rect2fade）；官方 fit 脏数据容错（AnimObject1 两次「l XLocation = 0」
  无 YLocation 键——按官方意图 (0,0) 互兑兜底）；mc2_assets 扩
  splash_logo（SplashLogoParts dataclass：dest/size/logo）；draw_intro_screen
  位图双路径（logo 件齐 → 黑幕 + logo 静态初帧 + 标题卡/叙事行叠加；
  logo 缺失 → _draw_intro_procedural 现状逐字节不变——回退红线）；
  main._run_intro 接 splash_logo 注入（_run_main_menu 传参；画布 800×600
  居中 240,60）；淡入淡出动画挂起留痕（静态初帧口径）；单测合成 fit
  fixture + e2e uat_c4 截图目检通过（官方 V 形 logo + 金色标题 +
  叙事行叠加）。
* 2026-12-22 C5 收口：官方字体直源落地——官方直源（Font3D.hpp:35-50
  D3DFontData1 pack(1) 布局实证：sig "D3F4" + szFaceName[64] + iSize（GDI
  负高 -23）+ bItalic + iWeight 700 + iTextureCount 1 + dwFontHeight 28 =
  85 字节头 + bTexture/bX/bY/bW/cA/cC 各 256 字节字形表；尾部内嵌纹理
  128×128×4=65536 BGRA 自包含；资产实证 AgencyFB20/agencyfb17.d3f 总长
  67161 = 1621 头表 + 4(dwSize) + 65536，dwSize 实测 256 ≠ 65536 语义未定
  ——纹理定位从文件尾反推，不依赖 dwSize）；28 个官方 .d3f 位于
  Assets/Graphics（Data/ 扫描根之外，pack 独立路径可达）；d3f_font.py
  新建（parse_d3f 签名/尺寸/表越界容错 → None 回退 + D3FGlyph/D3FFont +
  render_text ASCII 字形组装，非 ASCII 跳过——CJK 走系统 TTF，gos_DBCS
  运行时系统字体语义一致）；mc2_assets 扩 official_font(size) 档位映射
  （≤15→14 / 16-18→17 / ≥19→20，fit Font=27781「agency fb 17」注释直源）
  + _d3f_fonts 缓存；draw_load_screen 接 official_font 参数（LOADING%
  文案官方字形落 AnimObject18 @249,171 槽位，None 回退系统字体）；UI
  全量官方字形切换挂起留痕（D1 评估口径）；单测合成 d3f fixture（含
  dwSize=256 官方实测口径钉死）+ e2e uat_c5 截图目检通过（官方舱门底图
  + 官方字形 LOADING... 40% + 蓝条纹进度条）。
* 2026-12-22 D1 收口（终审）：全流程模拟真实用户 e2e + 性能基准 + 评估终版
  落地——三线打通全旅程实证（真战役树组 5 CHOICE_1：3 可见线逐一「选线 →
  start_mission 真实起跑 → 全敌歼灭 → complete_mission 结算」→ 第 2 线结算
  达标（NumberToComplete=2）触发 Hidden（mc2_09 mandatory）解锁（官方
  :840-855 分支）→ 第 4 线补完 → 进组 6 + has_next——available 每轮排除
  已完成线语义实证）；全屏位图走查九屏真资产截图 uat_d1 目检通过（主菜单/
  任务选择/作战线选择/选项/百科/载入（官方字体）/开场 splash/打捞/战场
  HUD——官方布局在场全走位图路径）；性能基准取证（§5 仅取证不优化）：
  run_frame 满载战局（6 机甲 top 投影）均值 7.12 ms/帧（120 帧实测）≈140
  FPS——60 FPS 目标余量 14×，CI 护栏 <100ms/帧；评估终版结论：17 波
  （A1-A5/B1-B6/C1-C5/D1）全部收口，总方案全部验证完成。
