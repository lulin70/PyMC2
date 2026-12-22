"""H6 天气光联动 e2e 用户旅程（docs/H_UI_INTERACTION_PLAN_20261218.md §2 H6）。

真实旅程复演（dummy 驱动 + run_frame 全链）：脚本动作 set_weather rain → 场景 dim
变暗；storm → 闪电判定链推进至白闪帧；clear 回归。截图留痕（docs/assets/uat_h6/）。"""

from __future__ import annotations

import pathlib

import pygame
import pytest

import pymc2.main as main_module
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SHOT_DIR = "docs/assets/uat_h6"


@pytest.fixture()
def game() -> main_module.Game:
    pygame.init()
    built = main_module.create_game(pygame.display.set_mode(SCREEN_SIZE), projection="top")
    pathlib.Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)
    return built


def _shot(game: main_module.Game, name: str) -> None:
    pygame.image.save(game.screen, f"{SHOT_DIR}/{name}.png")


def test_weather_light_journey(game: main_module.Game) -> None:
    """天气光旅程：clear 基线 → rain（dim 暗层 + 雨丝）→ storm（闪电判定链推进 →
    白闪帧）→ clear 回归零 overlay（weather.cpp 三档直源同构）。"""
    systems = game.service.systems
    systems.set_weather("clear")
    main_module.run_frame(game, 1 / 60)
    _shot(game, "h6_clear_baseline")
    systems.set_weather("rain")
    main_module.run_frame(game, 1 / 60)
    _shot(game, "h6_rain_dim")
    systems.set_weather("storm")
    flashed = False
    for _ in range(3600):  # A5 官方式 0.03×3.5=10.5%/check × ~60s 必闪（P(未闪)≈0.1%）
        main_module.run_frame(game, 1 / 60)
        flashed = flashed or systems.lightening_level > 0.0
        if flashed and systems.lightening_level > 100.0:
            break
    _shot(game, "h6_storm_flash")
    assert flashed, "storm 3600 帧未闪一次"
    assert systems.weather == "storm"
    systems.set_weather("clear")
    main_module.run_frame(game, 1 / 60)
    assert systems.lightening_level == 0.0  # 切回 clear 即停闪
    _shot(game, "h6_clear_restore")


def test_uat_screenshot_sizes(game: main_module.Game) -> None:
    """截图子门禁尺寸校验（四张全量目检人工复核）。"""
    for name in ("h6_clear_baseline", "h6_rain_dim", "h6_storm_flash", "h6_clear_restore"):
        assert pygame.image.load(f"{SHOT_DIR}/{name}.png").get_size() == SCREEN_SIZE
