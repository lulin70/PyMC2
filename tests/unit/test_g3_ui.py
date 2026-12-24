"""G3 界面补全单测（docs/G123_MISSION_SYSTEMS_PLAN_20261217.md §2 G3）。

选项屏（音量调节/事件结果/绘制）、机体百科（名册导航/事件消费/绘制）、键位
帮助（绘制）、编队栏（存活/全灭槽位）、主菜单「选项」项。"""

from __future__ import annotations

import pygame
import pytest

from pymc2.domain.entities.mech import Faction, Mech, Weapon
from pymc2.domain.entities.turret import Turret
from pymc2.domain.entities.vehicle import Vehicle
from pymc2.presentation.force_group_bar import draw_force_group_bar
from pymc2.presentation.keyboard_ref import KEYBOARD_REF_LINES, draw_keyboard_ref
from pymc2.presentation.main_menu import MENU_ITEMS, MainMenuState
from pymc2.presentation.mechlopedia import (
    MechlopediaState,
    draw_mechlopedia,
    handle_mechlopedia_event,
)
from pymc2.presentation.options_menu import (
    OptionsMenuState,
    draw_options_menu,
    handle_options_event,
)


def _keydown(key: int) -> pygame.event.Event:
    return pygame.event.Event(pygame.KEYDOWN, key=key)


@pytest.fixture()
def screen() -> pygame.Surface:
    pygame.init()
    try:
        yield pygame.display.set_mode((400, 300))
    finally:
        pygame.quit()


class TestOptionsMenuState:
    def test_init_and_move_cycle(self) -> None:
        state = OptionsMenuState(0.5, 0.6)
        assert (state.music_volume, state.betty_volume) == (0.5, 0.6)
        state.move(1)
        assert state.selected == 1
        state.move(1)
        assert state.selected == 0  # 环绕

    def test_adjust_steps_and_clamp(self) -> None:
        state = OptionsMenuState(0.95, 0.05)
        state.adjust(0.1)
        assert state.music_volume == 1.0  # 上钳
        state.adjust(0.1)
        assert state.music_volume == 1.0
        state.move(1)
        state.adjust(-0.1)
        assert state.betty_volume == 0.0  # 下钳
        state.adjust(-0.1)
        assert state.betty_volume == 0.0

    def test_event_results(self) -> None:
        state = OptionsMenuState(0.5, 0.5)
        assert handle_options_event(state, _keydown(pygame.K_RIGHT)) == "changed"
        assert state.music_volume == pytest.approx(0.6)
        assert handle_options_event(state, _keydown(pygame.K_LEFT)) == "changed"
        assert state.music_volume == pytest.approx(0.5)
        assert handle_options_event(state, _keydown(pygame.K_DOWN)) is None  # 移动非 changed
        assert state.selected == 1
        assert handle_options_event(state, _keydown(pygame.K_ESCAPE)) == "back"
        assert handle_options_event(state, _keydown(pygame.K_q)) is None  # 未消费

    def test_draw_smoke(self, screen: pygame.Surface) -> None:
        draw_options_menu(screen, OptionsMenuState(0.8, 0.9))
        colors = {screen.get_at((x, y))[:3] for x in range(0, 400, 8) for y in range(0, 300, 8)}
        assert len(colors) > 4  # 底/面板/条/字多色可辨


class TestMechlopediaState:
    def _units(self) -> list[object]:
        return [
            Mech("px-01", Faction.PLAYER, 100.0, 100.0, weapon=Weapon("ppc", 15, 500.0, 2.0)),
            Vehicle("ev-01", Faction.ENEMY, 300.0, 100.0),
            Turret("et-01", Faction.ENEMY, 400.0, 100.0),
        ]

    def test_move_wraps_and_unit_property(self) -> None:
        state = MechlopediaState(self._units())
        assert state.unit is not None and state.unit.id == "px-01"
        state.move(1)
        assert state.unit.id == "ev-01"
        state.move(-2)  # 环绕
        assert state.unit.id == "et-01"

    def test_event_consumption(self) -> None:
        state = MechlopediaState(self._units())
        assert handle_mechlopedia_event(state, _keydown(pygame.K_DOWN)) is True
        assert state.selected == 1
        assert handle_mechlopedia_event(state, _keydown(pygame.K_ESCAPE)) is False  # 退出走 battle 路由
        assert handle_mechlopedia_event(state, pygame.event.Event(pygame.KEYUP, key=pygame.K_DOWN)) is False

    def test_draw_smoke_all_kinds(self, screen: pygame.Surface) -> None:
        state = MechlopediaState(self._units())
        draw_mechlopedia(screen, state)
        colors = {screen.get_at((x, y))[:3] for x in range(0, 400, 6) for y in range(0, 300, 6)}
        assert len(colors) > 4
        state.move(2)  # Turret 卡（无 pilot 分支）
        draw_mechlopedia(screen, state)  # 不抛
        state.units = []
        draw_mechlopedia(screen, MechlopediaState([]))  # 空名册不抛


class TestKeyboardRefAndForceBar:
    def test_keyboard_ref_lines_and_draw(self, screen: pygame.Surface) -> None:
        assert len(KEYBOARD_REF_LINES) == 22  # H2 三行 + H3 五行 + H4 一行 + R4 相机两行 + R6 单指移动一行（R9 改写不增行）
        draw_keyboard_ref(screen)
        colors = {screen.get_at((x, y))[:3] for x in range(0, 400, 8) for y in range(0, 300, 8)}
        assert len(colors) > 4

    def test_force_group_bar_alive_and_dead(self, screen: pygame.Surface) -> None:
        service = _FakeService()
        draw_force_group_bar(screen, {1: ["a", "b"], 2: ["dead-1"]}, service)  # 槽 1 两活 / 槽 2 全灭
        colors = {screen.get_at((x, y))[:3] for x in range(0, 200, 4) for y in range(230, 266, 2)}
        assert len(colors) > 2  # 槽位底/边框/字多色可辨（y = 300-30-34 = 236 起）
        draw_force_group_bar(screen, {}, service)  # 空编队零绘制不抛

    def test_force_group_bar_empty_skips_draw(self, screen: pygame.Surface) -> None:
        before = pygame.image.tobytes(screen, "RGB")
        draw_force_group_bar(screen, {}, _FakeService())
        assert pygame.image.tobytes(screen, "RGB") == before  # 无编队逐字节恒等


class _FakeService:
    def get(self, uid: str) -> object | None:
        if uid.startswith("dead"):
            unit = Mech(uid, Faction.PLAYER, 0.0, 0.0)
            unit.take_damage(10_000)
            return unit
        return Mech(uid, Faction.PLAYER, 100.0, 100.0)


class TestMainMenuOptionsItem:
    def test_menu_items_include_options(self) -> None:
        assert MENU_ITEMS == ("新战役", "读档", "选项", "退出")  # 官方 Options 项语义
        menu = MainMenuState()
        menu.handle(_keydown(pygame.K_DOWN), (100, 100), 40)
        menu.handle(_keydown(pygame.K_DOWN), (100, 100), 40)
        assert menu.handle(_keydown(pygame.K_RETURN), (100, 100), 40) == "options"  # 第三项
