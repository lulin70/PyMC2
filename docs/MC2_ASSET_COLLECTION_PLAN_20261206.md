# MC2 官方资产收集计划：D3 资产级视觉消除（T-C 波前置）

日期：2026-12-06 ｜ 上游：[TECH_DEBT_PLAN_20261206.md](TECH_DEBT_PLAN_20261206.md) D3 挂起项 → 本计划解除
资产源：**videogamepreservation/mechcommander2**（GitHub，微软 2011 官方开源的 MC2 完整 Data 树；本地 `~/.pymc2/mc2-assets` 已为 blob:none 部分克隆，origin 就位）

## 1. D3 资产级缺失清单（对照本地 49 文件子集 × 远程全树取证）

| D3 项 | 缺失内容 | 远程资产位置 | 可得性 | 接线波次 |
|---|---|---|---|---|
| **Fall/Hit 机甲动画** | 全机甲族前倒/后倒/损伤变体动画（W9 程序化 90° 倾倒的官方替代） | `Data/TGL/*Fall*.ase` 等 333 个（Anubis/Atlas/Zeus/… 全族 + Dam/DamL1 变体） | ✅ | T-C1 |
| **16 朝向/走跑待机精灵** | 各机甲族 Walk/Run/Stand/WKtoRN 状态机动画（W5 相位烘焙的官方帧源） | `Data/TGL/*.ase` 全集 2947 个 | ✅ | T-C2 |
| **弹坑/烧灼/爆炸贴图** | crater/scorch/burn/explo 系（W9 径向色阶渐变的官方替代） | crater/scorch/burn/explo 匹配 94 个（Data/TGL + Textures） | ✅ | T-C3 |
| **移动光标/标记** | 原版目标点光标族（T-B 程序化角框的官方替代） | cursor/marker 匹配 52 个 | ✅ | T-C4 |
| **官方音效（2026-12-08 用户裁定纳入）** | W7 程序化合成音效的官方替代（gap 2.26 音频） | `Data/Sound` 1770 个 wav（sfx_* 命名规整，pygame 直读） | ✅ | T-C5 |
| **水面动画帧** | —— **认知修正（2026-12-06）**：原版水面 = Textures 单帧 + 引擎程序化滚动/着色，与 W9 实现机制同源，**非缺口**；Water_Ocean/Lake/Desert/Stormy 单帧池已入库 | `Data/Textures/Defaults/Water_*.tga`（已在本地） | 已对齐 | 无 |
| 残骸贴图 | A_MechDam.tga 已入库（W9 已消费） | — | 已对齐 | 无 |

## 2. 收集执行（分范围 sparse-checkout，防大爆炸下载）

- **体积估算（2026-12-06 取证）**：本地 Madcat 全族实测 ase 均值 ~150KB（臂部 19KB/Walk 194KB/Idle 256KB）、128 贴图 48KB；TGL 构成 = ase 2947 + tga 1114（全在 128/ 子目录）+ 其它 3577。**全 TGL ≈ 450-550MB**；Effects 0.9MB。
- **全量拉取决策（2026-12-06，用户裁定）**：全量 Data 树 <1GB，可全拉——原批 A1/A2 白名单分批方案取消，改为 sparse-checkout 解除后一次性 blob 全量拉取；SSL 不稳则失败重试上限 3 次。
- 拉取后本地清单落 inventory 留痕（本计划 §4 执行记录回写；T-C2 出场族白名单仍按需接线，防渲染膨胀——拉取全量 ≠ 接线全量）
- 官方资产零入库 PyMC2 仓库（沿用 W9 硬约束）：仅落 `~/.pymc2/mc2-assets`，PyMC2 经 default_pack_root 消费

## 3. 接线任务清单（T-C 波，批 A1 落地后逐项立项）

> 统一口径：官方资产优先、程序化回退保底（资产缺失不崩溃）；零入库仓库（default_pack_root 消费）；四门禁 + 视觉三件套（程序断言 + 逐张像素目检 + top/iso 双投影覆盖）为每项 DOD。

### T-C1 Fall/Hit 官方动画（1.5-2 天）
- **范围**：333 个 `*Fall*.ase`（Anubis/Atlas/Zeus 全族 + Dam/DamL1 变体）解析入库 → 替换 W9 程序化 90° 倾倒。
- **落点**：`infrastructure/mc2_assets.py`（fall 动画池加载）+ `ase_parser`（扩 Fall/Hit 轨道——现仅覆盖走相位子集）+ `renderer._draw_fall_unit`（官方帧优先 → 程序化回退）。
- **步骤**：① ase Fall 轨道解析 PoC（单机甲 Madcat）→ ② 帧池加载 + 三级缓存（walk 先例）→ ③ 渲染分支接线 → ④ 测试。
- **DOD**：击毁倾倒播官方帧（≥2 可辨倾倒相位）；资产缺失回退程序化倾倒（现行为恒等）；Fall 时序 ≥1s 不破（W9 U26）；iso/top 双投影截图目检。

### T-C2 朝向/走跑待机精灵（2-3 天，依赖批 A2）
- **范围**：战役出场机甲族白名单（Madcat/Anubis/Atlas/Zeus/… 出场表）全动画 ase（Walk/Run/Stand/WKtoRN，~5MB/族 × 10 族）→ W5 相位烘焙管线的官方帧源。
- **落点**：`mc2_assets`（16 桶朝向帧池，stem 缓存扩容）+ `presentation/mesh_render`（相位烘焙切换官方帧路径）+ `renderer` 移动/待机分支。
- **步骤**：① 出场族白名单确认（战役 fit 对象表）→ ② 批 A2 拉取 → ③ 16 桶帧烘焙适配（27 轨迹块解析已有）→ ④ 性能复核。
- **DOD**：白名单机甲 16 朝向官方帧渲染（16 桶均匀不破，U24）；非白名单机甲回退程序化（现行为恒等）；40 单位 ≤33ms 不破（I7）；W5 静止恒等回归钉零扰动。

### T-C3 弹坑/烧灼贴图（0.5-1 天）
- **范围**：crater/scorch/burn/explo 匹配 94 个筛选贴图子集 → 替换 W9 径向色阶渐变。
- **落点**：`mc2_assets`（crater 贴图池）+ `renderer._apply_crater_overlays`（贴图半透明叠加优先 → 渐变回退）。
- **步骤**：① 94 文件筛选（形态/尺寸适配 32px tile）→ ② _load_surface 半透明加载 → ③ 叠加接线 → ④ 存档往返断言。
- **DOD**：crater 渐变观感官方化（贴图命中路径）；缺失回退现渐变（恒等）；crater_tiles 存读往返不破（I8/E5）；crater 同帧一致不变量（occupancy tick 尾重算）零扰动。

### T-C4 移动光标官方帧（0.5 天）
- **范围**：cursor/marker 52 个筛选目标点光标帧 → 替换 T-B 程序化角框+箭头。
- **落点**：`mc2_assets`（cursor 帧池）+ `renderer._draw_move_marker`（官方帧优先 → 角框回退）。
- **步骤**：① 52 文件筛选（目标点语义帧）→ ② iso 透视缩放适配（_unit_depth_scale 同源）→ ③ 接线 → ④ 断言。
- **DOD**：官方光标帧渲染（top 恒基准/iso 近大远小不破，T-B 两断言口径随帧宽修订留痕）；缺失回退角框（恒等）；tb_d1 截图重生成目检。

### T-C5 官方音效接线（1-2 天，2026-12-08 用户裁定纳入）
- **范围**：`Data/Sound` 1770 个 wav（sfx_ac20_fire/sfx_mechhit/sfx_alarm 等事件命名）→ 替换 W7 程序化合成音效（gap 2.26）。
- **落点**：`mc2_assets`（音效池加载 + pygame mixer 缓存）+ W7 音频触发点（事件 → sfx 映射表：开火/命中/击毁/告警等）。
- **步骤**：① sfx 文件名 → 事件映射表梳理（对齐 W7 触发点清单）→ ② 音效池加载 → ③ 事件接线（官方优先/合成回退）→ ④ 测试。
- **DOD**：主要事件播官方音效（映射表文档留痕）；缺失回退程序化合成（恒等）；SDL dummy/无音频设备环境静默降级不炸；音量/并发口径与 W7 一致。

### 排序与依赖
全量资产已就位（§4）→ **T-C1 → T-C3 → T-C4 → T-C5** 串行推进（每项独立验收，DevSquad 压缩模板）→ 全部完成后做**资产级视觉/音频全面验收波**（三件套 + 全投影 + 用户人工对照终审）。合计 ≈ 4-6 天。

## 4. 执行记录

- 2026-12-06：全树取证完成（fetch origin --depth=1 成功；Data/ 全目录树可列）；TGL/Effects 体积估算与批 A1 拉取进行中。
- **2026-12-07~08 全量收割完成（17664/17664 零缺失，1.6G）**。通道故障链与解法（留痕）：
  1. HTTPS 直连 github.com 被选择性干扰（TCP 通/TLS 后 Empty reply）→ 慢速硬扛仅收割 ~55%；
  2. codeload 整仓 zip 6 次全败（~1GB 流式无断点续传，链路撑不住单流）；
  3. **promisor 远端切 SSH**（`remote set-url git@…`，push 通道同源稳定）→ lazy fetch 恢复；
  4. 长 SSH 会话 ~30min 被掐（Missions 大批 3554/3725 后断）→ **v5 短批次收割**（300 文件/批 ≈3min/会话 + 3 次重试）→ 清零；
  5. `git checkout -- .` 修复 164 个截断写入（含个别 blob SSH 补拉）→ dirty 仅剩 2 untracked
     （Storm.fit 历史残留 + master.zip 已删除）。
- **终值 inventory**：TGL 7638（ase 2947 全齐 / Fall+Hit 399 / crater 20 / scorch 4 / cursor 21）、
  Missions 3738、Textures 1396、Objects 1242、Art 663、Sound 1807、Movies 32、MCLib 498；
  磁盘 1.6G（.git pack + 工作树双计口径）。»¶体积估算对账：预估 450-550MB（TGL 子集口径），
  实际全仓 1.6G——差额为 Missions/Sound/MCLib/GameOS/Code 等非 TGL 内容（当时取证未覆盖）。
- **接线影响**：T-C1/T-C2/T-C3/T-C4 所需资产全部就位；T-C2 已收口（见 TC2_WIRING_PLAN_20261207）；
  白名单接线原则维持（拉取全量 ≠ 接线全量）。
- **T-C1 收口（2026-12-08）**：官方 FallForward 倒地动画接线完成。PoC 实证 Fall/Hit 文件与 walk
  CONTROL 轨道同构——bake_walk_mesh_phases 零改动复用（无需扩 ase_parser，§3 预估范围收窄）。
  实现：`scaled_mech_fall_sprite`（进度 0→1 端点精确映射 8 相位 + 16 桶选帧，缓存三级同构，
  贴图回退基础 stem 沿 T-C2 先例）+ `_draw_fall_unit` 官方帧优先（自带姿态免旋转，沉降同口径）
  + preload 扩 fall warm。测试：单测 6 例 + E2E 3 例（含真资产 8×16 全桶完整性）。1126+9=1135 passed。
  **E2E 目检勘漏 2 处**：① 漏 `fall_enabled=True` → 直接残骸分支（灰方块非 fall 帧，W9 e4_2
  先例注入）② 未播种 rng → 击毁链不确定（StaticRng 同款）。修复后双投影目检过：官方纹理帧 +
  火焰，倾倒姿态可见。**资产内容留痕**：UrbanMechFallForward 幅度仅 27°（14 样本），Madcat 达
  6.1 rad 全翻滚（59 样本）——视觉幅度差异为官方资产本貌，非接线缺陷；FallBackward 需方向
  字段暂不接（§3 留痕）。
- **T-C3 官方烧灼 overlay 接线 ✅（2026-12-08）**：`crater_overlay(seed, size_px)`（mc2_assets）——
  lazy 扫 `Data/Textures/64Overlays/Scorch*.tga` 官方池（RGBA 64×64，RGB≈(27,25,24)，alpha 44-72
  半透明烟熏，官方设计即 alpha 叠加），`key=(seed % len(overlays), size_px)` smoothscale 缓存；
  损坏文件跳过、池空/无 pack 回退 None（渐变恒等，DOD）。renderer `_apply_crater_overlays`
  渐变 SUB blit 后按 tile 确定性 seed（`x*2654435761 ^ y*40503`）alpha 叠加官方斑——与渐变压暗
  互补。测试：单测 3 例（确定性选图/池空回退/损坏跳过）+ E2E 2 例（top/iso，`elevation.crater`
  直接触发留痕，skipif 无真资产）。1135+5=1140 passed。目检：top 3×3 留痕带每 tile 一枚烟熏斑
  形态随 seed 差异；iso 随透视放大与地形纹理同口径。ruff F401（未用 pytest import）门禁抓获修复。
- **T-C4 官方移动光标接线 ✅（2026-12-08）**：`move_cursor_frame(size_px)`（mc2_assets）——
  `Data/Art/cursors.fit` [Cursor0]（walk 语义）段 `parse_fit_sections` 复用解析，图集优先
  `<FileName>a` 变体（实测 Cursor0 格 base 版空、a 版有美术——引擎优先 a 口径），UV 取块
  32×32 → smoothscale → **洋红容差色键（键控在缩放后）**。两类实测缺陷与修法留痕：
  ① 图集透明语义由洋红底色承载（RGB 255,0,255，alpha 通道全 0 无效），混色边（亮
  (183,90,225)/暗 (74,0,74) 系）需容差判定（r/b 双高且 g < min·0.75，白/黑/青/暗蓝美术
  取证保持）；② 键前缩放把透明像素洋红 RGB 混入美术边缘（未预乘 alpha 经典镶边，
  128px 帧 pinkish=1363）→ 键控移到缩放后 pinkish=0。renderer `_draw_move_marker` 官方帧
  优先（居中 blit + `_unit_depth_scale` 深度缩放，`_MOVE_CURSOR_FRAME_PX=32` 基准），
  缺失回退 T-B 角框（恒等，存量 test_tb_tech_debt 5 例不动全绿）。测试：单测 5 例
  （真资产帧/多尺寸缓存/缺失回退/官方帧差分探针/iso 近大远小）+ E2E 2 例（top/iso 截图）。
  1140+7=1147 passed。目检：黑白抖动箭头 + 右缘青色锥块（图集格内官方本貌）双投影干净
  无镶边；T-B 断言口径留痕——差分探针替代 `_MOVE_MARKER_COLOR` 探针（官方帧颜色不同源），
  帧宽口径 4-40px（32px 格内美术包络）。SIM102/F401 门禁抓获修复。
- **T-C5 官方音效接线 ✅（2026-12-08）**：映射表 `SFX_EVENT_FILES`（audio.py 模块留痕，
  7 key 全实测在池）——`fire:ppc→sfx_ppc_fire_combo / fire:mlaser→sfx_lazer_fire(rate) /
  fire:autocannon→sfx_ac5_fire / fire:standard→sfx_mgun_fire（ac2 无 fire 变体，轻机炮
  语义最近）/ impact_hit→sfx_ac2_mechhit / impact_miss→sfx_explo_britedebris2（官方无
  dirt 专属音，脆性碎屑语义最近）/ destroy→sfx_mech_explodes2（HeloExplode 为载具语义）。
  实现：pack `sfx_index()`（Data/Sound 根层 424 wav stem 小写 → Path lazy 索引；
  Music/Pilots 子目录排除——音乐/语音不入战斗池）+ AudioBus `set_asset_pack`（create_game
  组合根注入）+ `_load_official_sounds`（mixer 就绪后 `Sound(file=)` 装载，单文件损坏跳过）
  + `play_event`（官方 key 优先 → D7 合成回退链恒等：hit→explosion/miss→hit/destroy→
  explosion）。SDL dummy 音频可就绪（enabled=True 静默播放不炸）；U20 降级路径不破
  （pack 注入同测）。测试：单测 6 例（索引/映射一致性钉/官方装载/纯合成口径/路由 fake
  sink/mixer 失败降级）+ E2E 2 例（真实开火链 fire:ppc 装载 + 无 pack 纯合成）。1147+9
  =1156 passed。存量 U18（fake sink 回退链）零改动全绿。E2E 勘漏 2 处：fire_at 收 id
  非 Unit 对象；敌方 dispatcher 同帧还击 → 弹丸 ≥1 口径。
- **T-C 波资产级全面验收 ✅（2026-12-09）**：`test_acceptance_full_e2e.py` 全特性同框战局
  （top/iso 双投影，uat_accept/ 两张终审底图）——官方地形纹理/水域 4 帧/道路十字/森林簇/
  terrace 丘陵/机甲静态+walk 相位/官方 Fall 倒地（火焰余烬）/官方 Scorch 3×3/官方 Cursor0
  光标/官方面板 HUD/官方音效 7 key 装载，程序断言 12 项全绿。**组合根缺口补线**：
  create_game 增 `mission_terrain` 透传（Renderer 同名参数；默认 None 恒等——此前 pak
  会话渲染仅测试可达，真实用户路径缺位）。目检：iso 光标/官方帧/森林/燃烧击毁清晰；
  top 烧灼带/森林/面板槽位 HUD 完整。**存量观察 3 处（非 T-C 缺陷，留痕交终审裁决）**：
  ① 装饰撒点不判水域（树落入 rows 5-7 水带，plan_decorations 无水域排除，W9 存量）；
  ② terrace 1 级高差观感微弱（P1-A 现状口径）；③ 水域程序化平涂半透明（2.12 口径，
  官方水面纹理在 pak terrain 位图未逆明——结构性遗留）。
  **人工对照终审清单**（原版 MC2 逐项核对）：
  1. 机甲观感：madcat/thor 剪影与配色 vs 原版战场（uat_accept 两图 + uat_tc1/tc2）；
  2. 地形观感：草地纹理连续性/道路 overlay/岸线泡沫（对照原版 river crossing 关卡）；
  3. 移动光标形态 vs 原版地面指示（黑白箭头+青锥为官方 Cursor0 格本貌）；
  4. 烧灼痕迹 vs 原版弹坑烟熏（渐变+官方斑叠加）；
  5. 面板 HUD 布局 vs 原版 1280 底栏（buttonlayout1280 槽位）；
  6. 音效听感：ppc 开火/命中/偏离/击毁四链（真实设备运行 --mc2-assets 战局）。

## 5. 变更记录

- 2026-12-06 初版：D3 清单 × 远程可得性取证；水面认知修正；分批收集方案。
- 2026-12-06：§2 白名单口径定稿（全 TGL 450-550MB 不全拉，批 A1 50-60MB）；§3 扩充为 T-C1~T-C4 详细任务清单（范围/落点/步骤/DOD/工作量）。
- 2026-12-06：用户裁定全量 <1GB 可全拉——§2 改全量拉取口径（批 A1/A2 取消）；§3 接线仍按白名单防渲染膨胀；修复第 1 行意外字符。
- 2026-12-08：§4 全量收割完成回写（17664/17664、1.6G、通道故障链 5 步留痕、终值 inventory）。
- 2026-12-08：**T-C5 官方音效纳入**（用户裁定，Use Skill: devsquad）——§1 清单加音效行、§3 加 T-C5 任务与排序更新；按项目生命周期压缩模板串行推进 T-C1 → T-C3 → T-C4 → T-C5。
- 2026-12-08：§4 回写 T-C3 收口（官方 Scorch overlay + 1140 passed 基线）。
- 2026-12-08：§4 回写 T-C4 收口（官方 Cursor0 光标帧 + 容差色键 + 1147 passed 基线）；下一项 T-C5 音效。
- 2026-12-08：§4 回写 T-C5 收口（官方音效映射 7 key + 合成回退恒等 + 1156 passed 基线）。**T-C 波四项接线全部完成** → 下一步资产级视觉/音频全面验收波。
- 2026-12-09：§4 回写验收波（全特性同框 E2E + 组合根 mission_terrain 补线 + 人工终审清单 + 存量观察 3 处留痕，1158 passed）。**T-C 波程序侧收官**，待用户人工对照终审。
