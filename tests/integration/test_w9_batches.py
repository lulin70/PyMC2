"""W9 批 A/B/C 集成测试（W9_TEST_PLAN §3：批 A I1/I2/I3/I5 + 批 B I6/I8 + 批 C I4/I7/I9/I10/I11/I12）。

- I1 空格仲裁：结算 overlay 路径先于暂停路由（互斥零串扰，M2 风险钉）；
- I2 暂停批量指令：3 指令入缓冲 → 恢复逐帧出队保序；暂停期 tick 冻结（DOD）；
- I3 编队创建召回：Ctrl+1 存 ID 集 → 按 1 全选一致；Ctrl 态不清框选（DOD）；
- I5 批 A 性能：水域 + 热量 + 弹着标记满载 40 单位 P95 ≤33ms（分批复测条件）；
- I6 批 B 性能：雷达 + 破坏 + 森林满载 40 单位 P95 ≤33ms（分批复测条件）；
- I8 破坏存读往返：crater 后快存快读 elevation 一致；LOS 判定恒等（批 B 主题）；
- I4 简报三区块：缩略/情报/目标呈现 + 空格确认进战斗（2.33，FR-C5）；
- I7 批 C 性能：16 朝向 + Fall + UV 满载 40 单位 P95 ≤33ms（分批复测条件）；
- I9 新字段旧档兼容：inventory/formations 缺键默认值加载（FR-D3）；
- I10 Fall 后残骸链：存量 destroy 残骸像素断言零破坏 + Fall→残骸/火焰链路（2.20）；
- I11 散开×让路共存：散开落点不触发让路死锁（超时阀语义不变）；
- I12 C-Bills 全链：面板/结算/简报三处展示一致；refit 消费路径正常（2.32）。
"""

from __future__ import annotations

import random
import time
from collections.abc import Iterator

import pygame
import pytest

import pymc2.main as main_module
from pymc2.domain.elevation import MutableElevationGrid
from pymc2.domain.entities.mech import (
    FALL_DURATION_S,
    MAP_TILES,
    Faction,
    FireMode,
    Mech,
    Weapon,
    WeaponType,
)
from pymc2.domain.orders.tactical_order import OrderOrigin, OrderType
from pymc2.domain.save_game import SaveGame, build_save, restore_battle
from pymc2.domain.scripting.objective import Objective, ObjectiveSet, ObjectiveType
from pymc2.domain.systems.ballistic import Projectile
from pymc2.infrastructure.mission_pak import MissionTerrain, TerrainGrid, TerrainTile
from pymc2.presentation.particles import PARTICLE_LIMIT
from pymc2.presentation.renderer import (
    _WRECK_COLOR,
    MINIMAP_SIZE_PX,
    WINDOW_HEIGHT_PX,
    WINDOW_WIDTH_PX,
    currency_slot_text,
)
from pymc2.presentation.tactical_hud import world_to_minimap
from pymc2.services.battle_service import BattleService, create_m2_battle, create_m3_battle
from pymc2.services.campaign_state import C_BILLS, CampaignState, start_campaign
from pymc2.services.mission_chain import MISSION_CHAIN
from pymc2.services.refit_service import RefitService
from pymc2.services.sensor_service import DEFAULT_SENSOR_RADIUS_TILES

# briefing 区块配色（与 presentation/briefing.py 一致；私有常量不 import，test_v2 先例）
_BRIEFING_BG = (16, 20, 26)
_BRIEFING_BORDER = (110, 118, 128)
_BRIEFING_ENEMY = (235, 120, 100)


class StaticRng:
    """固定随机源（恒命中）：e2e 结果确定可回归。"""

    def __init__(self, value: float) -> None:
        self.value = value

    def random(self) -> float:
        return self.value

    def uniform(self, a: float, b: float) -> float:
        return (a + b) / 2


@pytest.fixture()
def screen() -> Iterator[pygame.Surface]:
    pygame.init()
    try:
        yield pygame.display.set_mode((WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX))
    finally:
        pygame.quit()


def _quiet_game(screen: pygame.Surface) -> main_module.Game:
    """全员 HOLD（自动交战静默）的交互战局：焦点在指令路由而非交战噪声。"""
    service = create_m2_battle(rng=StaticRng(0.0))
    for mech in service.mechs.values():
        mech.fire_mode = FireMode.HOLD
    return main_module.create_game(screen, service=service)


def _post_key(key: int, mod: int = 0) -> None:
    pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=key, mod=mod))


def _post_right_click(x: int, y: int) -> None:
    pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=(x, y), button=3))
    pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONUP, pos=(x, y), button=3))


class TestSpaceArbitration:
    def test_i1_settlement_space_continues_battle_space_pauses(self, screen: pygame.Surface) -> None:
        """I1：结算态空格=继续（独立循环先消费）；战局态空格=暂停切换；互斥零串扰。"""
        game = _quiet_game(screen)
        # 结算 overlay：空格 → _show_settlement 立即返回（继续），paused 不受扰
        # （R9 防误触守卫测试用 0 帧口径——生产缺省 24 帧冷却见 test_settlement_flow）
        _post_key(pygame.K_SPACE)
        main_module._show_settlement(
            game, "MISSION FAILED", ("PRESS SPACE",), pygame.time.Clock(), timeout_s=5.0, misconfirm_guard_frames=0
        )
        assert game.running is True
        assert game.paused is False
        # 战局态：空格切换暂停，再切恢复
        _post_key(pygame.K_SPACE)
        main_module.run_frame(game, 1 / 60)
        assert game.paused is True
        _post_key(pygame.K_SPACE)
        main_module.run_frame(game, 1 / 60)
        assert game.paused is False


class TestPauseCommandBuffer:
    def test_i2_pause_freezes_tick_and_drains_buffer_in_order(self, screen: pygame.Surface) -> None:
        """I2：暂停 3 指令入缓冲 → 恢复逐帧出队保序（每帧 1 条）；tick 冻结断言。"""
        game = _quiet_game(screen)
        game.service.selected_ids = ["px-01", "px-02"]
        # 未暂停先下发一次移动（px-01 起点在道路走廊，移动中便于观察冻结）
        _post_right_click(592, 336)
        main_module.run_frame(game, 1 / 60)
        px01 = game.service.get("px-01")
        assert px01 is not None and px01.move_target is not None
        # 暂停 → 连续 5 帧 tick 冻结（位置/弹丸不变）
        _post_key(pygame.K_SPACE)
        main_module.run_frame(game, 1 / 60)
        assert game.paused is True
        frozen = {uid: (mech.x, mech.y) for uid, mech in game.service.mechs.items()}
        projectile_count = len(game.service.projectiles)
        for _ in range(5):
            main_module.run_frame(game, 1 / 60)
        assert {uid: (mech.x, mech.y) for uid, mech in game.service.mechs.items()} == frozen
        assert len(game.service.projectiles) == projectile_count
        # 暂停期 3 条批量移动指令 → 全部入缓冲（不下发）
        buffered_targets = [(400, 336), (464, 400), (528, 464)]
        for x, y in buffered_targets:
            _post_right_click(x, y)
            main_module.run_frame(game, 1 / 60)
        assert len(game.command_buffer) == 3
        assert all(order.order_type is OrderType.MOVE_TO_POINT for order in game.command_buffer)
        assert all(order.origin is OrderOrigin.PLAYER for order in game.command_buffer)
        buffered_snapshot = list(game.command_buffer)
        # 恢复：逐帧出队（每帧 1 条，保序）
        _post_key(pygame.K_SPACE)
        main_module.run_frame(game, 1 / 60)
        assert game.paused is False
        assert len(game.command_buffer) == 2  # 第 1 帧只出队 1 条
        player_moves = [
            order
            for order in game.dispatcher.order_log
            if order.origin is OrderOrigin.PLAYER and order.order_type is OrderType.MOVE_TO_POINT
        ]
        assert player_moves[-1] is buffered_snapshot[0]  # 保序：先缓冲先执行
        main_module.run_frame(game, 1 / 60)
        main_module.run_frame(game, 1 / 60)
        assert game.command_buffer == []
        player_moves = [
            order
            for order in game.dispatcher.order_log
            if order.origin is OrderOrigin.PLAYER and order.order_type is OrderType.MOVE_TO_POINT
        ]
        assert player_moves[-3:] == buffered_snapshot
        # tick 恢复推进：机甲位置已离开冻结快照
        assert any((mech.x, mech.y) != frozen[uid] for uid, mech in game.service.mechs.items())


class TestFormationHotkeys:
    def test_i3_ctrl_digit_creates_and_digit_recalls(self, screen: pygame.Surface) -> None:
        """I3：Ctrl+1 存 ID 集 → 按 1 全选一致（DOD）；Ctrl 态不清框选。"""
        game = _quiet_game(screen)
        game.service.selected_ids = ["px-01", "px-02"]
        _post_key(pygame.K_1, mod=pygame.KMOD_CTRL)
        main_module.run_frame(game, 1 / 60)
        assert game.formations[1] == ["px-01", "px-02"]
        assert game.service.selected_ids == ["px-01", "px-02"]  # Ctrl 态不清框选
        # 模拟点击空地清空选择 → 裸数字召回全选
        game.service.selected_ids = []
        _post_key(pygame.K_1)
        main_module.run_frame(game, 1 / 60)
        assert game.service.selected_ids == ["px-01", "px-02"]
        # 未定义编队不动现选
        _post_key(pygame.K_9)
        main_module.run_frame(game, 1 / 60)
        assert game.service.selected_ids == ["px-01", "px-02"]


class TestBatchAPerformance:
    def test_i5_water_heat_marker_40_units_p95_under_33ms(self, screen: pygame.Surface) -> None:
        """I5：水域 + 热量 + 弹着标记满载 40 单位 P95 ≤33ms（分批复测条件）。"""
        service = BattleService(rng=random.Random(11))
        for index in range(20):
            service.add_mech(
                Mech(
                    f"pp-{index:02d}",
                    Faction.PLAYER,
                    150.0 + (index % 5) * 24.0,
                    120.0 + (index // 5) * 96.0,
                    hull=120,
                    weapon=Weapon("gun", 4, 600.0, 0.12),
                )
            )
            service.add_mech(
                Mech(
                    f"ee-{index:02d}",
                    Faction.ENEMY,
                    550.0 + (index % 5) * 24.0,
                    120.0 + (index // 5) * 96.0,
                    hull=120,
                    weapon=Weapon("gun", 4, 600.0, 0.12),
                )
            )
        for mech in service.mechs.values():
            mech.fire_mode = FireMode.HOLD  # 静默战局：焦点在动画满载成本
            mech.heat.add_heat(50.0)  # 热量条 lerp 200ms 全员活跃
        overloaded = service.get("pp-00")
        assert overloaded is not None
        overloaded.heat.add_heat(50.0)  # 触顶 100 → shutdown 闪烁（frame_loop 2Hz）
        service.selected_ids = ["pp-01"]
        mover = service.get("pp-01")
        assert mover is not None
        assert service.move_mech("pp-01", 200.0, 48.0)  # 移动中（穿过水域行 0-2 附近）

        # 合成 pak 地形：行 0-2 共 120 个 water 旗标 tile（水域动画满载）
        tiles = tuple(
            tuple(TerrainTile(elevation=0.0, texture_id=None, terrain_type=None, water=row < 3) for _ in range(40))
            for row in range(40)
        )
        water_terrain = MissionTerrain(terrain=TerrainGrid(vertices_per_side=41, tiles=tiles), objects=())
        renderer = main_module.Renderer(screen, mission_terrain=water_terrain, elevation=service.elevation)
        game = main_module.Game(screen=screen, service=service, renderer=renderer)
        game.renderer.set_particle_layer(game.fx)
        # 弹着标记满载：fade_marker（200ms 淡出）与 dust 并存填满粒子池
        pool = game.fx.pool
        for i in range(PARTICLE_LIMIT):
            pool.spawn(
                "fade_marker" if i % 2 == 0 else "dust",
                100.0 + (i % 40) * 26.0,
                100.0 + (i // 40) * 40.0,
                0.0 if i % 2 == 0 else 8.0,
                0.0 if i % 2 == 0 else 6.0,
                9.9,
                10.0 if i % 2 == 0 else 3.0,
            )
        assert pool.count_kind("fade_marker") > 0 and pool.count_kind("dust") > 0

        samples: list[float] = []
        for round_index in range(105):  # 前 5 帧预热（一次性烘焙不入样）
            if round_index < 5:
                main_module.run_frame(game, 1 / 60)
                continue
            start = time.perf_counter()
            main_module.run_frame(game, 1 / 60)
            samples.append((time.perf_counter() - start) * 1000.0)
        samples.sort()
        p95 = samples[int(0.95 * len(samples))]
        average = sum(samples) / len(samples)
        print(f"\n[frame-budget] W9-A 40 units + water/heat/marker: avg={average:.3f}ms P95={p95:.3f}ms (budget 33ms)")
        assert p95 <= 33.0, f"P95={p95:.2f}ms > 33ms（FR-D2 分批复测）"


class _MissRng(random.Random):
    """定向失弹 rng：random() 恒 1.0（必失）、uniform 恒中点（散布可预计算）。

    继承 random.Random——getstate/setstate 天然可用（I8 存档往返）。"""

    def random(self) -> float:
        return 1.0

    def uniform(self, a: float, b: float) -> float:
        return (a + b) / 2


def _tile_center(tile: tuple[int, int]) -> tuple[float, float]:
    return (tile[0] * 32 + 16, tile[1] * 32 + 16)


class TestBatchBPerformance:
    def test_i6_radar_crater_forest_40_units_p95_under_33ms(self, screen: pygame.Surface) -> None:
        """I6：雷达（逐帧 detect+LOS）+ 地形破坏（非 flat 高程 LOS/让路重算）+ 森林
        集合满载 40 单位 P95 ≤33ms（FR-D2 分批复测条件；默认 UV barycentric 路径同帧覆盖）。"""
        # 预破坏非 flat 高程（LOS/占位/雷达逐帧重算满载）
        elevation = MutableElevationGrid([[2] * MAP_TILES for _ in range(MAP_TILES)])
        elevation.crater((20, 20), radius=4)
        elevation.crater((10, 16), radius=3)
        elevation.crater((30, 22), radius=3)
        forest_tiles = frozenset((tile_x, tile_y) for tile_x in range(2, 14) for tile_y in (4, 5, 6))
        service = BattleService(rng=random.Random(23), elevation=elevation, forest_tiles=forest_tiles)
        for index in range(20):
            service.add_mech(
                Mech(
                    f"pp-{index:02d}",
                    Faction.PLAYER,
                    150.0 + (index % 5) * 24.0,
                    120.0 + (index // 5) * 96.0,
                    hull=120,
                    weapon=Weapon("gun", 4, 600.0, 0.12),
                )
            )
            service.add_mech(
                Mech(
                    f"ee-{index:02d}",
                    Faction.ENEMY,
                    550.0 + (index % 5) * 24.0,
                    120.0 + (index // 5) * 96.0,
                    hull=120,
                    weapon=Weapon("gun", 4, 600.0, 0.12),
                )
            )
        for mech in service.mechs.values():
            mech.fire_mode = FireMode.HOLD  # 静默战局：焦点在感知/破坏/森林满载成本
        service.selected_ids = ["pp-01", "pp-02"]
        assert service.move_mech("pp-01", 200.0, 48.0)  # 移动中（非 flat 高程让路/爬升预测满载）
        assert service.move_mech("pp-02", 260.0, 150.0)

        renderer = main_module.Renderer(screen, elevation=service.elevation)
        game = main_module.Game(screen=screen, service=service, renderer=renderer)
        game.renderer.set_particle_layer(game.fx)
        service.terrain_changed_hook = renderer.rebuild_terrain  # 2.18 破坏重算回调（create_game 同款接线）
        game.renderer.sensor_radius_tiles = DEFAULT_SENSOR_RADIUS_TILES  # 雷达三态逐帧满载
        # 破坏触发路径满载：warmup 期一发 MISSILE 落点（crater → rebuild_terrain 一次）
        service.projectiles.append(
            Projectile(
                attacker_id="pp-00",
                target_id="ee-00",
                x=200.0,
                y=336.0,
                impact_x=592.0,
                impact_y=336.0,
                damage=0,
                will_hit=False,
                speed_px_s=4000.0,
                wtype=WeaponType.MISSILE,
            )
        )
        terrain_before = renderer._terrain
        for _ in range(6):  # 弹丸到达 + 破坏重算（一次性开销不入采样）
            main_module.run_frame(game, 1 / 60)
        assert renderer._terrain is not terrain_before  # rebuild 帧内触发（U16 集成口径）
        assert service.elevation.elevation_at((18, 10)) == 1  # 弹着 tile (18,10) -1 级

        samples: list[float] = []
        for round_index in range(105):  # 前 5 帧预热（一次性烘焙不入样）
            if round_index < 5:
                main_module.run_frame(game, 1 / 60)
                continue
            start = time.perf_counter()
            main_module.run_frame(game, 1 / 60)
            samples.append((time.perf_counter() - start) * 1000.0)
        samples.sort()
        p95 = samples[int(0.95 * len(samples))]
        average = sum(samples) / len(samples)
        print(
            f"\n[frame-budget] W9-B 40 units + radar/crater/forest: avg={average:.3f}ms P95={p95:.3f}ms (budget 33ms)"
        )
        assert p95 <= 33.0, f"P95={p95:.2f}ms > 33ms（FR-D2 分批复测）"
        # 感知过滤功能锚点：远距敌（ee-19 距最近玩家 ≈13 tile > 5）minimap 敌点隐藏
        enemy = service.get("ee-19")
        assert enemy is not None
        origin = (8, screen.get_height() - MINIMAP_SIZE_PX - 8)  # 无面板回退槽位（D8）
        px, py = world_to_minimap(enemy.x, enemy.y)
        hidden_pixel = screen.get_at((origin[0] + px, origin[1] + py))[:3]
        assert hidden_pixel != (235, 75, 60) and hidden_pixel != (235, 165, 60)  # 红/雷达琥珀均不出现


class TestCraterSaveRoundtrip:
    def test_i8_crater_save_load_roundtrip_identity_and_rebuild(self, screen: pygame.Surface) -> None:
        """I8：crater 后快存快读 elevation 一致；LOS 判定恒等；rebuild_terrain 帧内触发。"""
        rows = [[0] * MAP_TILES for _ in range(MAP_TILES)]
        rows[12][12] = 1  # 遮挡 tile（视线高 1.0 → 1 ≥ 1 挡）
        service = BattleService(rng=_MissRng(1), elevation=MutableElevationGrid(rows))
        service.add_mech(
            Mech(
                "px-01",
                Faction.PLAYER,
                *_tile_center((10, 10)),
                weapon=Weapon("lrm", 10, 400.0, 0.0, wtype=WeaponType.MISSILE),
            )
        )
        service.add_mech(Mech("ex-01", Faction.ENEMY, *_tile_center((13, 12)), weapon=Weapon("mlaser", 15, 360.0, 2.5)))
        grid = service.elevation
        assert isinstance(grid, MutableElevationGrid)
        assert grid.has_line_of_sight((8, 12), (16, 12)) is False  # 破坏前 LOS 被挡
        game = main_module.create_game(screen, service=service)  # create_game 挂 terrain_changed_hook
        assert service.fire_at("px-01", "ex-01") is True  # LOS (10,10)→(13,12) 通；_MissRng 必失
        for mech in service.mechs.values():
            mech.fire_mode = FireMode.HOLD  # 静默：单发齐射落点确定性
        terrain_before = game.renderer._terrain
        for _ in range(40):
            main_module.run_frame(game, 1 / 60)
        assert game.renderer._terrain is not terrain_before  # 破坏重算 1 帧内触发
        # _MissRng 失弹散布 = target + (cosπ, sinπ)×28px → 弹着 tile (12,12)
        assert grid.elevation_at((12, 12)) == 0  # 1 → 0（-1 级钳 0 口径内）
        assert grid.has_line_of_sight((8, 12), (16, 12)) is True  # 破坏后 LOS 打通
        # 存读往返：elevation 快照一致（含破坏结果）；LOS/占位判定恒等；破坏语义可用
        save = build_save(service, CampaignState(campaign_id="t"), service._rng)
        loaded = restore_battle(SaveGame.from_dict(save.to_dict()), random.Random(5))
        assert isinstance(loaded.elevation, MutableElevationGrid)
        assert loaded.elevation.rows == grid.rows
        assert loaded.elevation.elevation_at((12, 12)) == 0
        assert loaded.elevation.has_line_of_sight((8, 12), (16, 12)) is True
        # W9 目检返工（缺陷 2）：读档后 crater 渐变观感恢复——留痕随档回填
        # （renderer _apply_crater_overlays 留痕集合非空，径向渐变按留痕重算）
        assert grid.crater_tiles  # 存档前留痕非空（弹着降级过 tile）
        assert loaded.elevation.crater_tiles == grid.crater_tiles
        assert loaded.elevation.crater_centers == grid.crater_centers


class TestBriefingFlow:
    def test_i4_briefing_three_blocks_confirm_into_battle(self, screen: pygame.Surface) -> None:
        """I4：缩略/情报/目标三区块呈现 + 空格确认进战斗；确认路径与暂停互斥（FR-C5）。"""
        game = _quiet_game(screen)
        state = CampaignState(campaign_id="t", requisition_points=45)
        objectives = ObjectiveSet(objectives=[Objective("obj-1", ObjectiveType.PRIMARY, "DESTROY ENEMY FORCE")])
        main_module._open_briefing(game, MISSION_CHAIN[0], objectives, state.requisition_points)
        assert game.screen_state == "briefing"
        # 三区块数据同源（情报 = 敌方 mech 表；目标 = ObjectiveSet；账本 = C-Bills）
        assert game.briefing.enemy_lines == ("ex-01  HULL 100%",)
        assert game.briefing.objective_lines == ("[PRI] DESTROY ENEMY FORCE",)
        assert game.briefing.c_bills == 45
        # 渲染三区块（面板/缩略区块/情报文字像素可辨）
        main_module.run_frame(game, 1 / 60)
        assert screen.get_at((640, 320))[:3] == _BRIEFING_BG
        assert screen.get_at((268, 140))[:3] == _BRIEFING_BORDER  # 缩略区块边框
        intel_pixels = [screen.get_at((x, y))[:3] for x in range(520, 760, 3) for y in range(150, 178, 2)]
        assert any(pixel[0] > 200 and pixel[1] < 160 for pixel in intel_pixels)  # 情报行文字（敌方红系）
        # 简报期战斗冻结（tick/AI 挂起）：位置/弹丸快照不变（30 帧 > R5 防误触
        # 冷却 24 帧——真实用户确认前总有停顿，测试同口径）
        frozen = {uid: (mech.x, mech.y) for uid, mech in game.service.mechs.items()}
        for _ in range(30):
            main_module.run_frame(game, 1 / 60)
        assert {uid: (mech.x, mech.y) for uid, mech in game.service.mechs.items()} == frozen
        # 空格 = 确认（先于暂停路由）：进 battle 且不触暂停；随后空格才走暂停路由
        _post_key(pygame.K_SPACE)
        main_module.run_frame(game, 1 / 60)
        assert game.screen_state == "battle"
        assert game.paused is False
        # 确认后战斗恢复：玩家指令照常下发（互动路径解冻）
        game.service.selected_ids = ["px-01"]
        _post_right_click(592, 336)
        main_module.run_frame(game, 1 / 60)
        px01 = game.service.get("px-01")
        assert px01 is not None and px01.move_target is not None
        _post_key(pygame.K_SPACE)
        main_module.run_frame(game, 1 / 60)
        assert game.paused is True  # 暂停路由在确认后照常（互斥零串扰）


class TestBatchCPerformance:
    def test_i7_heading_fall_uv_40_units_p95_under_33ms(self, screen: pygame.Surface) -> None:
        """I7：16 朝向 + Fall 倒地 + UV（默认 barycentric，bake 期口径）满载 40 单位
        P95 ≤33ms（FR-D2 分批复测条件；行走帧管线预算由 e2e W5 E3 复测分摊）。"""
        service = BattleService(rng=random.Random(37))
        for index in range(20):
            service.add_mech(
                Mech(
                    f"pp-{index:02d}",
                    Faction.PLAYER,
                    150.0 + (index % 5) * 24.0,
                    120.0 + (index // 5) * 96.0,
                    hull=120,
                    weapon=Weapon("gun", 4, 600.0, 0.12),
                )
            )
            service.add_mech(
                Mech(
                    f"ee-{index:02d}",
                    Faction.ENEMY,
                    550.0 + (index % 5) * 24.0,
                    120.0 + (index // 5) * 96.0,
                    hull=120,
                    weapon=Weapon("gun", 4, 600.0, 0.12),
                )
            )
        for offset, mech in enumerate(service.mechs.values()):
            mech.fire_mode = FireMode.HOLD  # 静默战局：焦点在 16 桶/Fall/UV 满载成本
            mech.heading = offset % 16  # 16 桶朝向全谱覆盖（选帧/量化路径满载）
        assert service.move_mech("pp-01", 200.0, 48.0)  # 移动中（朝向量化 + 行走相位查询满载）
        assert service.move_mech("pp-02", 260.0, 48.0)
        game = main_module.create_game(screen, service=service)
        game.renderer.fall_enabled = True  # Fall 渲染消费满载（I10 同口径开关）
        game.renderer.set_particle_layer(game.fx)
        # Fall 满载：4 台敌方击毁 → 倒地状态机 + destroy 火焰发射器并存
        # （take_damage 不走弹道咽喉 → 显式 begin_fall 对齐 destroy 语义）
        for index in range(16, 20):
            mech = service.get(f"ee-{index:02d}")
            assert mech is not None
            mech.take_damage(10_000)
            mech.begin_fall()
        samples: list[float] = []
        for round_index in range(105):  # 前 5 帧预热（一次性烘焙不入样）
            if round_index < 5:
                main_module.run_frame(game, 1 / 60)
                continue
            start = time.perf_counter()
            main_module.run_frame(game, 1 / 60)
            samples.append((time.perf_counter() - start) * 1000.0)
            if round_index == 60:  # 前 1s 覆盖 Fall 活跃帧；收口后重置续载（满载口径）
                for index in range(16, 20):
                    mech = service.get(f"ee-{index:02d}")
                    assert mech is not None
                    mech.begin_fall()
        samples.sort()
        p95 = samples[int(0.95 * len(samples))]
        average = sum(samples) / len(samples)
        print(f"\n[frame-budget] W9-C 40 units + heading/fall/uv: avg={average:.3f}ms P95={p95:.3f}ms (budget 33ms)")
        assert p95 <= 33.0, f"P95={p95:.2f}ms > 33ms（FR-D2 分批复测）"


class TestLegacySaveCompatibility:
    def test_i9_new_fields_missing_keys_default_values(self, screen: pygame.Surface) -> None:
        """I9：inventory/formations 缺键默认值加载（FR-D3）；Fall 态不入档读档即残骸终态。"""
        # 战役状态：旧档缺 inventory/mission_globals → 空表默认（W8 先例）
        state = start_campaign()
        legacy = {key: value for key, value in state.to_dict().items() if key not in ("inventory", "mission_globals")}
        restored = CampaignState.from_dict(legacy)
        assert restored.inventory == [] and restored.mission_globals == {}
        assert restored.requisition_points == state.requisition_points  # 存储键零迁移
        # 会话级新字段：Game 缺省空表；未定义编队召回零副作用（formations 非序列化字段）
        game = _quiet_game(screen)
        assert game.formations == {} and game.command_buffer == []
        _post_key(pygame.K_1)
        main_module.run_frame(game, 1 / 60)
        assert game.service.selected_ids == []  # 未定义编队不动现选
        # 战局快照：倒地中机甲存读往返——fall 不入档，读档即残骸终态（alive/heading 保持）
        service = BattleService(rng=random.Random(3))
        service.add_mech(Mech("px-01", Faction.PLAYER, *_tile_center((6, 10)), weapon=Weapon("ppc", 500, 400.0, 0.0)))
        enemy = Mech("ex-01", Faction.ENEMY, *_tile_center((9, 10)))
        enemy.heading = 3
        service.add_mech(enemy)
        enemy.take_damage(10_000)
        enemy.begin_fall()
        save = build_save(service, state, service._rng)
        loaded = restore_battle(SaveGame.from_dict(save.to_dict()), random.Random(5))
        loaded_enemy = loaded.get("ex-01")
        assert loaded_enemy is not None
        assert loaded_enemy.alive is False and loaded_enemy.falling is False  # 残骸终态（不炸）
        assert loaded_enemy.heading == 3  # 已有序列化字段照常恢复


class TestFallWreckChain:
    def test_i10_legacy_wreck_pixel_untouched_after_destroy(self, screen: pygame.Surface) -> None:
        """I10（存量钉保护）：fall 默认关 → 击毁同帧即残骸（W7/M3 destroy 像素断言零破坏）。"""
        service = create_m3_battle(rng=StaticRng(0.0))
        game = main_module.create_game(screen, service=service)  # create_game 默认 fall_enabled=False
        assert game.renderer.fall_enabled is False
        assert service.fire_at("px-01", "ex-01") is True
        for mech in service.mechs.values():
            mech.fire_mode = FireMode.HOLD
        for _ in range(40):
            main_module.run_frame(game, 0.05)
            if not service.projectiles:
                break
        enemy = service.get("ex-01")
        assert enemy is not None and enemy.alive is False
        assert screen.get_at((588, 330))[:3] == _WRECK_COLOR  # 存量断言口径（m3 同款坐标）

    def test_i10_fall_then_wreck_flame_chain_unchanged(self, screen: pygame.Surface) -> None:
        """I10：fall 开启 → 击毁倒地 ≥1s → 残骸+火焰链路零改动（destroy 发射器照常）。"""
        service = create_m3_battle(rng=StaticRng(0.0))
        game = main_module.create_game(screen, service=service)
        game.renderer.fall_enabled = True
        assert service.fire_at("px-01", "ex-01") is True
        for mech in service.mechs.values():
            mech.fire_mode = FireMode.HOLD
        for _ in range(40):
            main_module.run_frame(game, 0.05)
            if not service.projectiles:
                break
        enemy = service.get("ex-01")
        assert enemy is not None and enemy.alive is False and enemy.falling is True
        assert screen.get_at((588, 330))[:3] == (210, 70, 60)  # 倒地机体（非残骸色）
        assert game.fx.pool.count_kind("fire") > 0  # destroy 火焰发射器与 Fall 并存（链路零改动）
        for _ in range(int(FALL_DURATION_S / 0.05) + 6):  # ≥1s 倒地收口
            main_module.run_frame(game, 0.05)
        assert enemy.falling is False
        for _ in range(60):  # 火焰烧尽（2.0s + 末粒寿命 0.45s，test_v2 同口径）再取残骸像素
            main_module.run_frame(game, 0.05)
            if game.fx.pool.count_kind("fire") == 0:
                break
        assert screen.get_at((588, 330))[:3] == _WRECK_COLOR  # 收口后残骸（链路切回存量）


class TestSpreadYieldCoexistence:
    def test_i11_spread_landing_no_yield_deadlock(self) -> None:
        """I11：散开×让路共存——中途静态阻挡触发让路，超时阀语义不变，全员到达无死锁。"""
        service = BattleService(rng=StaticRng(0.0))
        for index, tile in enumerate(((8, 9), (8, 10), (8, 11))):
            service.add_mech(
                Mech(f"px-{index + 1:02d}", Faction.PLAYER, *_tile_center(tile), weapon=Weapon("ppc", 25, 420.0, 0.0))
            )
        blocker = Mech("ex-01", Faction.ENEMY, *_tile_center((11, 10)), weapon=Weapon("mlaser", 15, 360.0, 2.5))
        service.add_mech(blocker)
        dispatcher = main_module.OrderDispatcher()
        assert dispatcher.issue_move(("px-01", "px-02", "px-03"), (14, 10), service) is True  # ≥3 散开
        arrivals = {uid: None for uid in ("px-01", "px-02", "px-03")}
        for _ in range(600):  # 上界 = 让路超时阀（90 tick）× 富余余量；死锁则到时未达
            service.tick(1 / 30)
            for uid in arrivals:
                unit = service.get(uid)
                if unit is not None and unit.move_target is None:
                    arrivals[uid] = unit.position
            if all(value is not None for value in arrivals.values()):
                break
        assert all(value is not None for value in arrivals.values())  # 无死锁（超时阀语义不变）
        final_tiles = [service.get(uid).tile for uid in arrivals]  # type: ignore[union-attr]
        assert len(set(final_tiles)) == 3  # 落点互异（散开构造性间距）
        for (ax, ay), (bx, by) in zip(final_tiles, final_tiles[1:], strict=False):
            assert max(abs(ax - bx), abs(ay - by)) >= 2  # 两两间距 ≥2 tile（DOD）


class TestCBillsFullChain:
    def test_i12_three_surfaces_consistent_and_refit_consumes(self, screen: pygame.Surface) -> None:
        """I12：面板/结算/简报三处 C-Bills 单点一致；refit 消费路径正常（存储键不变）。"""
        state = start_campaign()
        state.requisition_points = 45
        assert C_BILLS == "C-Bills"
        assert currency_slot_text(state.requisition_points) == "C-Bills: 45"  # 面板槽位
        result = main_module.MissionResult(
            mission_id="m1_river_crossing", victory=True, rp_reward=25, rp_salvage=9, lost_unit_ids=[], survivor_ids=[]
        )
        _title, lines = main_module._settlement_overlay(state, result)  # 结算 overlay
        assert any(f"{C_BILLS} +25 reward +9 salvage = 45" in line for line in lines)
        game = _quiet_game(screen)
        main_module._open_briefing(game, MISSION_CHAIN[0], None, state.requisition_points)  # 简报账本行
        assert game.briefing is not None and game.briefing.c_bills == 45
        main_module.run_frame(game, 1 / 60)  # 简报渲染含 C-Bills 行不炸
        # refit 消费路径：repair 扣减 requisition_points（存储键），三处映射跟随同一账本
        mech = state.roster[0]
        mech.take_damage(30.0)
        cost = RefitService().repair_cost(mech)
        assert RefitService().repair(state, mech.id) is True
        assert state.requisition_points == 45 - cost
        assert currency_slot_text(state.requisition_points) == f"C-Bills: {45 - cost}"
