"""W9 M3 移动与地形扩展单测（W9_TEST_PLAN §2.2：U7-U16，10 例）。

设计（docs/W9_DESIGN_20261204.md §1 M3）：批 A 道路加速/散开 + 批 B JumpJet
三态状态机与 2.18 MutableElevationGrid 弹坑破坏（crater 不变量/边缘安全/重算回调）。
"""

from __future__ import annotations

import math
import random

import pytest

from pymc2.domain.elevation import ElevationGrid, MutableElevationGrid
from pymc2.domain.entities.mech import (
    JUMP_COOLDOWN_S,
    JUMP_MAX_TILES,
    MAP_TILES,
    MOVE_SPEED_PX_S,
    TILE_SIZE_PX,
    Faction,
    FireMode,
    JumpPhase,
    Mech,
    Weapon,
    WeaponType,
)
from pymc2.domain.save_game import build_save, restore_battle
from pymc2.domain.terrain_rules import is_road_tile
from pymc2.services.battle_service import BattleService
from pymc2.services.campaign_state import CampaignState
from pymc2.services.order_dispatcher import (
    _SPREAD_GRID,
    SPREAD_CELL_STEP_TILES,
    SPREAD_MIN_UNITS,
    OrderDispatcher,
)


def _tile_center(tile: tuple[int, int]) -> tuple[float, float]:
    return (tile[0] * TILE_SIZE_PX + TILE_SIZE_PX / 2, tile[1] * TILE_SIZE_PX + TILE_SIZE_PX / 2)


def _mech(mech_id: str, tile: tuple[int, int], faction: Faction = Faction.PLAYER) -> Mech:
    return Mech(mech_id, faction, *_tile_center(tile), weapon=Weapon("ppc", 25, 420.0, 2.0))


class _FixedRng:
    """固定随机源：random() 恒 value / uniform(a,b) 恒中点（确定性单发判定）。"""

    def __init__(self, value: float) -> None:
        self.value = value

    def random(self) -> float:
        return self.value

    def uniform(self, a: float, b: float) -> float:
        return (a + b) / 2


class TestRoadSpeed:
    def test_u7_road_multiplier_and_elevation_composition(self) -> None:
        """U7：道路 tile 速度 ×1.25（R10-③ 官方直源 49→61.25 基线 DOD）；高程加成乘法复合。"""
        road_tiles = frozenset({(6, 10), (7, 10)})
        # 基线（无道路集合）：flat 恒 MOVE_SPEED_PX_S px/s（存量公式）
        baseline = BattleService()
        baseline.add_mech(_mech("px-01", (6, 10)))
        assert baseline.move_mech("px-01", *_tile_center((8, 10)))
        baseline.tick(0.1)
        base_mech = baseline.get("px-01")
        assert base_mech is not None
        assert base_mech.x == pytest.approx(208.0 + MOVE_SPEED_PX_S * 0.1)

        # 道路：所在 tile ∈ road_tiles → ×1.25
        service = BattleService(road_tiles=road_tiles)
        service.add_mech(_mech("px-01", (6, 10)))
        assert service.move_mech("px-01", *_tile_center((8, 10)))
        service.tick(0.1)
        mech = service.get("px-01")
        assert mech is not None
        assert mech.x == pytest.approx(208.0 + MOVE_SPEED_PX_S * 1.25 * 0.1)  # 49→61.25 px/s（DOD）

        # 复合：道路 ×1.25 与上坡 ×1/1.5 同时生效（本帧将进入 1 级高程 tile）
        rows = [[0] * MAP_TILES for _ in range(MAP_TILES)]
        rows[10][7] = 1
        hills = BattleService(road_tiles=road_tiles, elevation=ElevationGrid(rows))
        hills.add_mech(_mech("px-01", (6, 10)))
        hills_mech = hills.get("px-01")
        assert hills_mech is not None
        hills_mech.x = 220.0  # 本帧推进将跨入 tile(7,10)（224px 边界）
        assert hills.move_mech("px-01", *_tile_center((8, 10)))
        hills.tick(0.1)
        assert hills_mech.x == pytest.approx(220.0 + MOVE_SPEED_PX_S * 1.25 / 1.5 * 0.1)


class TestRoadTileRule:
    def test_u8_is_road_tile_unified(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """U8：is_road_tile 统一判定——pak terrain_type 有值优先 / 无值十字回退。"""
        # 回退路径（无 pak / terrain_type 缺省）：默认地图道路十字
        assert is_road_tile((0, 10)) is True  # 行 10
        assert is_road_tile((25, 0)) is True  # 列 25
        assert is_road_tile((5, 5)) is False
        # pak 有值优先：非道路枚举 → 不回退十字（行 10 也不再判路）
        assert is_road_tile((5, 10), terrain_type=7) is False
        # pak 枚举命中官方道路码 → 判路（枚举集逆向确认后全链生效的路径）
        import pymc2.domain.terrain_rules as terrain_rules

        monkeypatch.setattr(terrain_rules, "ROAD_TERRAIN_TYPES", frozenset({7}))
        assert is_road_tile((5, 5), terrain_type=7) is True
        assert is_road_tile((5, 5), terrain_type=8) is False


class TestBoxSelectSpread:
    def test_u9_spread_3x3_spacing_and_occupancy(self) -> None:
        """U9：4 单位散开后两两间距 ≥2 tile（DOD）；占位校验不重叠。"""
        service = BattleService()
        for index, tile in enumerate(((8, 10), (6, 10), (6, 8), (8, 8))):
            service.add_mech(_mech(f"px-{index + 1:02d}", tile))
        service.add_mech(_mech("ex-01", (10, 8), Faction.ENEMY))  # 占位校验：静态敌占 (10,8)
        dispatcher = OrderDispatcher()
        assert dispatcher.issue_move(("px-01", "px-02", "px-03", "px-04"), (10, 10), service) is True
        targets: dict[str, tuple[float, float] | None] = {}
        for index in range(1, 5):
            mech = service.get(f"px-{index:02d}")
            assert mech is not None
            targets[mech.id] = mech.move_target
        assert all(target is not None for target in targets.values())
        # 最近优先：px-01（距目标最近）恰得中心格
        assert targets["px-01"] == _tile_center((10, 10))
        # 两两间距 ≥ 2 tile（64px，格距构造性满足）
        points = [target for target in targets.values() if target is not None]
        for first in range(len(points)):
            for second in range(first + 1, len(points)):
                dist = math.hypot(points[first][0] - points[second][0], points[first][1] - points[second][1])
                assert dist >= 2 * TILE_SIZE_PX
        # 占位校验：无单位被派往静态敌占据的 (10,8)；落点互异（不重叠）
        assert _tile_center((10, 8)) not in points
        assert len(set(points)) == len(points)

    def test_u9_spread_grid_geometry_is_two_tile_pitch(self) -> None:
        """U9 补充锚点：3×3 格位偏移恒 2 tile 格距、近目标优先序确定。"""
        assert len(_SPREAD_GRID) == 9
        assert _SPREAD_GRID[0] == (0, 0)  # 中心最近优先
        for dx, dy in _SPREAD_GRID[1:]:
            assert (dx, dy) != (0, 0)
            assert dx % SPREAD_CELL_STEP_TILES == 0 and dy % SPREAD_CELL_STEP_TILES == 0
        assert SPREAD_MIN_UNITS == 3  # 散开生效下限（2 单位保存量堆叠回归钉）


class TestSpreadDegenerate:
    def test_u10_spread_more_than_nine_units_linear_extension(self) -> None:
        """U10：单位数 >9 → 网格外沿 +x 线性补位不崩溃（落点互异、全部钳图内）。"""
        service = BattleService()
        spawn_tiles = (
            (6, 6),
            (8, 6),
            (6, 8),
            (8, 8),
            (10, 6),
            (10, 8),
            (6, 4),
            (8, 4),
            (10, 4),
            (12, 6),
            (12, 8),
            (14, 6),
        )
        ids = tuple(f"px-{index + 1:02d}" for index in range(len(spawn_tiles)))
        for index, tile in enumerate(spawn_tiles):
            service.add_mech(_mech(ids[index], tile))
        dispatcher = OrderDispatcher()
        assignments = dispatcher.spread_assignments(ids, (20, 10), service)
        assert len(assignments) == 12
        points = [point for _uid, point in assignments]
        assert len(set(points)) == 12  # 落点互异（占位/已用格去重不重叠）
        for point in points:
            tile = (int(point[0]) // TILE_SIZE_PX, int(point[1]) // TILE_SIZE_PX)
            assert 0 <= tile[0] < MAP_TILES and 0 <= tile[1] < MAP_TILES  # 补位钳制图内
        # 全员指令下发生效（12 单位 ≥ SPREAD_MIN_UNITS 散开路径）
        assert dispatcher.issue_move(ids, (20, 10), service) is True


class TestJumpJet:
    def test_u11_jump_parabola_states_cooldown_and_distance_cap(self) -> None:
        """U11：位移 ≤4 tile；起/落 ≥2 帧状态（三态机）；冷却 5s 生效。"""
        service = BattleService()
        service.add_mech(_mech("px-01", (6, 10)))
        mech = service.get("px-01")
        assert mech is not None
        # 位移 >4 tile（6→12 = 6 tile）拒绝且零副作用
        assert service.jump_mech("px-01", *_tile_center((12, 10))) is False
        assert mech.jump_phase is JumpPhase.NONE
        assert mech.jump_cd_remaining == 0.0
        # 合法 3 tile 起跳 → TAKEOFF，冷却写入，移动目标互斥为空
        assert service.jump_mech("px-01", *_tile_center((9, 10))) is True
        assert mech.jump_phase is JumpPhase.TAKEOFF
        assert mech.jump_cd_remaining == pytest.approx(JUMP_COOLDOWN_S)
        assert mech.move_target is None
        # 起跳 ≥2 帧：首帧（1/60s）后仍在 TAKEOFF（JUMP_TAKEOFF_S=0.05s = 3 帧@60fps）
        service.tick(1 / 60)
        assert mech.jump_phase is JumpPhase.TAKEOFF
        # 滞空：AIRBORNE、抛物线高度 >0、位移朝落点
        for _ in range(4):
            service.tick(1 / 60)
        assert mech.jump_phase is JumpPhase.AIRBORNE
        assert mech.jump_height_px > 0.0
        assert mech.x > _tile_center((6, 10))[0]
        # 落地收口：吸附落点（≤4 tile 位移构造性满足）、高度归零、三态归 NONE
        while mech.jump_phase is not JumpPhase.NONE:
            service.tick(1 / 60)
        assert (mech.x, mech.y) == _tile_center((9, 10))
        assert mech.jump_height_px == 0.0
        # 冷却生效：期内再跳拒绝；冷却走完（300 帧 + 1）恢复可跳
        assert service.jump_mech("px-01", *_tile_center((12, 10))) is False
        for _ in range(int(JUMP_COOLDOWN_S * 60) + 1):
            service.tick(1 / 60)
        assert service.jump_mech("px-01", *_tile_center((12, 10))) is True

    def test_u12_jump_invalid_landing_rejected_zero_side_effects(self) -> None:
        """U12：高差超限/落点占用/移动互斥 → 拒绝且零副作用（不写冷却不改状态）。"""
        # 高差超限：落点 3 级 vs 当前 0 级（Δ=3 > CLIMB_MAX_DELTA）
        rows = [[0] * MAP_TILES for _ in range(MAP_TILES)]
        rows[10][9] = 3
        service = BattleService(elevation=ElevationGrid(rows))
        service.add_mech(_mech("px-01", (6, 10)))
        assert service.jump_mech("px-01", *_tile_center((9, 10))) is False
        mech = service.get("px-01")
        assert mech is not None
        assert mech.jump_phase is JumpPhase.NONE and mech.jump_cd_remaining == 0.0
        # 落点占用：静态敌占 (9,10)
        occupied = BattleService()
        occupied.add_mech(_mech("px-01", (6, 10)))
        occupied.add_mech(_mech("ex-01", (9, 10), Faction.ENEMY))
        assert occupied.jump_mech("px-01", *_tile_center((9, 10))) is False
        # 互斥路由：移动中不可跳；跳跃中不可移动
        moving = BattleService()
        moving.add_mech(_mech("px-01", (6, 10)))
        assert moving.move_mech("px-01", *_tile_center((8, 10))) is True
        assert moving.jump_mech("px-01", *_tile_center((9, 10))) is False
        jumping = BattleService()
        jumping.add_mech(_mech("px-01", (6, 10)))
        assert jumping.jump_mech("px-01", *_tile_center((9, 10))) is True
        assert jumping.move_mech("px-01", *_tile_center((8, 10))) is False
        # jump_toward 方向入口：超距目标自动截短 ≤4 tile（零越权位移）
        toward = BattleService()
        toward.add_mech(_mech("px-01", (6, 10)))
        assert toward.jump_toward("px-01", (20, 10)) is True  # 14 tile 目标 → 截短
        jumper = toward.get("px-01")
        assert jumper is not None
        assert jumper._jump_start == _tile_center((6, 10))
        displacement = math.hypot(jumper._jump_target[0] - jumper.x, jumper._jump_target[1] - jumper.y)
        assert displacement / TILE_SIZE_PX <= JUMP_MAX_TILES


class TestJumpJetOrderMutex:
    """T-B D6 跳跃互斥与占位动态（TECH_DEBT_PLAN 批 T-B；crater 同帧一致先例口径）。"""

    def test_jump_phase_fire_blocked_zero_side_effects(self) -> None:
        """跳跃三态期（起跳/滞空/落地）禁开火：拒绝零副作用（无弹丸/零产热/不写冷却）。"""
        service = BattleService()
        service.add_mech(_mech("px-01", (6, 10)))
        service.add_mech(_mech("ex-01", (7, 10), Faction.ENEMY))
        jumper = service.get("px-01")
        enemy = service.get("ex-01")
        assert jumper is not None and enemy is not None
        enemy.fire_mode = FireMode.HOLD  # 敌静默：隔离观察对象自身的开火拒绝
        assert service.jump_mech("px-01", *_tile_center((9, 10))) is True
        seen: set[JumpPhase] = set()
        while jumper.jump_phase is not JumpPhase.NONE:
            seen.add(jumper.jump_phase)
            assert service.fire_at("px-01", "ex-01") is False  # 三态全程拒绝
            service.tick(1 / 60)
        assert seen == {JumpPhase.TAKEOFF, JumpPhase.AIRBORNE, JumpPhase.LANDING}
        assert service.projectiles == []  # 无弹丸（弹未出膛）
        assert jumper.heat.heat == 0.0  # 零产热
        assert jumper.weapon.cd_remaining == 0.0  # 不写冷却
        # 落地冷却走完后开火恢复（互斥仅限跳跃期，存量语义不变）
        for _ in range(int(JUMP_COOLDOWN_S * 60) + 1):
            service.tick(1 / 60)
        assert service.fire_at("px-01", "ex-01") is True

    def test_jump_occupancy_reserve_release_same_frame(self) -> None:
        """滞空期起跳格/落点格整段保留（防穿越）：他机落点冲突拒绝 + 保留格硬阻挡 +
        落地收口帧翻转（起跳格释放/落点格转常规占用，同帧一致无空窗）。"""
        service = BattleService()
        service.add_mech(_mech("px-01", (6, 10)))
        service.add_mech(_mech("px-02", (6, 9)))  # 观察者：驶向起跳格（6,10）
        service.add_mech(_mech("px-03", (14, 10)))  # 第二跳机：保留格冲突观察
        jumper = service.get("px-01")
        watcher = service.get("px-02")
        second = service.get("px-03")
        assert jumper is not None and watcher is not None and second is not None
        assert service.jump_mech("px-01", *_tile_center((9, 10))) is True
        # 滞空期：他机落点撞保留格（起跳格/落点格）→ 拒绝零副作用（落地结算前置校验）
        assert service.jump_mech("px-03", *_tile_center((9, 10))) is False
        assert service.jump_mech("px-03", *_tile_center((6, 10))) is False
        assert second.jump_phase is JumpPhase.NONE and second.jump_cd_remaining == 0.0
        # 保留格硬阻挡：观察者跨界帧冻结（整个滞空期位置不越过起跳格北界）
        assert service.move_mech("px-02", *_tile_center((6, 10))) is True
        boundary_y = 10 * TILE_SIZE_PX  # tile (6,10) 北界 y=320
        while jumper.jump_phase is not JumpPhase.NONE:
            service.tick(1 / 60)
            assert watcher.y < boundary_y  # 防穿越：滞空全程不入保留格
        # 落地收口：落点格由保留转常规占用（landed 机甲 static 路径，同帧无缝）
        assert (jumper.x, jumper.y) == _tile_center((9, 10))
        assert jumper.tile == (9, 10)
        # 起跳格释放：观察者恢复行进并驶入 (6,10)（占位翻转断言）
        for _ in range(120):
            service.tick(1 / 60)
            if watcher.move_target is None:
                break
        assert watcher.move_target is None and watcher.tile == (6, 10)
        # 落点格常规占用：他机跳跃落点撞已落地机甲 → 拒绝（jump_mech 存量口径）
        assert service.jump_mech("px-03", *_tile_center((9, 10))) is False

    def test_jump_mid_air_save_roundtrip_no_crash(self) -> None:
        """滞空期存读往返：跳跃态不入档（fall 同款口径）——读档三态归 NONE、位置为
        存档瞬间插值位、后续 tick 零异常（占位快照回归 static 常规路径）。"""
        service = BattleService()
        service.add_mech(_mech("px-01", (6, 10)))
        jumper = service.get("px-01")
        assert jumper is not None
        assert service.jump_mech("px-01", *_tile_center((9, 10))) is True
        while jumper.jump_phase is not JumpPhase.AIRBORNE:
            service.tick(1 / 60)
        save = build_save(service, CampaignState(campaign_id="t"), random.Random(1))
        loaded_service = restore_battle(save, random.Random(1))
        loaded = loaded_service.get("px-01")
        assert loaded is not None
        assert loaded.jump_phase is JumpPhase.NONE  # 跳跃态不入档（读档即收口）
        assert (loaded.x, loaded.y) == (jumper.x, jumper.y)  # 插值位置随档
        loaded_service.tick(1 / 60)  # 读档后 tick 零异常
        assert loaded.tile in ((6, 10), (7, 10), (8, 10), (9, 10))


class TestMutableTerrain:
    def test_u13_crater_center_and_radius_boundary(self) -> None:
        """U13：中心 tile 高程 -1 级钳 0（LRM-20 DOD）；半径边界逐 tile 降级。"""
        grid = MutableElevationGrid([[2] * MAP_TILES for _ in range(MAP_TILES)])
        assert grid.crater((20, 20)) == 9  # 半径 1 → 3×3 邻域全降
        for tile_y in (19, 20, 21):
            for tile_x in (19, 20, 21):
                assert grid.elevation_at((tile_x, tile_y)) == 1
        assert grid.elevation_at((22, 20)) == 2  # 半径外不变
        assert grid.elevation_at((18, 18)) == 2
        # 半径 0：仅中心；逐次 -1 级（不越级）
        single = MutableElevationGrid([[3] * MAP_TILES for _ in range(MAP_TILES)])
        assert single.crater((10, 10), radius=0) == 1
        assert single.elevation_at((10, 10)) == 2
        assert single.elevation_at((11, 10)) == 3
        single.crater((10, 10), radius=0)
        assert single.elevation_at((10, 10)) == 1

    def test_u14_crater_invariants_los_same_frame_and_save_snapshot(self) -> None:
        """U14：破坏后 occupancy/LOS 同帧一致（LOS 实时读数组）；elevation 数组即存档快照。"""
        rows = [[0] * MAP_TILES for _ in range(MAP_TILES)]
        rows[10][7] = 1  # 遮挡 tile：视线高 1.0 → 1 ≥ 1 挡
        grid = MutableElevationGrid(rows)
        assert grid.has_line_of_sight((5, 10), (9, 10)) is False
        assert grid.crater((7, 10), radius=0) == 1
        assert grid.elevation_at((7, 10)) == 0
        assert grid.has_line_of_sight((5, 10), (9, 10)) is True  # 同帧 LOS 一致（实时读数组）
        # occupancy 不消费高程（占位快照每帧重建）——crater 后战局 tick 语义不变
        service = BattleService(elevation=grid)
        service.add_mech(_mech("px-01", (5, 10)))
        service.add_mech(_mech("ex-01", (9, 10), Faction.ENEMY))
        service.tick(1 / 60)  # 快照重建 + LOS 消费（锁定候选路径）零异常
        assert service.get("px-01") is not None
        # elevation 数组即存档快照：build_save 携带 crater 结果（零新字段）
        save = build_save(service, CampaignState(campaign_id="t"), random.Random(1))
        assert save.battle.elevation == [list(row) for row in grid.rows]
        assert save.battle.elevation[10][7] == 0

    def test_u15_crater_map_edge_and_zero_grid_safe(self) -> None:
        """U15：地图边缘越界 tile 跳过；全零网格安全零改动；高程钳 0 不为负。"""
        flat = MutableElevationGrid()  # 全零网格
        assert flat.crater((20, 20)) == 0
        assert flat.rows == ElevationGrid.flat().rows
        edge = MutableElevationGrid([[3] * MAP_TILES for _ in range(MAP_TILES)])
        assert edge.crater((0, 0)) == 4  # 越界 5 tile 跳过 → 仅图内 2×2 降级
        assert edge.elevation_at((0, 0)) == 2 and edge.elevation_at((1, 1)) == 2
        assert edge.elevation_at((2, 2)) == 3
        assert edge.elevation_at((-1, 0)) == 0  # 地图外平面延伸语义不变
        low = MutableElevationGrid([[1] * MAP_TILES for _ in range(MAP_TILES)])
        assert low.crater((20, 20)) == 9
        assert low.elevation_at((20, 20)) == 0  # 钳 0（不为负）
        assert low.crater((20, 20)) == 0  # 已全零区域再炸零改动

    def test_u16_crater_rebuild_callback_within_frame(self) -> None:
        """U16：MISSILE 弹丸落点触发 crater → rebuild 回调同一 tick 尾一次触发。"""
        # 注入固定 rng：齐射三发弹着点恒同（target 中心）→ 同 tile 同 tick 去重成立
        service = BattleService(
            rng=_FixedRng(0.0),
            elevation=MutableElevationGrid([[2] * MAP_TILES for _ in range(MAP_TILES)]),
        )
        # 机甲仅挂 MISSILE 武器（chassis 槽即武器池——多武器选择器首取就绪项）
        service.add_mech(
            Mech(
                "px-01",
                Faction.PLAYER,
                *_tile_center((6, 10)),
                weapon=Weapon("lrm", 10, 400.0, 0.0, wtype=WeaponType.MISSILE),
            )
        )
        service.add_mech(_mech("ex-01", (9, 10), Faction.ENEMY))
        calls: list[ElevationGrid] = []
        service.terrain_changed_hook = calls.append
        assert service.fire_at("px-01", "ex-01") is True
        assert len(service.projectiles) == 3  # MISSILE 三发齐射
        for _ in range(30):
            service.tick(1 / 60)
        assert len(calls) == 1  # 同 tile 齐射去重 → 重算回调单次（1 帧内触发）
        assert calls[0] is service.elevation
        assert service.elevation.elevation_at((9, 10)) == 1  # 弹着 tile -1 级
        assert service.elevation.elevation_at((8, 10)) == 1  # 半径内邻 tile 同降
        # 无新弹坑帧不再回调（dirty 单次消费）
        for _ in range(3):
            service.tick(1 / 60)
        assert len(calls) == 1
