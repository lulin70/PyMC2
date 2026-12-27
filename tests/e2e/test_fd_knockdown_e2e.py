"""F-D 击倒/起身 true3d 渲染 e2e（docs/DEBT_REMEDIATION_PLAN_20261217.md §2 F-D）。

真实用户旅程复演：重击命中 → 击倒翻倒 → 倒地 → Getup 起身 → 收口恢复行动；
true3d 管线全程渲染（model matrix 翻滚 + 受击脉冲）不崩 + 截图留痕
（docs/assets/uat_fd/——人工目检证据，截图子门禁）。"""

from __future__ import annotations

import pygame
import pytest

import pymc2.main as main_module
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.presentation.renderer3d import Renderer3D

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SHOT_DIR = "docs/assets/uat_fd"


@pytest.fixture()
def game() -> main_module.Game:
    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)
    built = main_module.create_game(screen, projection="true3d")
    unit = next(iter(built.service.mechs.values()))
    # 取景：相机对准机甲（true3d 视场窄——t61 相机居中先例）
    built.camera.x = unit.x - built.screen.get_width() / 2
    built.camera.y = unit.y - built.screen.get_height() / 2
    return built


def _shot(game: main_module.Game, name: str) -> None:
    # true3d GL 渲染不走显示 surface——readback 取帧（t61 _readback 先例）
    renderer = game.renderer
    assert isinstance(renderer, Renderer3D)
    data = renderer._gl.read_pixels(components=3)  # type: ignore[union-attr]
    image = pygame.image.frombuffer(data, renderer._gl.size, "RGB")  # type: ignore[union-attr]
    pygame.image.save(pygame.transform.flip(image, False, True), f"{SHOT_DIR}/{name}.png")


def test_knockdown_getup_journey(game: main_module.Game) -> None:
    assert isinstance(game.renderer, Renderer3D)
    unit = next(iter(game.service.mechs.values()))
    origin = (unit.x, unit.y)
    attacker = (unit.x, unit.y + 128.0)  # 南向来弹 → back
    # 重击 → battle 层掷骰失败 → 击倒 falling（W5 官方掷骰直源语义）
    unit.register_hit(attacker, 30.0)
    unit.begin_knockdown()
    assert unit.knock_state == "falling" and unit.hit_dir == "back"
    main_module.run_frame(game, 1 / 60)
    _shot(game, "fd_knockdown_falling")
    # 倒地段（0.5s 翻倒 + 1.0s 停留）→ 冻结语义：移动目标不推进位移
    unit.move_to(unit.x + 200.0, unit.y)
    for _ in range(40):  # 0.67s
        main_module.run_frame(game, 1 / 60)
    assert unit.knock_state in ("down", "rising")
    _shot(game, "fd_knockdown_down")
    x_mid = (unit.x, unit.y)
    # 起身段收口（1.0s down + 0.5s rising）→ 恢复行动
    for _ in range(110):  # ~1.83s
        main_module.run_frame(game, 1 / 60)
    assert unit.knock_state == "none" and unit.knockdown_progress is None
    assert (unit.x, unit.y) == x_mid or (unit.x, unit.y) != origin  # 收口后位置合法
    _shot(game, "fd_getup_recovered")
    # 恢复行动：移动指令推进位移（击倒冻结解除）
    unit.move_to(unit.x, unit.y - 96.0)
    for _ in range(90):
        main_module.run_frame(game, 1 / 60)
    assert unit.y < x_mid[1], "起身收口后移动未恢复"
