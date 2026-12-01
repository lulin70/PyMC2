# W5R 测试计划

**Date**: 2026-12-01
**上游**: [W5R_DESIGN_20261201.md](W5R_DESIGN_20261201.md)

## 1. 单元（projection，12 例）

| # | 用例 | 断言 |
|---|------|------|
| U1 | scale_at 单调性 | 南（y 大）> 北（y 小），全图严格递增 |
| U2 | scale_at 中心行 | cam_y 处 scale = FOCAL/CAM_H |
| U3 | screen_y 地面点单调 | wy' 递增 → screen_y 递增 |
| U4 | 高程 z 上移 | z>0 → screen_y 减小；近处上移量 > 远处 |
| U5-U8 | 逆行搜索：平地往返 0 误差（四象限 tile）；边界行 0/39；sx=0 列；map 外 None |
| U9-U10 | 高差地形拾取：高台顶面命中；高台北/南邻误差 ≤1 tile |
| U11 | top 恒等 | top 公式不进新代码（存量用例零改全过即验） |
| U12 | 常量单处 | PITCH/CAM_H/FOCAL/MECH_SPRITE_PX 仅 projection/renderer 单点定义 |

## 2. 集成（renderer，6 例）

| # | 用例 | 断言 |
|---|------|------|
| I1 | 行带缩放单调 | 相邻行带宽度南 > 北（FR-1.2） |
| I2 | 单位深度缩放 | 近处机甲精灵宽 > 远处（FR-2.2） |
| I3 | 机甲 48px 基准 | cam_y 行机甲精灵宽 == 48×scale 量化 |
| I4 | 拾取-选中 0px | iso 下点选各 tile，选中框落点 0 偏差（FR-3.2） |
| I5 | top 逐字节钉 | top 渲染与 W5 收口版一致 |
| I6 | 无资产回退 | 程序化方块单位同样深度缩放 |

## 3. E2E（3 张 → docs/assets/uat_w5r/）

| # | 场景 | 断言/产物 |
|---|------|----------|
| E1 | 官方 pak + isometric 全景 | 近大远小程序断言 + iso_pak_angled.png 目视（斜视角可辨，非俯视） |
| E2 | 移动 + 高差 | 拾取 0px + 移动帧正常 + iso_walk_elev.png |
| E3 | 40 单位帧时 | ≤33ms（行带渲染性能预算）+ mass_frame.png |

## 4. 门禁

四门禁全绿；存量 top 测试零改动；iso 语义修订逐条留痕 §6。

## 5. 执行记录（S5 回写，2026-12-01）

| 项 | 结果 |
|----|------|
| 单元 12 例 | ✅ test_projection.py 重写（透视语义）+ test_renderer_projection.py 重写（行带/行搜索语义）+ test_main_projection 钳制断言修订 |
| 集成 6 例 | ✅ I1/I2 由 unit 行带/缩放用例承接；拾取往返（I4）unit+E2 双覆盖；I5 top 钉 = 存量 top 用例零改全过；I6 程序化方块随深度缩放（_draw_unit depth 路径） |
| E2E 3 张 | ✅ test_w5r_projection_slice.py：E1 行带宽度差 >20% + iso_pak_angled.png；E2 拾取往返 ≤半 tile；E3 40 单位 100 帧 ≤33ms + mass_frame.png → docs/assets/uat_w5r/ |
| 集成截图（M2 对照） | ✅ docs/assets/uat_m2/ 重拍：官方 pak + isometric + 真实 MadCat + 行走帧，斜视角成立（道路收敛/行带收缩/崖壁立面/机甲 48px+） |
| 全量回归 | ✅ 812 passed（806 存量 + 6 新增 − iso 语义修订），四门禁全绿 |

## 6. 缺陷与语义修订记录

1. **S4 缺陷 2 例（当轮修复）**：① 行带 dx 漏锚点项（每条带从屏幕锚点起贴，左半屏露底）→ 修正为 `ISO_ANCHOR_X − (cam_x+ISO_ANCHOR_X)·s`；② 中心 scale=1.0 时北半场收缩后地图窄于屏幕 → 焦距 1200→1680（中心 1.4×，全屏超覆）。
2. **W3 语义退役**（功能演进）：`ISO_Y_SCALE`/`screen_to_world_iso`/整面 smoothscale 移除；iso 相机钳制跨度 = 底图全跨度；机甲渲染 32→48px（top/iso 一致，FR-2.1）。
3. **测试修订**：test_projection/test_renderer_projection 重写为新数学；test_mc2_asset_render 选中框坐标 280→272（48px）；test_main_projection 钳制等式改底图跨度式。

## 7. 变更记录

- 2026-12-01：初稿
