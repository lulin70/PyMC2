"""T6-3 变速（D1 时间控制）单测：档位步进/钳制/战场时间流缩放语义。

裁决（docs/TRUE3D_DESIGN_20261209.md §8 T6-3）：变速只缩放模拟段 dt
（service.tick/fx/animation），相机/输入/暂停/结算 UI 用真实时间；
档位 [0.25, 0.5, 1.0, 2.0, 4.0]，``[`` 减速 ``]`` 加速，两端钳制。"""

from __future__ import annotations

import pygame
import pytest

import pymc2.main as main_module
from pymc2.domain.orders.tactical_order import OrderOrigin, OrderType, TacticalOrder
from pymc2.presentation.renderer3d import Renderer3D


@pytest.fixture()
def game() -> main_module.Game:
    """最小战局（create_game 缺省注入——无资产回退路径可玩）。"""
    pygame.init()
    screen = pygame.display.set_mode((320, 240))
    built = main_module.create_game(screen)
    return built


class TestTimeScaleShift:
    """档位步进 DOD：``[``/``]`` 键 + 钳制 + 非法值回退。"""

    def test_shift_up_down_steps(self, game: main_module.Game) -> None:
        """] 加速 1.0→2.0→4.0（顶钳制）；[ 减速逐档回落。"""
        main_module._shift_time_scale(game, +1)
        assert game.time_scale == 2.0
        main_module._shift_time_scale(game, +1)
        assert game.time_scale == 4.0
        main_module._shift_time_scale(game, +1)  # 顶钳制
        assert game.time_scale == 4.0
        main_module._shift_time_scale(game, -1)
        assert game.time_scale == 2.0

    def test_shift_down_clamps_and_recovers_from_invalid(self, game: main_module.Game) -> None:
        """[ 到底钳制 0.25；非法当前值回退 1.0 再步进。"""
        game.time_scale = 3.7  # 非法档位
        main_module._shift_time_scale(game, -1)
        assert game.time_scale == 0.5  # 回退 1.0 后 -1 档
        game.time_scale = 0.25
        main_module._shift_time_scale(game, -1)  # 底钳制
        assert game.time_scale == 0.25

    def test_key_events_route(self, game: main_module.Game) -> None:
        """handle_event 键位路由：``]`` 加速 / ``[`` 减速（handle_event 全链）。"""
        main_module.handle_event(game, pygame.event.Event(pygame.KEYDOWN, key=main_module.TIME_SCALE_UP_KEY))
        assert game.time_scale == 2.0
        main_module.handle_event(game, pygame.event.Event(pygame.KEYDOWN, key=main_module.TIME_SCALE_DOWN_KEY))
        assert game.time_scale == 1.0


class TestSimTimeScaling:
    """战场时间流缩放语义：移动位移随倍速。"""

    def test_move_distance_scales_with_time_scale(self, game: main_module.Game) -> None:
        """同指令同帧数：4× 倍速位移 ≈ 1× 的 2 倍以上（宽松阈—— combat 扰动容差）。"""

        def advance_scaled(g: main_module.Game, scale: float) -> float:
            unit = next(iter(g.service.mechs.values()))
            origin = (unit.x, unit.y)
            order = TacticalOrder(
                OrderType.MOVE_TO_POINT,
                (unit.id,),
                OrderOrigin.PLAYER,
                (unit.x, unit.y + 60.0),
                None,
                0,
            )
            g.dispatcher.dispatch(order, g.service)
            g.time_scale = scale
            for _ in range(60):
                main_module.run_frame(g, 1 / 60)
            return ((unit.x - origin[0]) ** 2 + (unit.y - origin[1]) ** 2) ** 0.5

        dist_normal = advance_scaled(game, 1.0)
        game2 = main_module.create_game(game.screen)  # 新战局重置（同屏面复用）
        dist_scaled = advance_scaled(game2, 4.0)
        assert dist_scaled > dist_normal * 2.0, f"4× 变速位移未放大（{dist_normal:.1f}→{dist_scaled:.1f}）"


def _advance_on(game: main_module.Game, scale: float) -> float:
    unit = next(iter(game.service.mechs.values()))
    origin = (unit.x, unit.y)
    order = TacticalOrder(
        OrderType.MOVE_TO_POINT,
        (unit.id,),
        OrderOrigin.PLAYER,
        (unit.x, unit.y + 60.0),
        None,
        0,
    )
    game.dispatcher.dispatch(order, game.service)
    game.time_scale = scale
    for _ in range(60):
        main_module.run_frame(game, 1 / 60)
    return ((unit.x - origin[0]) ** 2 + (unit.y - origin[1]) ** 2) ** 0.5


class TestHudHint:
    """HUD 倍速提示：Renderer3D.render time_scale 注入 → 非原速显示。"""

    def test_hint_contains_speed(self, game: main_module.Game) -> None:
        pygame.init()
        pygame.display.set_mode((320, 240))
        renderer = Renderer3D(pygame.display.get_surface())
        renderer.render(game.service, 0.0, 0.0, time_scale=4.0)
        assert renderer._time_scale == 4.0
        renderer.render(game.service, 0.0, 0.0)
        assert renderer._time_scale == 1.0
