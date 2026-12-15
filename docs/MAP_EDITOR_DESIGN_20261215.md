# 任务编辑器（C1）MVP 设计 —— 2026-12-15

> 任务来源：REPLICATION_REVIEW_20261215.md §3 C1「任务编辑器 = 复刻项目最大社区价值点」；
> 四优先级（A1 > A3 > C1 > D1）的 A1/A3/D1 已于同日收口（§8 T6-1/T6-2/T6-3）。
> 规范：ASD-STE100；官方资产零入库；四门禁全绿；文档先行万事留痕。

## 1. 目标与范围（MVP）

所见即所得地图编辑器：绘制地形高程/水域、放置单位 → 保存 JSON → 一键试玩闭环。

| 项 | MVP 口径 | 后续波（v2+） |
| -- | -- | -- |
| 数据格式 | JSON（`data/editor/*.json`）——逻辑层原生域（elevation 0-3 tile 级） | 官方 .pak 二进制导出（PostcompVertex/ObjPlacement 写回） |
| 地形 | tile 级高程画刷（raise/lower，0-3 钳制）+ 水域 tile 切换 | terrainType/texture_id 编辑（textureData 查表） |
| 单位 | chassis id + 位置 + 阵营（UNIT_SPRITE_NAMES 域） | 朝向/武器挂载/驾驶员 |
| 静态对象 | 留接口（objects 列表 schema 占位） | object2.pak 类型表联动放置 |
| 渲染 | 顶视 canvas（40×40 tile 满图，高程 terrace 着色 + 水域蓝 + 单位方块） | 真 3D 预览 |

非目标：pak 写回、脚本编辑（ABL）、战役链编辑。

## 2. 考证依据（S1，源码/代码实证）

* 任务数据模型 = `infrastructure/mission_pak.py`：TerrainGrid（tiles[r][c]:
  elevation/texture_id/terrain_type/water/shadow）+ ObjPlacement（40 字节静态
  对象）+ WaterParams（fit [Water]）+ FitPart（fit [PartN] 单位布置）——全部
  已结构化（只读解析链 T5 波实证完备）。
* 消费链 = `services/mission_pak_builder.py`：BattleService(rng) + quantize_window
  → MutableElevationGrid + _build_part_unit(FitPart, ObjectTypeDef) → Unit。
  编辑器路径不走 pak 量化（JSON 即逻辑层原生 0-3 域 → ElevationGrid 直构）。
* 单位创建 = `services/battle_service.py create_m2_battle` 口径：
  `service.add_mech(Mech(id, Faction, x, y, weapon=Weapon(...)))` +
  `service.elevation = ElevationGrid`。
* GUI 先例 = `presentation/mech_lab.py`（W2 装配编辑器）：screen_state 分派 +
  独立事件路由 + run_frame 分支绘制——编辑器同构接入。
* 试玩链 = `create_game(...)`（main）按 projection/terrain 注入——编辑器战局 =
  标准交互战局 + 自定义 elevation/units/水域。

## 3. 架构（依赖方向不变式：editor 只读 domain/services，main 组合根接线）

```
presentation/editor.py    # EditorState + draw_editor + handle_editor_event
                          #   + save_editor_map + load_editor_map（纯 pygame，无 GL 依赖）
services/editor_map.py    # build_battle_from_editor(path) → (service, Game 注入参数)
                          #   JSON → ElevationGrid 直构 + 单位放置 + 水域参数
main.py                   # --editor（GUI 模式）/ --editor-map <json>（试玩）；
                          #   screen_state="editor" 分支（mech_lab 同构）
data/editor/              # 编辑器地图存档（JSON，随仓找示例 custom_01.json）
```

编辑器 JSON schema（v1）：

```json
{
  "name": "custom_01",
  "size": 40,
  "elevation": [[0, 0, ...], ...],          // [row][col] tile 级 0-3
  "water_tiles": [[12, 8], ...],             // [row, col]
  "water": {"elevation_wu": 50, "frequency": 4.0, "amplitude_wu": 10.0,
             "alpha_depth_wu": 15.0},
  "units": [{"id": "px-01", "chassis": "px-01", "x": 640.0, "y": 320.0,
              "faction": "player", "heading": 0}],
  "objects": []                              // v1 占位（v2 静态对象）
}
```

## 4. 编辑器交互（键位/鼠标；键位冲突已核：1-5/S/G/ESC 与既有路由不冲突——
   编辑器 screen_state 下战斗路由挂起，mech_lab 先例同构）

| 输入 | 行为 |
| -- | -- |
| 鼠标左键拖拽 | 当前工具涂抹（画刷半径 1 tile） |
| 1 / 2 | 高程 raise / lower 画刷 |
| 3 | 水域 tile 开关画刷 |
| 4 | 单位放置（chassis 轮换 T 键切换） |
| 5 | 擦除（单位/水域归零，高程不动） |
| T | 放置工具下轮换 chassis（px-01→px-02→ex-01） |
| S | 保存 `data/editor/<name>.json` |
| ESC | 退出编辑器（进试玩确认/回主界面） |

## 5. 试玩闭环（DOD）

1. `--editor` 打开编辑器 → 绘制 → S 保存；
2. `--editor-map data/editor/custom_01.json` → create_game 全链（HUD/指令/交战/
   真 3D 渲染——elevation 即 ElevationGrid，water_tiles → 3D 水面 pass）；
3. 门禁：单测（state 操作/save-load 往返/JSON schema 钳制/builder 构建断言）
   + e2e（编辑器绘制截图 → 保存 → 试玩战局 run_frame + 截图目检）；
4. 四门禁全绿 + CI success。

## 6. 风险与对策

| 风险 | 对策 |
| -- | -- |
| 3D 渲染消费编辑器地图（无 pak 网格） | renderer3d 支持 elevation 直构路径（from_elevation 既有）+ water_tiles 注入 |
| 单位 chassis 非法 | builder 白名单校验（UNIT_SPRITE_NAMES 域），越界显式报错 |
| 保存路径越界 | save 钳制 `data/editor/` 目录内（loadout_service 白名单先例） |
| 事件路由互斥 | screen_state="editor" 先于战斗路由（mech_lab 批 A 先例） |

## 变更记录

* 2026-12-15 初版：S1 考证（mission_pak/builder/create_m2_battle/mech_lab 先例）
  + S2 MVP 裁决定稿（JSON 格式 + GUI 交互 + 试玩闭环）。
