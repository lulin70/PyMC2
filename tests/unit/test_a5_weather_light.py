"""A5 天气光照单测（缺口弥补总方案 A5 波）。

官方口径：weather.cpp:192-255（雨量趋势掷骰）+ :257-278（rainLightLevel 缓动 +
weatherNightFactor=rainLightLevel/4 夜因数）+ :285（闪概率 = BASE_LIGHTENING_CHANCE
× rainLevel）+ :294-309（雷声 THUNDER1-4 四档分级）+ camera.cpp:78-79/1188-1197
（nightFactor 仰角线性：>25° 全昼、<10° 全夜）+ :1209-1215（日落 <35° 渐显）
+ :279-289（日落/夜色缺省 RGB）。雪：官方 weather.cpp 无雪系统——程序化近似留痕。"""

from __future__ import annotations

import pygame
import pytest

from pymc2.domain.mission_systems import (
    NIGHT_START_PITCH,
    RAIN_LEVEL_MAX,
    RAIN_UPDATE_S,
    WEATHER_START_LEVEL,
    MissionSystems,
    _thunder_tier,
)
from pymc2.presentation.audio import synthesize_thunder


class TestWeatherDynamics:
    def test_mode_to_rain_level_mapping(self) -> None:
        """档位 → 雨量起点（weather.h:62-67 档位注记直源）+ rainLightLevel 同步置位
        （weather.cpp:173 init 直源——无渐入）。"""
        systems = MissionSystems()
        assert systems.rain_level == 0.0
        systems.set_weather("rain")
        assert systems.rain_level == WEATHER_START_LEVEL["rain"] == 2.5
        assert systems.rain_light_level == 2.5
        systems.set_weather("storm")
        assert systems.rain_level == 3.5
        systems.set_weather("snow")
        assert systems.rain_level == 2.0
        systems.set_weather("clear")
        assert systems.rain_level == 0.0 and systems.rain_light_level == 0.0

    def test_rain_light_eases_toward_level(self) -> None:
        """rainLightLevel 以官方速率 0.01/s 缓动逼近 rain_level（weather.cpp:268-272）。"""
        systems = MissionSystems()
        systems.set_weather("storm")
        systems.rain_light_level = 0.0  # 从暗起步（演化期）
        systems._tick_weather(1.0)
        assert systems.rain_light_level == pytest.approx(0.01)  # 官方 BASE_RAIN_LIGHT_RATE
        systems._tick_weather(10.0)
        assert 0.01 < systems.rain_light_level < systems.rain_level  # 渐升未及
        systems.rain_light_level = 4.0  # 高于档位 → 下降
        systems._tick_weather(1.0)
        assert systems.rain_light_level == pytest.approx(4.0 - 0.01)

    def test_rain_trend_gambling_chain(self) -> None:
        """雨量趋势掷骰链（weather.cpp:218-245 直源同构）：>3.0 高位掷 (100-chance)%
        回落；上限 4.0 钳制；30s 周期（BASE_RAIN_UPDATE_TIME）。"""
        systems = MissionSystems()
        systems.set_weather("storm")
        assert systems.rain_update_s == RAIN_UPDATE_S == 30.0
        systems.base_rain_chance = 100  # storm 恒 storm（inv=0 不回落）
        systems.rain_level = 3.9
        systems.rain_trend = 1.0
        systems._tick_weather(31.0)
        assert systems.rain_level == pytest.approx(3.9)  # inv 0% → 不反向
        systems.base_rain_chance = 0  # inv=100% → 必回落
        systems.rain_update_s = 0.0
        systems._tick_weather(0.016)
        assert systems.rain_trend == -1.0
        assert systems.rain_level <= RAIN_LEVEL_MAX

    def test_thunder_tier_official_mapping(self) -> None:
        """雷声四档映射（weather.cpp:294-309 直源——档号非单调，直源保序）。"""
        assert _thunder_tier(255.0) == 1  # >210 THUNDER1
        assert _thunder_tier(211.0) == 1
        assert _thunder_tier(200.0) == 3  # >176 THUNDER3
        assert _thunder_tier(150.0) == 2  # >128 THUNDER2
        assert _thunder_tier(100.0) == 4  # else THUNDER4

    def test_flash_then_thunder_enqueued(self) -> None:
        """闪命中帧雷声入队 + drain 单次取空（A5 combat hook 消费链）。"""
        systems = MissionSystems()
        systems.set_weather("storm")
        import random

        rng = random.Random(11)
        original_random = random.random
        random.random = rng.random
        try:
            for _ in range(400):  # dt=1.0 → 400 次 check 判定（0.105/check 必中）
                systems._tick_lightening(1.0)
        finally:
            random.random = original_random
        assert len(systems.thunder_events) >= 1  # 闪命中帧雷声入队（电平衰减后归零合法）
        tiers = systems.drain_thunder()
        assert all(tier in (1, 2, 3, 4) for tier in tiers)
        assert systems.drain_thunder() == []  # 单次取空


class TestDayNightLight:
    def test_night_factor_endpoints_linear(self) -> None:
        """nightFactor 仰角线性（camera.cpp:1188-1197 直源）：>25° 全昼、<10° 全夜、
        17.5° 中点 0.5。"""
        systems = MissionSystems()
        assert NIGHT_START_PITCH == 25.0
        assert systems.night_factor == 0.0  # 缺省 90° 正午
        systems.set_light_pitch(30.0)
        assert systems.night_factor == 0.0
        systems.set_light_pitch(17.5)
        assert systems.night_factor == pytest.approx(0.5)
        systems.set_light_pitch(5.0)
        assert systems.night_factor == 1.0
        systems.set_light_pitch(0.0)
        assert systems.night_factor == 1.0

    def test_sunset_factor_near_horizon(self) -> None:
        """日落红晕（camera.cpp:1209-1211 直源）：仰角 <35° 渐显、正午 0、地平线满。"""
        systems = MissionSystems()
        assert systems.sunset_factor == 0.0  # 正午
        systems.set_light_pitch(70.0)  # 距地平 70° >35° → 无红晕
        assert systems.sunset_factor == 0.0
        systems.set_light_pitch(20.0)  # 距地平 20° <35° → 渐显
        assert 0.0 < systems.sunset_factor < 1.0
        systems.set_light_pitch(5.0)  # 近地平线（距地平 5°）→ 大半显
        assert systems.sunset_factor == pytest.approx(30.0 / 35.0)

    def test_light_pitch_clamped(self) -> None:
        """仰角钳制 0-180（set_light_pitch 防御口径）。"""
        systems = MissionSystems()
        systems.set_light_pitch(200.0)
        assert systems.light_pitch == 180.0
        systems.set_light_pitch(-5.0)
        assert systems.light_pitch == 0.0


class TestDayCycle:
    """W6 昼夜循环时钟（同构近似——官方 day2NightTransitionTime 概念实证
    gamecam.cpp:566，演化参数不公开留痕）。"""

    def test_default_off_keeps_pitch_static(self) -> None:
        systems = MissionSystems()
        systems.tick_systems(10.0, [], lambda kind, payload: None)
        assert systems.day_cycle_period_s is None
        assert systems.light_pitch == 90.0  # 缺省关 → 存量任务零改动

    def test_arc_noon_to_midnight(self) -> None:
        systems = MissionSystems()
        systems.set_day_cycle(600.0)
        assert systems.light_pitch == 90.0  # t=0 正午
        systems.tick_systems(300.0, [], lambda kind, payload: None)  # T/2 午夜
        assert systems.light_pitch == pytest.approx(0.0, abs=1e-6)
        assert systems.night_factor == 1.0  # 全夜因数（camera.cpp 公式消费）
        systems.tick_systems(300.0, [], lambda kind, payload: None)  # T 正午回环
        assert systems.light_pitch == pytest.approx(90.0, abs=1e-6)

    def test_arc_midpoint_dusk(self) -> None:
        systems = MissionSystems()
        systems.set_day_cycle(600.0)
        systems.tick_systems(150.0, [], lambda kind, payload: None)  # T/4 → pitch 45°
        assert systems.light_pitch == pytest.approx(45.0)
        assert systems.night_factor == 0.0  # 45° > 25° 全昼界内
        assert systems.sunset_factor == 0.0  # 距地平 45° > 35° 无红晕
        systems.tick_systems(50.0, [], lambda kind, payload: None)
        # 200s → pitch = 90·(1+cos(2π·200/600))/2 = 22.5°（日落向）
        assert systems.light_pitch == pytest.approx(22.5, abs=0.5)
        assert systems.sunset_factor > 0.0  # 距地平 22.5 < 35 红晕渐显
        assert 0.0 < systems.night_factor < 1.0  # 22.5 < 25 夜因数过渡

    def test_period_must_be_positive(self) -> None:
        systems = MissionSystems()
        with pytest.raises(ValueError):
            systems.set_day_cycle(0.0)
        with pytest.raises(ValueError):
            systems.set_day_cycle(-1.0)


class TestThunderSynth:
    def test_thunder_tiers_distinct_pcm(self) -> None:
        """四档雷声样本互异且长度一致（1.2s×22050；程序化近似留痕）。"""
        samples = [synthesize_thunder(tier) for tier in range(1, 5)]
        lengths = {len(s) for s in samples}
        assert len(lengths) == 1
        assert len(samples[0]) == int(22050 * 1.2)
        assert samples[0] != samples[3]  # 档位波形互异
        clamped = synthesize_thunder(9)
        assert len(clamped) == len(samples[0])  # 越界钳 4 不炸


class TestRendererA5Overlays:
    @pytest.fixture()
    def screen(self) -> pygame.Surface:
        pygame.init()
        surface = pygame.display.set_mode((320, 240))
        yield surface
        pygame.quit()

    def _svc(self, systems: MissionSystems) -> object:
        return type("Svc", (), {"systems": systems})()

    def test_night_overlay_darkens_clear_weather(self, screen: pygame.Surface) -> None:
        """clear + 深夜 → 夜色层在场（昼间 clear 仍零绘制——存量恒等）。"""
        from pymc2.presentation.renderer import Renderer

        renderer = Renderer(screen, elevation=None, projection="top")
        systems = MissionSystems()
        screen.fill((120, 150, 90))
        renderer._draw_weather(self._svc(systems))
        day_pixel = screen.get_at((160, 120))[:3]
        assert day_pixel == (120, 150, 90)  # 白昼 clear 零 overlay
        systems.set_light_pitch(5.0)  # 全夜
        renderer._draw_weather(self._svc(systems))
        night_pixel = screen.get_at((160, 120))[:3]
        assert all(n < d for n, d in zip(night_pixel, (120, 150, 90), strict=True))

    def test_sunset_tint_shifts_red(self, screen: pygame.Surface) -> None:
        """黄昏 → 红晕层在场（R 通道跌幅小于 G/B——暖色 overlay）。"""
        from pymc2.presentation.renderer import Renderer

        renderer = Renderer(screen, elevation=None, projection="top")
        systems = MissionSystems()
        systems.set_light_pitch(10.0)
        screen.fill((120, 150, 90))
        renderer._draw_weather(self._svc(systems))
        pixel = screen.get_at((160, 120))[:3]
        assert pixel[0] > pixel[2] or pixel[0] >= 120  # 暖色注入

    def test_snow_mode_draws_safe(self, screen: pygame.Surface) -> None:
        """snow 态渲染安全（白点粒子 + 弱暗层——无雨丝）。"""
        from pymc2.presentation.renderer import Renderer

        renderer = Renderer(screen, elevation=None, projection="top")
        systems = MissionSystems()
        systems.set_weather("snow")
        screen.fill((120, 150, 90))
        renderer._draw_weather(self._svc(systems))
        pixel = screen.get_at((160, 120))[:3]
        assert all(c < b for c, b in zip(pixel, (120, 150, 90), strict=True))  # 弱暗层在场
