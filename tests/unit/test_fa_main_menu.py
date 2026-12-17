"""F-A 战役菜单纯逻辑单测（docs/DEBT_REMEDIATION_PLAN_20261217.md §2 F-A）。

官方语义对照：MainMenu.cpp New Campaign/Load Game/Exit 三项（Multiplayer/
Options 超出单机复刻范围留痕）+ MissionSelectionScreen 任务列表/ESC 返回。"""

from __future__ import annotations

import pygame

from pymc2.presentation.main_menu import (
    MENU_ITEMS,
    MainMenuState,
    MissionSelectState,
    mission_titles,
)


def _keydown(key: int, mod: int = 0) -> pygame.event.Event:
    return pygame.event.Event(pygame.KEYDOWN, key=key, mod=mod)


_ORIGIN = (100, 100)
_STEP = 40


class TestMainMenuState:
    def test_keyboard_navigate_and_activate(self) -> None:
        menu = MainMenuState()
        menu.handle(_keydown(pygame.K_DOWN), _ORIGIN, _STEP)
        assert menu.selected == 1
        assert menu.handle(_keydown(pygame.K_RETURN), _ORIGIN, _STEP) == "load"
        menu.handle(
            _keydown(
                pygame.K_UP,
            ),
            _ORIGIN,
            _STEP,
        )  # type: ignore[arg-type]
        assert menu.selected == 0
        assert menu.handle(_keydown(pygame.K_RETURN), _ORIGIN, _STEP) == "campaign"

    def test_wrap_and_escape_quit(self) -> None:
        menu = MainMenuState()
        menu.handle(_keydown(pygame.K_UP), _ORIGIN, _STEP)
        assert menu.selected == len(MENU_ITEMS) - 1  # 环绕
        assert menu.handle(_keydown(pygame.K_ESCAPE), _ORIGIN, _STEP) == "quit"

    def test_mouse_hover_and_click(self) -> None:
        menu = MainMenuState()
        menu.handle(pygame.event.Event(pygame.MOUSEMOTION, pos=(120, 100 + 2 * _STEP)), _ORIGIN, _STEP)
        assert menu.selected == 2  # 悬停第三项
        assert (
            menu.handle(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=(120, 100), button=1), _ORIGIN, _STEP)
            == "campaign"
        )
        assert menu.handle(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=(900, 400), button=1), _ORIGIN, _STEP) is None


class TestMissionSelectState:
    def test_select_and_start(self) -> None:
        select = MissionSelectState(("1. 渡河突破口", "2. 山脊伏击", "3. 决战高墙"))
        select.handle(_keydown(pygame.K_DOWN), _ORIGIN, 36)
        assert select.handle(_keydown(pygame.K_RETURN), _ORIGIN, 36) == 1  # 选中第 2 关

    def test_escape_returns_back(self) -> None:
        select = MissionSelectState(("1. A", "2. B"))
        assert select.handle(_keydown(pygame.K_ESCAPE), _ORIGIN, 36) == -1

    def test_mouse_click_row(self) -> None:
        select = MissionSelectState(("1. A", "2. B", "3. C"))
        assert (
            select.handle(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=(200, 100 + 2 * 36), button=1), _ORIGIN, 36)
            == 2
        )

    def test_mission_titles_format(self) -> None:
        class FakeDef:
            title = "渡河突破口"

        assert mission_titles([FakeDef()]) == ("1. 渡河突破口",)
