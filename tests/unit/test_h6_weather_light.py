"""H6 天气光联动单测（docs/H_UI_INTERACTION_PLAN_20261218.md §2 H6）。

weather.cpp 直源断言：storm 三态 + lightening 判定链（level 64..255 / check 1.0s /
flicker 升降衰减）+ 渲染层 dim/闪帧消费。"""

from __future__ import annotations

import random

import pygame
import pytest

from pymc2.domain.mission_systems import (
    LIGHTENING_CHECK_S,
    LIGHTENING_LEVEL_MIN,
    LIGHTENING_LEVEL_SPAN,
    WEATHER_MODES,
    MissionSystems,
)


class TestWeatherModesDirectSource:
    def test_three_modes(self) -> None:
        assert WEATHER_MODES == ("clear", "rain", "storm", "snow")  # A5 扩雪（程序化近似留痕）
        systems = MissionSystems()
        systems.set_weather("storm")
        assert systems.weather == "storm"
        systems.set_weather("rain")
        assert systems.weather == "rain"
        with pytest.raises(ValueError):
            systems.set_weather("fog")  # 未知模式仍显式报错

    def test_lightening_constants_official_range(self) -> None:
        assert LIGHTENING_CHECK_S == 1.0  # weather.h:72 lighteningCheck 官方缺省
        assert LIGHTENING_LEVEL_MIN == 64.0 and LIGHTENING_LEVEL_SPAN == 192.0  # weather.cpp:291 直源


class TestLighteningChain:
    def test_clear_and_rain_reset_level(self) -> None:
        systems = MissionSystems()
        systems.weather = "storm"
        systems.lightening_level = 200.0
        systems.weather = "rain"
        systems._tick_lightening(0.1)
        assert systems.lightening_level == 0.0  # 非 storm 即停闪（切换归零）

    def test_storm_flashes_within_official_range(self) -> None:
        systems = MissionSystems()
        systems.set_weather("storm")
        rng = random.Random(7)
        original_random = random.random
        random.random = rng.random  # 确定性掷骰（CI 可复现）
        try:
            flashed = False
            for _ in range(400):  # A5 官方式 0.03×3.5=10.5%/check × 400 帧（~6.7s）必中
                systems._tick_lightening(1 / 60)
                flashed = flashed or systems.lightening_level > 0.0
                assert 0.0 <= systems.lightening_level <= 255.0
            assert flashed, "storm 态 400 帧未闪一次（官方式概率 10.5%/check）"
        finally:
            random.random = original_random

    def test_level_decays_when_flash_stops(self) -> None:
        systems = MissionSystems()
        systems.set_weather("storm")
        systems.lightening_level = 100.0  # <192 → 只降不升（flicker 官方分支直源）
        systems.lightening_check_s = 999.0  # 隔离 flash 掷骰（只验衰减段）
        rng = random.Random(3)
        original_random = random.random
        random.random = rng.random
        try:
            for _ in range(60):
                systems._tick_lightening(1 / 60)
            assert systems.lightening_level < 100.0  # 衰减推进
        finally:
            random.random = original_random


class TestRendererWeatherLight:
    @pytest.fixture()
    def screen(self) -> pygame.Surface:
        pygame.init()
        return pygame.display.set_mode((1280, 720))

    def _base_color(self, screen: pygame.Surface) -> tuple[int, int, int]:
        return screen.get_at((640, 200))[:3]

    def test_rain_dim_darkens(self, screen: pygame.Surface) -> None:
        from pymc2.presentation.renderer import Renderer

        renderer = Renderer(screen, elevation=None, projection="top")
        systems = MissionSystems()
        systems.set_weather("rain")
        screen.fill((120, 150, 90))  # 草地基色
        base = self._base_color(screen)
        svc = type("Svc", (), {"systems": systems})()  # _draw_weather 经 service.systems 取系统
        renderer._draw_weather(svc)
        after = self._base_color(screen)
        assert all(a < b for a, b in zip(after, base, strict=True)), "rain dim 未变暗"
        assert (after[2] - after[0]) > (base[2] - base[0])  # 冷色蓝移趋势（暗层 (10,16,32)）

    def test_storm_flash_brightens(self, screen: pygame.Surface) -> None:
        from pymc2.presentation.renderer import Renderer

        renderer = Renderer(screen, elevation=None, projection="top")
        systems = MissionSystems()
        systems.set_weather("storm")
        systems.lightening_level = 255.0
        screen.fill((20, 30, 40))
        renderer._draw_weather(type("Svc", (), {"systems": systems})())
        after = self._base_color(screen)
        assert after[0] > 120, "闪电帧未提亮（level 255 → 白闪 alpha 200）"
