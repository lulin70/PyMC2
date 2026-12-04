"""W9 批 A 集成测试（W9_TEST_PLAN §3 批 A 部分：I1/I2/I3/I5，4 例）。

- I1 空格仲裁：结算 overlay 路径先于暂停路由（互斥零串扰，M2 风险钉）；
- I2 暂停批量指令：3 指令入缓冲 → 恢复逐帧出队保序；暂停期 tick 冻结（DOD）；
- I3 编队创建召回：Ctrl+1 存 ID 集 → 按 1 全选一致；Ctrl 态不清框选（DOD）；
- I5 批 A 性能：水域 + 热量 + 弹着标记满载 40 单位 P95 ≤33ms（分批复测条件）。
I4 简报 / I6-I7 属批 B/C，勿在本文件实现。
"""

from __future__ import annotations

import random
import time
from collections.abc import Iterator

import pygame
import pytest

import pymc2.main as main_module
from pymc2.domain.entities.mech import Faction, FireMode, Mech, Weapon
from pymc2.domain.orders.tactical_order import OrderOrigin, OrderType
from pymc2.infrastructure.mission_pak import MissionTerrain, TerrainGrid, TerrainTile
from pymc2.presentation.particles import PARTICLE_LIMIT
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.services.battle_service import BattleService, create_m2_battle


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
        _post_key(pygame.K_SPACE)
        main_module._show_settlement(game, "MISSION FAILED", ("PRESS SPACE",), pygame.time.Clock(), timeout_s=5.0)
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
