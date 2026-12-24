"""用户旅程 e2e 缺口补齐（审计 2026-12-15）：JumpJet J 键全链 + 变速 [/] 全链。

审计结论（REPLICATION_REVIEW §4 后复查）：输入面 12 类操作中 JumpJet（J）与
变速（[ / ]）仅 unit 层覆盖、缺 run_frame 用户旅程 e2e——本文件补齐（用户
规则 3：发布前模拟真实用户操作）。"""

from __future__ import annotations

import pygame
import pytest

import pymc2.main as main_module
from pymc2.domain.entities.mech import MOVE_SPEED_PX_S
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
FRAME_DT = 1 / 60


@pytest.fixture()
def game() -> main_module.Game:
    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)
    built = main_module.create_game(screen)
    built.mission_id = "journey"
    return built


class TestJumpJetJourney:
    """J 键用户旅程：选中 → KEYDOWN(J) → jump_toward 指令 → 冷却/位置变化。"""

    def test_jump_key_dispatch_and_cooldown(self, game: main_module.Game) -> None:
        unit = next(iter(game.service.mechs.values()))
        game.service.selected_ids = [unit.id]  # 选中序（list——服务端 primary 取 [0]）
        origin = (unit.x, unit.y)
        # 鼠标置于机甲北侧 2 tile（跳跃目标域 ≤4 tile；避开 (8,10) 友军出生格——
        # 占用校验正确拒绝实证，m2 双己方出生位 px-01(6,10)/px-02(8,10)）
        target_screen = (
            int(unit.x - game.camera.x),
            int(unit.y - 2 * 32 - game.camera.y),
        )
        pygame.mouse.set_pos(target_screen)
        main_module.handle_event(game, pygame.event.Event(pygame.KEYDOWN, key=main_module.JUMP_KEY))
        for _ in range(150):  # 跳跃动画全程（≥1s——落点位移动画结束才结算）
            main_module.run_frame(game, FRAME_DT)
        moved = ((unit.x - origin[0]) ** 2 + (unit.y - origin[1]) ** 2) ** 0.5
        assert moved > 16.0, f"J 键跳跃未产生位移（{moved:.1f}px）"
        # 冷却期二次跳跃：位置不再变化（5s 冷却语义——2.29 直源）
        pos_after_first = (unit.x, unit.y)
        main_module.handle_event(game, pygame.event.Event(pygame.KEYDOWN, key=main_module.JUMP_KEY))
        for _ in range(10):
            main_module.run_frame(game, FRAME_DT)
        assert (unit.x, unit.y) == pos_after_first, "冷却期内二次跳跃未拒绝"


class TestTimeScaleJourney:
    """[ / ] 键用户旅程：handle_event 全链 → run_frame 缩放 → HUD 倍速注入。"""

    def test_bracket_keys_scale_battle_time(self, game: main_module.Game) -> None:
        unit = next(iter(game.service.mechs.values()))
        origin = (unit.x, unit.y)
        order = main_module.TacticalOrder(
            main_module.OrderType.MOVE_TO_POINT,
            (unit.id,),
            main_module.OrderOrigin.PLAYER,
            (unit.x, unit.y + 60.0),
            None,
            0,
        )
        game.dispatcher.dispatch(order, game.service)
        main_module.handle_event(game, pygame.event.Event(pygame.KEYDOWN, key=main_module.TIME_SCALE_UP_KEY))
        assert game.time_scale == 2.0
        for _ in range(60):
            main_module.run_frame(game, FRAME_DT)
        moved = ((unit.x - origin[0]) ** 2 + (unit.y - origin[1]) ** 2) ** 0.5
        # 2× × 60 帧 = 2 模拟秒 → 位移 ≈ 2 模拟秒 × 49px/s = 98px（R10-③ 官方速度直源）
        assert 2 * MOVE_SPEED_PX_S - 2.0 < moved < 400.0, f"2× 变速位移异常（{moved:.1f}px）"
        renderer_time_scale = getattr(game.renderer, "_time_scale", 1.0)
        assert renderer_time_scale == 2.0, "HUD 倍速未随 render 注入"

    def test_down_key_recovers_default(self, game: main_module.Game) -> None:
        main_module.handle_event(game, pygame.event.Event(pygame.KEYDOWN, key=main_module.TIME_SCALE_UP_KEY))
        main_module.handle_event(game, pygame.event.Event(pygame.KEYDOWN, key=main_module.TIME_SCALE_DOWN_KEY))
        assert game.time_scale == 1.0
        for _ in range(5):
            main_module.run_frame(game, FRAME_DT)  # 原速战局照常推进（不抛错）
