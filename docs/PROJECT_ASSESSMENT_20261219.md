# PyMC2 项目整理评估 —— 2026-12-19

> 规范：ASD-STE100。证据：只读官方资产 `~/.pymc2/mc2-assets/`（1.5G）+ 仓库实证。
> 基线：commit 04125bc，CI run 50288958289 success，全量 1595 passed / 2 skipped。
> 角色：Architect / Coder / Tester / DevOps / PM / UI 六维裁决。

## §1 与原版 MC2 四层面差距（核心结论）

| 层面 | 原版 | PyMC2 现状 | 差距 | 证据 |
|---|---|---|---|---|
| **代码** | C++ 全引擎 + 数据驱动（missiongui/warrior/weather 等，数万行） | Python 82 文件 22,374 行，分层清晰 | 语义复刻为主，部分同构近似留痕；`main.py` 1785 行 / `renderer.py` 2329 行 god-file 待拆 | wc 实测 |
| **资产** | 全量 1.5G（TGL 7638 文件/Sound 341M/Textures 96M/Art 93M） | 已消费：机甲 TGL、地面/覆盖纹理、UI fit+cursors+blip、音效 1770 wav、Cinema 音轨、任务 pak、ABL 脚本、目标 abi | 未消费：mc2.fx 特效定义、Movies（32 tga 无 bik，资产缺）、雪天资产、Objects 部分模型 | audio.py:5、mc2_assets.py:78 |
| **架构** | Direct3D 固定管线 + ABL VM + 资源编译器 | pygame-ce 单线程；domain/services/presentation/infrastructure 四层；ABL parser 740 行已复刻 | 默认投影 top 与原版 3D 相机不同（有意现代化）；单线程帧循环无原版多缓冲 | pyproject、renderer3d.py |
| **效果** | mc2.fx 粒子/弹道/爆炸全定义 + weather 动态光源旋转 | FXDirector 直源消费（V4 波 2026-12-20：mc2.fx 904 spec 全流解析 + 弹种→hit 特效映射直源参数）；H6 已接 storm 闪电+dim；3D 动态影已收口（T6-1） | 3D 光照 dim 联动留后续波；Getup/Hit gesture 轨迹未解析；子特效仅一级聚合（官方多层嵌套未展开） | VISUAL_INTERACTION_GAP V4/V8 |

H 波后已收口的差距：战术指令全集（I3）、右键后勤（I1）、部位瞄准+攻击模式（V9）、
官方 UI 位图底栏（V5 部分）、三页签（V6）、雷暴闪电（V8 部分）。
剩余最大差距：~~V5 后勤屏/简报/菜单仍程序化~~——V5b 波再收口两屏（2026-12-20：主菜单 mcl_mm.fit + 任务简报 mcl_mn.fit 位图化；任务选择/机库/驾驶员/购买/载入屏仍程序化留 V5c）。
~~V4 mc2.fx 未直源~~——V4 波已收口（2026-12-20，见 §1 效果行）。

## §2 七维走读结果

| # | 维度 | 结果 | 证据 |
|---|---|---|---|
| 1 | 代码走读 | ✅ 四层 22.4k 行；技术债标记 0（TODO/FIXME/XXX/HACK 计数=0）；god-file 3 个 | src/pymc2 |
| 2 | 文档一致性 | ✅ 指南键位表与 main.py 一致（抽查 12 键全对齐）；MC2_DOCS_INDEX.md 已补"2026-12-19 补充收录"节（原索引停 2026-11-23，漏 12+ 新文档——已修复） | docs/MC2_DOCS_INDEX.md |
| 3 | 技术债/幽灵 | ✅ 幽灵清零：infrastructure/fst.py 为资产提取工具非游戏路径模块 → 已迁 scripts/fst_extract.py（测试改 scripts.fst_extract 导入，真实调用）；无 mock 进生产代码 | scripts/fst_extract.py |
| 4 | 测试 | ✅ unit 94 + e2e 64 + integration 14 文件，1592 测试函数，全绿；e2e 用户旅程+截图目检 27 组 uat 目录；⚠️ 无 pytest-cov 覆盖率门禁、无独立性能测试套件（仅 preload 帧预算检查） | tests/ |
| 5 | CICD | ✅ GitHub Actions：ruff check+format、mypy -p pymc2、pytest -q；近 5 次 4 success 1 failure（H5 已修）；⚠️ mypy 配置非 strict（ignore_missing_imports=true，无 strict=true）——此前汇报口径"mypy strict"不准确，更正留痕 | pyproject.toml [tool.mypy] |
| 6 | 目录卫生 | ✅ git 工作区干净；.gitignore 覆盖缓存/.DS_Store/.coverage；根目录无临时文件；官方资产零入库 | git status |
| 7 | 成熟度 | 见 §3 | — |

## §3 成熟度评价（诚实口径）

**总体：复刻完成度约 70%（可玩战役闭环），工程纪律优秀，效果层直源度中等。**

- 强项：测试纪律（1592 测试+截图目检+CI 绿）、文档留痕习惯、官方直源考证方法论、零资产入库合规。
- 弱项：①幽灵模块 fst.py；②文档索引过期；③覆盖率/性能门禁缺失；④UI 观感代差（后勤屏全程序化）；⑤特效近似非直源。
- 风险：main.py/renderer.py 单文件膨胀已到拆分阈值；mypy 非 strict 使类型网比声称的弱。

**评分（1-5）**：代码质量 4 / 测试 4.5 / 文档 3.5 / CICD 3.5 / 视觉还原 3 / 交互还原 4 / 效果还原 2.5。

## §4 下一步建议（优先级序）

| # | 动作 | 对应差距 |
|---|---|---|
| 1 | ~~删除或接线 fst.py~~ ✅ 已处置：迁 scripts/fst_extract.py | §2-3 |
| 2 | ~~MC2_DOCS_INDEX 重生成~~ ✅ 已补收录节 | §2-2 |
| 3 | mypy strict 化（或 CI 口径更正为非 strict） | §2-5 |
| 4 | pytest-cov + 覆盖率门禁（≥80% P9 口径） | §2-4 |
| 5 | main.py 拆 main_game.py/main_events.py；renderer.py 拆 HUD/面板子模块 | god-file |
| 6 | ~~mc2.fx 解析器（特效直源）~~ ✅ V4 波已收口（2026-12-20）：mc2_fx.py 全流解析 + FXDirector 直源消费；3D 光照 dim 联动仍留（H6 痕） | V4/V8 |
| 7 | ~~后勤屏位图化~~ V5 波已动工（2026-12-20）：装配 Lab mcl_mc.fit（V5）+ 主菜单 mcl_mm.fit / 任务简报 mcl_mn.fit（V5b）位图化收口；任务选择/机库/驾驶员/购买/载入屏留 V5c | V5 |
| 8 | 性能基准套件（帧预算/资产加载时长断言） | §2-4 |
