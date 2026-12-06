# 技术债 T-A·D4 取证：pak terrain_type/texture_id 联合分布 dump 表

日期：2026-12-06 ｜ 性质：一次性取证留痕（gap §7.1.1「pak 地形枚举未逆明」债务消除证据）
方法：现有 `mission_pak` 解析器直接 dump 官方 mc2_01.pak（100×100 顶点，99×99 tile）与
tut_01.pak（60×60 顶点，59×59 tile）；terrainType u32@24 / textureData u32@16 /
water u8@29；树对象落 tile 由 packet 1 布置 + `world_to_tile` 换算。
资产路径：`~/.pymc2/mc2-assets/Data/missions/mc2_01.pak`（W8 Phase 3 已消费同源）。
断言锁：`tests/unit/test_mission_pak.py::test_real_mc2_01_terrain_type_dump_evidence`
（本表全部数值逐项锁定；资产缺失 CI 恒 skip）。

## 1. terrain_type 全图分布

| pak | 值域（tile 数） | 之外的值 |
|---|---|---|
| mc2_01 | 2:9680 (98.77%) ｜ 13:78 ｜ 14:15 ｜ 15:7 ｜ 16:10 ｜ 20:11 | 无 None（字段全用） |
| tut_01 | 2:3481 (100%) | 无 |

## 2. 水域（地面真值 = water 旗标位 u8@29，官方字段）

| pak | water=True tile | 其中 terrain_type 分布 | 反证 |
|---|---|---|---|
| mc2_01 | 9233/9801 (94.2%) | 2:9144 (99.03%) + 13:55/14:12/15:7/16:8/20:7 | 536 个 tt=2 tile 无水旗 → tt≠水域判别 |
| tut_01 | 2690/3481 (77.2%) | 2:2690 (100%) | 791 个 tt=2 tile 无水旗 |

结论：**terrain_type 不编码水域**。水域官方码 = Vertex.h water 旗标位（W9 2.12 已接线，
`terrain_rules.is_water_tile` 旗标优先）。`WATER_TERRAIN_TYPES` 保持空集——若填 2 会把
536 个陆地 tile 误判为水（宁缺勿错）。

## 3. 森林（地面真值 = packet 1 树对象落 tile，object2.pak 类号 0：88 种 733 株）

| 树落 tile 的 terrain_type | 2 | 13 | 14 | 20 |
|---|---|---|---|---|
| 株数 | 713 (97.3%) | 1 | 3 | 16 |

结论：树 97.3% 落在与裸地相同的 tt=2 上 → **terrain_type 不编码森林**。
`FOREST_TERRAIN_TYPES` 保持空集。

## 4. texture_id（textureData）联合分布

- W1 Day-1 实证（mc2_assets.knows_texture）：textureData 为打包 RGBA 颜色（值域
  16711680-16777945），「纹理索引」假设证伪 → `knows_texture` 查表恒不命中，渲染走
  triple fallback。颜色簇不能提供道路/森林视觉区地面真值。
- tt=2 主色 4294901762 (0xFFFF0002) 占 9613/9680 (99.3%)；其余 23 色合计 <1%。
- tt=13/14/15/16/20 各簇 texture 分散（39/14/6/10/9 种），簇内众数占比 ≤10%——
  「同 texture_id 簇的 terrain_type 众数」定码法在本 pak 无可分簇。

## 5. 唯一非常规簇（13/14/15/16/20）空间形态：机场铺装岛

四类值全部聚于 rows 47-63 × cols 67-82（16×16 小岛），被 water 旗标包围；岛内对象：
runwaylight ×56（沿 col 77 直线排布）、wirefenceDiag ×63、militarycheckpoint。

- 四顶点一致性：全图仅 18 个 tile 四顶点同 tt=13，78 个 (2,13) 混合——MC2 按顶点
  材质混合绘制，tile 级材质边界天然模糊。
- 值间关系：13 为主体铺装，14/15/16/20 散布其内且常与 13 顶点混合，无法在缺少官方
  视觉参照（原版截图/材质对照）条件下分离「跑道/停机坪/标线/道路」语义。
- 玩法语义证据缺失：runwaylight 只证明「铺装」，不证明该面享有道路 ×1.25。

结论：**13/14/15/16/20 全部存疑，不定码**（错码比空集更伤复刻），留本表待人工视觉对照。

## 6. D4 收口口径

| 项 | 官方码 | 状态 |
|---|---|---|
| 水域 4 帧 | water 旗标位 u8@29（Vertex.h 官方字段） | 已驱动（旗标优先已接线，`water_tiles_from_grid` 消费） |
| 森林掩护 ×0.8 | terrain_type 无森林码（§3 反证） | 接线就位、常量空集；补 `FOREST_TERRAIN_TYPES` 即全链生效（U20/U21 已锁判定与优先级） |
| 道路 ×1.25 | terrain_type 无道路码（§5 存疑留痕） | 同上；U8 已锁 `ROAD_TERRAIN_TYPES` 优先级语义 |

terrain_rules 判定优先级不变：pak 码（枚举集）优先、程序化回退保持（iso/top 双投影
注入式集合路径零改动）。

## 变更记录

- 2026-12-06 初版：mc2_01/tut_01 双 pak dump + 三路地面真值交叉 + 收口口径。
