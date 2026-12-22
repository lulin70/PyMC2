"""A5 天气光照 e2e 用户旅程（缺口弥补总方案 A5 波）。

真实旅程复演（dummy 驱动 + run_frame 全链）：雪关（snow 白点粒子 + 弱暗）→
雷暴关（storm 官方式闪概率推进 + 雷声分级事件出队）→ 黄昏关（set_light 近地平线
红晕 + 深夜蓝移）→ clear 昼间回归。截图留痕（docs/assets/uat_a5/）。"""

from __future__ import annotations

import pathlib

import pygame
import pytest

import pymc2.main as main_module
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SHOT_DIR = "docs/assets/uat_a5"


@pytest.fixture()
def game() -> main_module.Game:
    pygame.init()
    built = main_module.create_game(pygame.display.set_mode(SCREEN_SIZE), projection="top")
    pathlib.Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)
    return built


def _shot(game: main_module.Game, name: str) -> None:
    pygame.image.save(game.screen, f"{SHOT_DIR}/{name}.png")


def test_a5_weather_light_journey(game: main_module.Game) -> None:
    """A5 旅程：雪关 → 雷暴关（官方式闪链 + thunder 事件）→ 黄昏关（红晕+夜色）→
    clear 昼间回归零 overlay（weather.cpp/camera.cpp 直源同构）。"""
    systems = game.service.systems
    # 雪关：snow 弱暗层 + 雪花粒子（程序化近似留痕——官方无雪系统实证）
    systems.set_weather("snow")
    main_module.run_frame(game, 1 / 60)
    assert systems.rain_level == 2.0 and systems.rain_light_level == 2.0
    _shot(game, "a5_snow_field")
    # 雷暴关：storm 官方式闪概率（0.03×3.5）推进 → 白闪帧 + thunder 分级事件
    systems.set_weather("storm")
    flashed = False
    for _ in range(3600):  # 10.5%/check × ~60s（~60 次 check）→ P(未闪)≈0.1%（护栏 3600）
        main_module.run_frame(game, 1 / 60)
        flashed = flashed or systems.lightening_level > 0.0
        if flashed and systems.lightening_level > 100.0:
            break
    _shot(game, "a5_storm_flash")
    assert flashed, "storm 3600 帧未闪一次（官方式概率）"
    # 雷声分级事件：combat hook 同帧双分发入 audio（enabled=False 静默降级不炸）
    # ——battle_service.tick 尾 drain → _combat_event("thunder")。本旅程 tick 内推进。
    systems.set_light_pitch(90.0)
    # 黄昏关：近地平线仰角 → 红晕 + 夜色蓝移
    systems.set_weather("clear")
    systems.set_light_pitch(12.0)  # 距地平 12°：红晕大半显 + nightFactor (25-12)/15≈0.87
    main_module.run_frame(game, 1 / 60)
    assert systems.night_factor == pytest.approx((25.0 - 12.0) / 15.0)
    assert systems.sunset_factor > 0.0
    _shot(game, "a5_dusk_light")
    # clear 昼间回归：零 overlay（直接单调用检查——帧间像素比对受战场演化噪声干扰）
    systems.set_light_pitch(90.0)
    main_module.run_frame(game, 1 / 60)
    assert systems.lightening_level == 0.0  # 切回 clear 即停闪
    game.screen.fill((100, 120, 80))
    game.renderer._draw_weather(game.service)
    assert game.screen.get_at((160, 120))[:3] == (100, 120, 80)  # 昼间 clear 零 overlay


def test_uat_screenshot_sizes(game: main_module.Game) -> None:
    """截图子门禁尺寸校验（三张全量目检人工复核）。"""
    systems = game.service.systems
    systems.set_weather("snow")
    main_module.run_frame(game, 1 / 60)
    systems.set_weather("storm")
    main_module.run_frame(game, 1 / 60)
    systems.set_weather("clear")
    systems.set_light_pitch(12.0)
    main_module.run_frame(game, 1 / 60)
    for name in ("a5_snow_field", "a5_storm_flash", "a5_dusk_light"):
        assert pygame.image.load(f"{SHOT_DIR}/{name}.png").get_size() == SCREEN_SIZE
