"""G2 载入屏/开场叙事 e2e 用户旅程（docs/G123_MISSION_SYSTEMS_PLAN_20261217.md §2 G2）。

真实旅程复演（dummy 驱动 + 真事件泵）：任务选择确认 → 载入屏出现 → 跳过 →
继续；新战役选中首关 → 开场叙事屏 → 跳过 → 战役态返回；截图留痕
（docs/assets/uat_g2/——截图子门禁）。"""

from __future__ import annotations

import pygame
import pytest

import pymc2.main as main_module
from pymc2.presentation.load_screen import (
    IntroScreenState,
    LoadScreenState,
    draw_intro_screen,
    draw_load_screen,
)
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.services.mission_chain import MissionChain

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SHOT_DIR = "docs/assets/uat_g2"


@pytest.fixture()
def screen() -> pygame.Surface:
    pygame.init()
    surface = pygame.display.set_mode(SCREEN_SIZE)
    pygame.display.set_caption("PyMC2 G2 UAT")
    yield surface
    pygame.quit()


def _pump_key(key: int) -> None:
    pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=key))


def test_load_screen_full_run_and_skip_journey(screen: pygame.Surface) -> None:
    """载入屏旅程：满时长自然收口（返回 True）→ 事件跳过（单帧收口）→ QUIT 退出。

    墙上时钟断言只用于「跳过须显著快于满时长」（CI 时序抖动鲁棒：阈值放宽 1s）；
    满时长收口以模拟进度为准（LoadScreenState.done 单测已钉 1.2s 语义）。"""
    import time

    started = time.monotonic()
    assert main_module._run_load_screen(screen, pygame.time.Clock(), "m1 渡河突破口", duration_s=0.15)
    assert time.monotonic() - started < 5.0  # 短时长收口（防死循环护栏）
    started = time.monotonic()
    _pump_key(pygame.K_RETURN)  # 任意键跳过（官方载入等待语义）
    assert main_module._run_load_screen(screen, pygame.time.Clock(), "m1", duration_s=30.0)  # 单帧收口
    assert time.monotonic() - started < 1.0, "跳过未生效（满时长阻塞）"  # 跳过快 vs 满时长 30s
    pygame.event.post(pygame.event.Event(pygame.QUIT))
    assert main_module._run_load_screen(screen, pygame.time.Clock(), "m1", duration_s=30.0) is False
    for _ in pygame.event.get():
        pass  # 清残余 QUIT（后续用例隔离）


def test_intro_skip_and_quit_journey(screen: pygame.Surface) -> None:
    """开场叙事旅程：事件跳过（不等待全片长）→ QUIT 返回 False。"""
    _pump_key(pygame.K_SPACE)  # 跳过（SETTLEMENT_CONTINUE_KEYS 同口径任意键）
    assert main_module._run_intro(screen, pygame.time.Clock(), audio=None) is True
    pygame.event.post(pygame.event.Event(pygame.QUIT))
    assert main_module._run_intro(screen, pygame.time.Clock(), audio=None) is False
    for _ in pygame.event.get():
        pass


def test_menu_new_campaign_triggers_intro_journey(screen: pygame.Surface, monkeypatch: pytest.MonkeyPatch) -> None:
    """菜单选关旅程（F-A + G2 串接）：新战役 → 选首关 → 开场叙事屏触发 → 跳过 → 战役态返回。"""
    calls: list[tuple[str, str]] = []
    real_intro = main_module._run_intro

    def spy(surface: pygame.Surface, clock: pygame.time.Clock, audio: object, **kwargs: object) -> bool:
        calls.append(("intro", "called"))  # 接线证明：选中首关即调用（非孤儿契约）
        return real_intro(surface, clock, None)  # type: ignore[arg-type]

    monkeypatch.setattr(main_module, "_run_intro", spy)
    _pump_key(pygame.K_RETURN)  # 主菜单 ENTER = 新战役（campaign）
    _pump_key(pygame.K_RETURN)  # 任务选择 ENTER = 选中首关（index 0）
    _pump_key(pygame.K_ESCAPE)  # 开场叙事 ESC 跳过（任意键同口径）
    state = main_module._run_main_menu(screen, pygame.time.Clock(), MissionChain(), audio=None)
    assert calls == [("intro", "called")], "新战役首关未触发开场叙事屏"
    assert state is not None and state.mission_index == 0


def test_menu_quit_during_intro_aborts(screen: pygame.Surface, monkeypatch: pytest.MonkeyPatch) -> None:
    """开场叙事屏 QUIT → _run_main_menu 收口返回 None（战役不启动）。"""
    monkeypatch.setattr(main_module, "_run_intro", lambda surface, clock, audio, **kwargs: False)
    _pump_key(pygame.K_RETURN)  # 新战役
    _pump_key(pygame.K_RETURN)  # 选首关（叙事屏 QUIT）
    state = main_module._run_main_menu(screen, pygame.time.Clock(), MissionChain(), audio=None)
    assert state is None


def test_uat_screenshots(screen: pygame.Surface) -> None:
    """截图子门禁：载入屏（进度中段）+ 开场叙事（全揭示）目检证据。"""
    import os

    os.makedirs(SHOT_DIR, exist_ok=True)
    load_state = LoadScreenState("m1 渡河突破口")
    load_state.update(0.6)  # 进度中段
    draw_load_screen(screen, load_state)
    pygame.image.save(screen, f"{SHOT_DIR}/g2_load_screen.png")
    intro_state = IntroScreenState()
    intro_state.skip()
    draw_intro_screen(screen, intro_state)
    pygame.image.save(screen, f"{SHOT_DIR}/g2_intro.png")
    assert pygame.image.load(f"{SHOT_DIR}/g2_load_screen.png").get_size() == SCREEN_SIZE
    assert pygame.image.load(f"{SHOT_DIR}/g2_intro.png").get_size() == SCREEN_SIZE
