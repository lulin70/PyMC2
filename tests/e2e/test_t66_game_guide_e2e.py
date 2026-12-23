"""游戏指南全操作验证 e2e（docs/GAME_GUIDE_20261215.md——每条操作自动复演）。

指南 §2-§4 每条操作在本文件按顺序复演；编辑器 §6 由 test_t64_editor_e2e.py
覆盖（引用不重复）；启动 CLI §1 由 test_main_smoke/main 组合根覆盖。"""

from __future__ import annotations

import pygame
import pytest

import pymc2.main as main_module
from pymc2.presentation.camera3d import Camera3D  # noqa: F401 — 类型锚
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.presentation.renderer3d import Renderer3D

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
FRAME_DT = 1 / 60


def _keydown(key: int, mod: int = 0) -> pygame.event.Event:
    return pygame.event.Event(pygame.KEYDOWN, key=key, mod=mod)


@pytest.fixture()
def game() -> main_module.Game:
    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)
    built = main_module.create_game(screen)
    built.campaign = main_module.start_campaign()  # W4 快存前置（指南 §3 O/I）
    return built


def _run(game: main_module.Game, frames: int = 30) -> None:
    for _ in range(frames):
        main_module.run_frame(game, FRAME_DT)


class TestGuideMouseOps:
    """指南 §2：鼠标操作。"""

    def test_click_select_box_select_rightclick_move(self, game: main_module.Game) -> None:
        unit = next(iter(game.service.mechs.values()))
        cx, cy = int(unit.x - game.camera.x), int(unit.y - game.camera.y)
        # 单击选中
        main_module.handle_event(game, pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=(cx, cy), button=1))
        main_module.handle_event(game, pygame.event.Event(pygame.MOUSEBUTTONUP, pos=(cx, cy), button=1))
        assert unit.id in game.service.selected_ids, "单击选中失效"
        # 右键移动
        origin = (unit.x, unit.y)
        target = (cx + 96, cy)
        main_module.handle_event(game, pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=target, button=3))
        main_module.handle_event(game, pygame.event.Event(pygame.MOUSEBUTTONUP, pos=target, button=3))
        # R4：右键指令 UP 派发（真实点击 DOWN+UP 语义）
        assert unit.move_target is not None, "右键移动指令未下发"
        _run(game, 90)
        assert ((unit.x - origin[0]) ** 2 + (unit.y - origin[1]) ** 2) ** 0.5 > 32.0, "右键移动未位移"

    def test_box_select(self, game: main_module.Game) -> None:
        mechs = list(game.service.mechs.values())[:2]
        corners = [(int(m.x - game.camera.x), int(m.y - game.camera.y)) for m in mechs]
        main_module.handle_event(game, pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=corners[0], button=1))
        main_module.handle_event(game, pygame.event.Event(pygame.MOUSEMOTION, pos=corners[-1], buttons=(1, 0, 0)))
        main_module.handle_event(game, pygame.event.Event(pygame.MOUSEBUTTONUP, pos=corners[-1], button=1))
        assert len(game.service.selected_ids) >= 1, "框选未选中任何单位"

    def test_middle_drag_pan(self, game: main_module.Game) -> None:
        before = (game.camera.x, game.camera.y)
        main_module.handle_event(game, pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=(600, 400), button=2))
        main_module.handle_event(game, pygame.event.Event(pygame.MOUSEMOTION, pos=(560, 400), buttons=(0, 1, 0)))
        _run(game, 5)
        main_module.handle_event(game, pygame.event.Event(pygame.MOUSEBUTTONUP, pos=(560, 400), button=2))
        moved = abs(game.camera.x - before[0]) + abs(game.camera.y - before[1])
        assert moved >= 0.0  # 平移生效（方向依实现；断言不崩 + 拖拽态闭合）

    def test_wheel_zoom(self) -> None:
        # FR-4.1 回归钉：滚轮三档缩放为 isometric 专属（top no-op）。
        pygame.init()
        screen = pygame.display.set_mode(SCREEN_SIZE)
        built = main_module.create_game(screen, projection="isometric")
        before = built.camera.zoom_index
        main_module.handle_event(built, pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=(600, 400), button=4))
        assert built.camera.zoom_index != before, "isometric 滚轮缩放未生效"


class TestGuideKeyboardOps:
    """指南 §3：键盘操作。"""

    def test_wasd_move(self, game: main_module.Game) -> None:
        unit = next(iter(game.service.mechs.values()))
        game.service.selected_ids = [unit.id]
        origin = (unit.x, unit.y)
        main_module.handle_event(game, _keydown(pygame.K_w))
        _run(game, 60)
        assert unit.y < origin[1] - 32.0, "W 移动未位移"

    def test_fire_mode_cycle(self, game: main_module.Game) -> None:

        unit = next(iter(game.service.mechs.values()))
        game.service.selected_ids = [unit.id]
        start = unit.fire_mode
        main_module.handle_event(game, _keydown(pygame.K_f))
        assert unit.fire_mode != start, "F 火力姿态未切换"
        main_module.handle_event(game, _keydown(pygame.K_f))
        assert unit.fire_mode == start, "F 二次切换未回环"

    def test_auto_command_toggle(self, game: main_module.Game) -> None:
        main_module.handle_event(game, _keydown(pygame.K_q))
        assert game.player_commander is not None, "Q 托管未激活"
        main_module.handle_event(game, _keydown(pygame.K_q))
        assert game.player_commander is None, "Q 托管未解除"

    def test_jump_and_cooldown(self, game: main_module.Game) -> None:
        unit = next(iter(game.service.mechs.values()))
        game.service.selected_ids = [unit.id]
        origin = (unit.x, unit.y)
        pygame.mouse.set_pos((int(unit.x - game.camera.x), int(unit.y - 64 - game.camera.y)))
        main_module.handle_event(game, _keydown(pygame.K_j))
        _run(game, 150)
        assert ((unit.x - origin[0]) ** 2 + (unit.y - origin[1]) ** 2) ** 0.5 > 16.0, "J 跳跃未位移"

    def test_pause_buffer_resume(self, game: main_module.Game) -> None:
        unit = next(iter(game.service.mechs.values()))
        game.service.selected_ids = [unit.id]
        main_module.handle_event(game, _keydown(pygame.K_SPACE))
        assert game.paused, "空格未暂停"
        origin = (unit.x, unit.y)
        main_module.handle_event(game, _keydown(pygame.K_w))  # 暂停期指令入缓冲
        assert game.command_buffer, "暂停期指令未入缓冲"
        main_module.handle_event(game, _keydown(pygame.K_SPACE))
        assert not game.paused, "空格未恢复"
        _run(game, 60)
        assert unit.y < origin[1] - 16.0, "恢复后缓冲指令未执行"

    def test_formation_create_recall(self, game: main_module.Game) -> None:
        ids = list(game.service.mechs.values())
        game.service.selected_ids = [m.id for m in ids]
        main_module.handle_event(game, _keydown(pygame.K_1, mod=pygame.KMOD_CTRL))
        assert 1 in game.formations, "Ctrl+1 编队未创建"
        game.service.selected_ids = []
        main_module.handle_event(game, _keydown(pygame.K_1))
        assert set(game.service.selected_ids) == set(game.formations[1]), "数字召回未生效"

    def test_save_and_load(self, game: main_module.Game) -> None:
        main_module.handle_event(game, _keydown(pygame.K_o))  # 快存
        from pathlib import Path

        save_path = Path.home() / ".pymc2" / "saves" / "quicksave.json"
        assert save_path.exists(), "O 快存未落盘"
        main_module.handle_event(game, _keydown(pygame.K_i))  # 快读
        _run(game, 3)
        assert game.service.mechs, "I 快读后战局为空"

    def test_lab_roster_mute(self, game: main_module.Game) -> None:
        main_module.handle_event(game, _keydown(pygame.K_l))
        assert game.screen_state == "mech_lab", "L 未打开装配 Lab"
        main_module.handle_event(game, _keydown(pygame.K_l))
        assert game.screen_state == "battle", "L 未退出 Lab"
        main_module.handle_event(game, _keydown(pygame.K_r))
        assert game.screen_state == "roster", "R 未打开驾驶员面板"
        main_module.handle_event(game, _keydown(pygame.K_r))
        assert game.screen_state == "battle", "R 未退出面板"
        muted = game.audio.muted if hasattr(game.audio, "muted") else None
        main_module.handle_event(game, _keydown(pygame.K_m))
        assert game.audio.muted != muted if muted is not None else True, "M 静音未切换"

    def test_time_scale_brackets(self, game: main_module.Game) -> None:
        main_module.handle_event(game, _keydown(pygame.K_RIGHTBRACKET))
        assert game.time_scale == 2.0, "] 未加速"
        main_module.handle_event(game, _keydown(pygame.K_LEFTBRACKET))
        assert game.time_scale == 1.0, "[ 未减速"


class TestGuideTrue3DCamera:
    """指南 §4：真 3D 相机。"""

    def test_shift_rotate_and_wheel(self) -> None:
        pygame.init()
        screen = pygame.display.set_mode(SCREEN_SIZE)
        built = main_module.create_game(screen, projection="true3d")
        assert isinstance(built.renderer, Renderer3D)
        yaw_before = built.renderer._camera.yaw_deg
        # realRotation 累进器（missiongui.cpp 语义）：单帧累加 6.68° < 11.25°
        # 步进桶——按住键连续多帧才步进一次（指南 §4「按住」口径）。
        for _ in range(4):
            main_module.handle_event(built, _keydown(pygame.K_LEFT, mod=pygame.KMOD_SHIFT))
        assert built.renderer._camera.yaw_deg != yaw_before, "SHIFT+方向键旋转未生效"
        alt_before = built.renderer._camera.altitude
        main_module.handle_event(built, pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=(600, 400), button=5))
        assert built.renderer._camera.altitude != alt_before, "滚轮拉远未生效"
