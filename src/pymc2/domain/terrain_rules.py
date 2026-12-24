"""地形规则单一来源（W9 2.23 道路 / 2.12 水域 / 2.22 森林）：统一 tile 判定。

判定优先级（渲染层与战斗层共用，纯函数零状态）：
- pak terrain_type 有值 → 只按官方枚举判定（不回退；枚举未逆明 → 命中集暂空，
  逆向确认后补常量即全链生效）；
- pak 无值 / 无 pak → 确定性回退规则（道路 = 默认地图十字走廊；水域 = 高度 0
  且贴图色带蓝主导——textureData 为打包 RGBA 颜色，W1 Day-1 实证）。

消费方式：BattleService 经 ``road_tiles`` 注入道路 tile 集合（缺省 None = 无道路
加成，存量战局移动数学逐字节不变——回归钉前提）；组合根（main 战役会话）注入
``default_road_tiles()``。水域集合由 renderer 从 pak 网格派生（``water_tiles_from_grid``），
程序化地图无水域色带数据 → 空集 → 渲染零改动。
"""

from __future__ import annotations

from collections.abc import Sequence

# 默认地图道路十字（与 elevation.ROAD_TILE_ROW/ROAD_TILE_COL、renderer 旧私有常量同值，
# W9 起三处统一引用本模块，避免再漂移）。
ROAD_ROW = 10
ROAD_COL = 25

# 2.23 DOD：道路 tile 移动速度 ×1.25（R10-③ 官方速度直源后 49 → 61.25 px/s 基线）。
ROAD_SPEED_MULTIPLIER = 1.25

# pak terrainType 官方枚举（Vertex.h u32@24）：D4 dump 实证（docs/TECH_DEBT_TA_DUMP_20261206.md，
# mc2_01+tut_01 双 pak）——terrain_type 不编码水域（水域=water 旗标位 u8@29，旗标优先已接线）、
# 不编码森林（树对象 97.3% 落 tt=2）、道路码存疑（13/14/15/16/20 全聚机场铺装岛，无官方视觉
# 参照不定码，宁缺勿错）。命中集保持空：terrain_type 有值时不回退回退规则（优先级语义）；
# 人工对照定码后补常量即全链生效（U8/U21 monkeypatch 已锁优先级）。
ROAD_TERRAIN_TYPES: frozenset[int] = frozenset()
WATER_TERRAIN_TYPES: frozenset[int] = frozenset()
FOREST_TERRAIN_TYPES: frozenset[int] = frozenset()

# 2.22 DOD：森林 tile 内单位被攻击命中率 -20%（×0.8）；LOS/移动不变。
FOREST_COVER_MULTIPLIER = 0.8

# 水域回退色带（textureData 打包 RGBA）：蓝主导（B>R 且 B>G）视为水面色。
_PACKED_RGB_R_SHIFT = 16
_PACKED_RGB_G_SHIFT = 8
_PACKED_RGB_MASK = 0xFF


def unpack_packed_rgb(packed: int) -> tuple[int, int, int]:
    """textureData 打包 u32 → (r, g, b)（W1 Day-1 实证：该字段为打包颜色非索引）。"""
    value = max(0, int(packed))
    return (
        (value >> _PACKED_RGB_R_SHIFT) & _PACKED_RGB_MASK,
        (value >> _PACKED_RGB_G_SHIFT) & _PACKED_RGB_MASK,
        value & _PACKED_RGB_MASK,
    )


def is_road_tile(tile: tuple[int, int], terrain_type: int | None = None) -> bool:
    """道路 tile 统一判定（2.23）：pak terrain_type 有值 → 只按官方枚举；
    无值 → 默认地图十字走廊回退（行 ROAD_ROW 全列 + 列 ROAD_COL 全行）。"""
    if terrain_type is not None:
        return terrain_type in ROAD_TERRAIN_TYPES
    tile_x, tile_y = tile
    return tile_y == ROAD_ROW or tile_x == ROAD_COL


def is_water_tile(
    *,
    water_flag: bool = False,
    terrain_type: int | None = None,
    elevation_m: float | None = None,
    packed_rgb: int | None = None,
) -> bool:
    """水域 tile 统一判定（2.12）：pak water 旗标（Vertex.h u8@29，官方水域位）优先，
    terrain_type 枚举次之；两者皆缺 → 回退「高度 0 + 贴图色带蓝主导」。

    无 pak（程序化地图）无旗标/无贴图数据 → 恒 False（渲染零改动）。
    """
    if water_flag:
        return True
    if terrain_type is not None:
        return terrain_type in WATER_TERRAIN_TYPES
    if elevation_m is not None and elevation_m <= 0.0 and packed_rgb is not None:
        red, green, blue = unpack_packed_rgb(packed_rgb)
        return blue > red and blue > green
    return False


def is_forest_tile(tile: tuple[int, int], terrain_type: int | None = None) -> bool:
    """森林 tile 统一判定（2.22）：pak terrain_type 有值 → 只按官方枚举（未逆明 →
    命中集暂空，逆向确认后补常量即全链生效）；无值（无 pak 程序化地图）→ False
    （空集回退明示：无 pak 零改动）。tile 参数与 is_road_tile 同签名保留（森林无
    空间回退规则，纯枚举判定）。"""
    if terrain_type is not None:
        return terrain_type in FOREST_TERRAIN_TYPES
    return False


class _PakTileView:
    """pak 网格 tile 的判定输入视图（water 旗标 + terrain_type + 高程 + 打包色）。"""

    __slots__ = ("elevation_m", "packed_rgb", "terrain_type", "water")

    def __init__(
        self,
        *,
        water: bool,
        terrain_type: int | None,
        elevation_m: float,
        packed_rgb: int | None,
    ) -> None:
        self.water = water
        self.terrain_type = terrain_type
        self.elevation_m = elevation_m
        self.packed_rgb = packed_rgb


def _water_tiles_from_rows(rows: Sequence[Sequence[_PakTileView]]) -> frozenset[tuple[int, int]]:
    """判定输入行表 → 水域 tile 集合（渲染层坐标 tile_x=col、tile_y=row）。"""
    tiles: set[tuple[int, int]] = set()
    for row_index, row in enumerate(rows):
        for col_index, view in enumerate(row):
            if is_water_tile(
                water_flag=view.water,
                terrain_type=view.terrain_type,
                elevation_m=view.elevation_m,
                packed_rgb=view.packed_rgb,
            ):
                tiles.add((col_index, row_index))
    return frozenset(tiles)


def water_tiles_from_grid(grid: object) -> frozenset[tuple[int, int]]:
    """pak TerrainGrid → 水域 tile 集合（渲染层注入源）。

    参数类型宽化（object + 鸭子协议）避免 domain → infrastructure 依赖倒置；
    tile 须提供 water/terrain_type/elevation/texture_id 四属性（mission_pak.TerrainTile）。
    """
    rows: list[list[_PakTileView]] = []
    for row in getattr(grid, "tiles", ()):
        views: list[_PakTileView] = []
        for tile in row:
            texture_id = getattr(tile, "texture_id", None)
            views.append(
                _PakTileView(
                    water=bool(getattr(tile, "water", False)),
                    terrain_type=getattr(tile, "terrain_type", None),
                    elevation_m=float(getattr(tile, "elevation", 0.0)),
                    packed_rgb=texture_id if texture_id is not None else None,
                )
            )
        rows.append(views)
    return _water_tiles_from_rows(rows)


def default_road_tiles() -> frozenset[tuple[int, int]]:
    """默认地图道路十字 tile 集合（组合根注入源；行 ROAD_ROW 全列 + 列 ROAD_COL 全行）。"""
    from pymc2.domain.entities.mech import MAP_TILES

    return frozenset(
        {(tile_x, ROAD_ROW) for tile_x in range(MAP_TILES)} | {(ROAD_COL, tile_y) for tile_y in range(MAP_TILES)}
    )


def forest_tiles_from_grid(grid: object) -> frozenset[tuple[int, int]]:
    """pak TerrainGrid → 森林 tile 集合（2.22 战斗层注入源，判定与 water 同构）。

    参数类型宽化（object + 鸭子协议）避免 domain → infrastructure 依赖倒置；tile 须提供
    terrain_type 属性（mission_pak.TerrainTile）。森林枚举未逆明 → 现恒空集（零改动）。
    """
    tiles: set[tuple[int, int]] = set()
    for row_index, row in enumerate(getattr(grid, "tiles", ())):
        for col_index, tile in enumerate(row):
            if is_forest_tile((col_index, row_index), getattr(tile, "terrain_type", None)):
                tiles.add((col_index, row_index))
    return frozenset(tiles)
