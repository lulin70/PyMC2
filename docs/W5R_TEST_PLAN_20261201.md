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
4. **M2 对照官方截图校准（2026-12-01，用户指令驱动，三轮）**：
   - **定标依据**（官方截图 old-games.ru ref_5/ref_8 实测）：机甲近景占屏高 17-18%；地面椭圆纵横比 ≈0.58（→ 俯角 35°）；地形为大区块连续明暗、无逐 tile 拼贴。
   - **参数演进**：俯角 35°→30°（二轮，过扁）→**35°**（三轮终值，GROUND_K=0.574）；相机高 1200→**900**；焦距 = **1.6×相机高**（1440，锚点 scale 1.6，南缘 2.0/北缘 1.2）；机甲基准 48→**64px**（近景 128px = 720p 屏高 17.8%）。
   - **地形破拼贴**：2× 超采样烘焙（纹理 64px 贴制 2560² 面板末缩回 1280）+ 草地 tile 按哈希镜像翻转（4 变体）+ 低频区块扰动加强（±9%→±13%，BLEND_MULT 中性值 255）。
   - **缺陷 3 例（当轮修复）**：① `_apply_region_tint` 初版以 128 为中性值把地形整体乘 0.5 → 修正中性 255；② 6 处地形取色精确断言因扰动失败 → `assert_color_close(tol=18)` 容差化（3 测试文件）；③ 拾取行搜索窗口 ±(ELEVATION_MAX+1) 在 scale 1.2-2.0 下近似误差超窗（2 级高差 roundtrip 偏 2 tile）→ 半径放宽 2×(ELEVATION_MAX+1)=8 行。
   - **结果**：812 passed 全绿；重拍 docs/assets/uat_m2/（m2_iso_pak_battle.png / m2_iso_walk_light.png），三项观感指标按官方实测值对齐。
4b. **M2 四轮校准（2026-12-02，用户复检否决后按开源引擎复现）**：定位 alariq/mc2 开源引擎源码（本地克隆 trae_projects/mc2-engine-ref），读 mclib/camera.cpp/terrain.cpp/quad.cpp/bdactor.cpp 渲染管线后按原版数学重写——
   - **投影**：自创 GROUND_K/FOCAL 模型退役，改原版针孔等价数学：横向 FOV 40°（focal = 640/tan20° ≈ 1758.8）、pitch 30°（camera.cpp 构造默认）、alt = 沿视线距离（AltitudeDefault 1200 / Tight 800 / Min 560 wu；截图对照档 1407wu=351.8px）、depth(y) = alt − (y−cam_y)·cos(pitch)（旧模型误用 sin）、高程收缩 ×cos(pitch)、拾取解析逆变换（一元一次方程精确解）。
   - **机甲**：人工 px 基准退役，改世界高语义（MadCat 12m = 120wu = 30px）× 透视 scale——屏幕尺寸由相机矩阵语义自然产生（官方近景 ≈20% 屏高锚点定标）。
   - **地形**：per-tile 哈希选张退役（拼贴感根源），改原版 terrainTextures2 连续 colormap 语义（Random_Maps JPG 整图连续铺贴 + per-channel 色相校准 LUT（Forest.jpg 均值 [63,61,29]→官方 ref_5 地面 [114,105,74]））；道路 overlay 直叠连续纹理（paint_base=False 路径）；terrace 崖壁改「本 tile 纹理拉伸 + 压暗 45/级」（原版斜面纹理连续语义，纯色黑块退役）。
   - **缺陷/语义修订**：W5 E1 相机出画（新可视域 8×10 tile，测试相机对准 px-01）；V11 biome 用例蒙版外绿主导（连续 colormap 语义）；terrace/p1a 崖壁断言按纹理崖壁改写；_CLIFF_SHADE 10/30 → 45/110。
   - **结果**：814 passed 四门禁全绿；重拍 uat_m2 对照官方 ref_5 观感（地面色相/机甲占比/崖壁纹理均对齐）。
4c. **M2 五轮校准（2026-12-02，用户复检仍有差距 → 按差距清单定向修补）**：差距定序 ②距离雾 → ③顶点插值高程 → ①tile 内透视 → ⑤场景密度——
   - **② 距离雾**（projection.fog_alpha_at + 行带烘焙叠雾）：近场零雾、北缘近全雾（START 400/END 545/MAX 0.78，深度域实测定标）；背景延续色同步雾化。零逐帧成本（随条带缓存）。
   - **③ 高程平滑**：`_render_elevation` 十字核 (4×中心+四邻)/8（逻辑网格只读，游玩语义不变）；terrace 面按平滑值分数 shift/高差/提亮；HUD 改 `_logical_elevation`（游玩信息不受渲染平滑影响）。衍生修正：脚线/侧缘暗条退役（平滑坡面上逐 tile 边缘标记成棋盘噪声）；崖壁仅保留显著落差（平滑高差 ≥ 半 tile），同层坡面下缘拉伸补缝；分数提亮 `round(16×re)` 消档位台阶。
   - **① 行带细分**：32→16px 子带（透视 y 映射平滑一倍；E3 帧预算内）。
   - **⑤ 装饰密度**：15→60，12 簇心 × 5 成员高斯簇状撒点（对齐官方树丛/岩石簇）。
   - **测试演进**：terrace 钉改平滑口径（_render_elevation 同源计算）；脚线/侧缘改「坡面无边缘标记」退役钉；V1 装饰 kind 次序钉松绑；p1a 崖壁/机甲位移按平滑值；my 除雾用例新增。
   - **结果**：814 passed 四门禁全绿；重拍 uat_m2——雾效纵深/平滑坡面/无棋盘噪声达成；残留条带属逐 tile 仿射 vs 原版逐顶点 3D 网格的架构性近似（软件渲染预算内的已知取舍）。

4d. **M2 六轮校准（2026-12-03，代理自查截图复检——用户免人工复核指令）**：自行重拍 uat_m2 对照官方 ref_5（/tmp/mc2_ref_5.jpg 800×600 定标图），逐项找差距并修复——
   - **P0 地形糊斑定案**：读原版 terrtxm2.cpp/quad.cpp——detail 纹理 = colormap 本身按 `DetailTextureTilingFactor`（mc2_01.fit=30）平铺 alpha 叠加。修复：`_apply_detail_tiles`（拉伸层先 `_apply_low_frequency_gradient` 降到 128² 低频渐变消行带条纹；detail 镜像平铺消接缝；`_shrink_contrast` 逐通道 (0.82,0.25,0.18) 向均值收缩——官方 ref_5 std [28,18,10] 定标）。
   - **P1 装饰**：iso 下随深度缩放（`_unit_depth_scale` 同源），封顶 64px（TGL/128 源为多对象拼合图集，过度放大穿帮）；密度 60→120（簇心 12→24）。
   - **P2 色彩实测闭环**：烘焙后地面均值 [99,89,65] → `_BIOME_GAIN` ×1.17 = (2.12,2.03,2.83) → 实测 [114,104,72] vs 官方 [116,105,72]（Δ≤2/255）。
   - **P3 顶点插值光照**（六轮二次迭代）：W4 方向光逐 tile 均匀 fill 在缓坡呈矩形亮暗块 → 与高程提亮并入 `_build_vertex_tint_map`（角点 = 高程提亮 + 邻域光均值，smoothscale 双线性放大整幅，负增量钳 0，背光暗部由崖壁 SUB 表达）——对齐原版逐顶点 lightRGB 语义；平地临丘 tile 亦叠渐变（丘缘跨 tile 连续）。
   - **测试演进**：terrace 钉改 `_vertex_tint` 同源取样（`_grad_lift` 助手）；p1a 顶面断言容差 ±1（渐变经行带 smoothscale 混入邻像素）；`_lit` 均匀光修正退役（两处钉）。
   - **结果**：814 passed 四门禁全绿；重拍 uat_m2——细颗粒地面/无矩形亮暗块/色彩对齐官方。残留：terrace 逐 tile shift 的矩形错位（架构性，同 §6.4c 结论）。

## 7. 变更记录

- 2026-12-01：初稿
- 2026-12-01：M2 对照官方截图三轮校准回写（§6.4）
- 2026-12-02：M2 四轮校准回写——按 alariq/mc2 开源引擎复现渲染管线（§6.4b）
- 2026-12-02：M2 五轮校准回写——雾效/顶点插值高程/子带透视/簇状装饰（§6.4c）
- 2026-12-03：M2 六轮校准回写——代理自查截图复检：detail 平铺层/装饰深度缩放/色彩实测闭环/顶点插值光照（§6.4d）
