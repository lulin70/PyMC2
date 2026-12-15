"""编辑器地图 → 可玩战局（C1，docs/MAP_EDITOR_DESIGN_20261215.md §3）。

JSON（presentation/editor.py 存取口径）→ BattleService（ElevationGrid 直构 +
单位放置）+ create_game 注入参数（mission_terrain 等价物——3D 渲染 pak 路径
消费：water_tiles 自动派生 + 地形 f32 网格）。

依赖方向：只读 domain（ElevationGrid/Faction/Mech/Weapon）；零 pak 依赖
（官方 pak 导出 = v2 留痕）。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from pymc2.domain.elevation import ElevationGrid
from pymc2.domain.entities.mech import Faction, Mech, Weapon
from pymc2.presentation.editor import EditorState, load_editor_map
from pymc2.services.battle_service import BattleService

if TYPE_CHECKING:
    from pymc2.domain.systems.ballistic import ShotRng
    from pymc2.infrastructure.mission_pak import MissionTerrain, WaterParams

_EDITOR_WEAPON_DAMAGE = 18  # 编辑器缺省武器（create_m2_battle ppc/mlaser 同域）
_EDITOR_WEAPON_RANGE = 400.0
_EDITOR_WEAPON_CD = 2.0
_EDITOR_UNIT_ID_LIMIT = 24  # 单位上限（性能/可玩性口径——builder 校验）


class EditorMapError(ValueError):
    """编辑器地图构建失败（无单位、单位超限、chassis 为空）。"""


@dataclass(frozen=True)
class EditorMapBattle:
    """编辑器战局构建结果（service + create_game 注入参数——main 组合根消费）。

    mission_terrain = MissionTerrain 等价物（tile 级高程 ×64wu + 水域旗标——
    3D 渲染 pak 路径消费：water_tiles 自动派生 + 地形 f32 网格；mission_crop
    (0,0) 全图 = 逻辑层原生域）。"""

    service: BattleService
    mission_terrain: MissionTerrain
    water_tiles: frozenset[tuple[int, int]]
    water_params: WaterParams | None  # v1 恒 None（3D 走 tile 集回退口径——§3 schema water v2 接）


def build_battle_from_editor(
    path: Path,
    *,
    rng: ShotRng | None = None,
    state: EditorState | None = None,
) -> EditorMapBattle:
    """编辑器 JSON → 可玩战局（试玩闭环 §5 DOD）。

    state 提供时直用（编辑器内即时试玩——跳过 load）；否则从 path 加载。
    软校验（复刻缺失回退原则）：空 chassis 拒绝；未知 chassis 优雅回退程序化
    绘制（renderer _mech_meshes 负缓存 → 逻辑层照常可玩）。"""
    from pymc2.infrastructure.mission_pak import WaterParams

    loaded = load_editor_map(path) if state is None else state
    if len(loaded.units) == 0:
        raise EditorMapError("编辑器地图无单位（至少放置 1 个单位）")
    if len(loaded.units) > _EDITOR_UNIT_ID_LIMIT:
        raise EditorMapError(f"单位超限：{len(loaded.units)} > {_EDITOR_UNIT_ID_LIMIT}")
    grid = ElevationGrid(loaded.elevation)
    limit_px = loaded.size * 32.0
    service = BattleService(rng=rng)  # type: ignore[arg-type]
    for unit in loaded.units:
        chassis = unit.chassis.strip()
        if not chassis:
            raise EditorMapError("chassis 为空（放置单位需指定底盘）")
        faction = Faction.ENEMY if unit.faction == "enemy" else Faction.PLAYER
        x = min(max(unit.x, 8.0), limit_px - 8.0)
        y = min(max(unit.y, 8.0), limit_px - 8.0)
        mech = Mech(
            unit.id,
            faction,
            x,
            y,
            weapon=Weapon(chassis, _EDITOR_WEAPON_DAMAGE, _EDITOR_WEAPON_RANGE, _EDITOR_WEAPON_CD),
        )
        mech.heading = int(unit.heading) % 16  # P4 朝向桶域（编辑器放置朝向）
        service.add_mech(mech)
    service.elevation = grid
    water_params = WaterParams(elevation_wu=50.0)
    return EditorMapBattle(
        service=service,
        mission_terrain=_editor_mission_terrain(loaded),
        water_tiles=_water_tile_set(loaded),
        water_params=water_params,
    )


def _editor_mission_terrain(loaded: EditorState) -> MissionTerrain:
    """编辑器状态 → MissionTerrain 等价物（惰性导入防环——renderer3d 侧消费：
    elevation wu = tile 级 ×64（16px/级 ÷ WU_TO_PX 0.25））。"""
    from pymc2.infrastructure.mission_pak import MissionTerrain, TerrainGrid, TerrainTile

    size = loaded.size
    tiles = tuple(
        tuple(
            TerrainTile(
                elevation=float(loaded.elevation[r][c] * 64.0),
                texture_id=None,
                terrain_type=None,
                water=(r, c) in loaded.water_tiles,
                shadow=False,
            )
            for c in range(size)
        )
        for r in range(size)
    )
    return MissionTerrain(terrain=TerrainGrid(vertices_per_side=size + 1, tiles=tiles), objects=())


def _water_tile_set(loaded: EditorState) -> frozenset[tuple[int, int]]:
    """水域 tile 集（(col, row) mesh 约定——water_tiles_from_grid 同源口径）。"""
    return frozenset((c, r) for r, c in loaded.water_tiles)


def tile_center(tile: tuple[int, int]) -> tuple[float, float]:
    """tile 中心世界坐标（编辑器放置语义——create_m2_battle _tile_center 同式）。"""
    row, col = tile
    return (col * 32.0 + 16.0, row * 32.0 + 16.0)
