"""G2 载入屏/开场叙事屏单测（docs/G123_MISSION_SYSTEMS_PLAN_20261217.md §2 G2）。

状态机语义（LoadScreen ≥1.2s 进度步进可跳过 / Intro 叙事行步进可跳过）+ 绘制
烟囱测试（非全黑——标题卡/进度条/叙事行渲染）。"""

from __future__ import annotations

import pygame
import pytest

from pymc2.presentation.load_screen import (
    INTRO_LINES,
    LOAD_SCREEN_MIN_S,
    IntroScreenState,
    LoadScreenState,
    draw_intro_screen,
    draw_load_screen,
)


@pytest.fixture()
def screen() -> pygame.Surface:
    pygame.init()
    try:
        yield pygame.display.set_mode((320, 240))
    finally:
        pygame.quit()


class TestLoadScreenState:
    def test_min_duration_constant(self) -> None:
        assert LOAD_SCREEN_MIN_S == 1.2  # DOD：≥1.2s

    def test_progress_steps_and_done(self) -> None:
        state = LoadScreenState("任务 1 渡河突破口", 1.2)
        assert state.progress == 0.0 and state.done is False
        state.update(0.6)
        assert state.progress == pytest.approx(0.5)
        state.update(0.6)
        assert state.done is True
        state.update(0.6)  # 收口后幂等
        assert state.progress == 1.0

    def test_skip_reaches_done(self) -> None:
        state = LoadScreenState("t", 5.0)
        state.skip()
        assert state.done is True and state.progress == 1.0

    def test_negative_dt_ignored(self) -> None:
        state = LoadScreenState("t", 1.0)
        state.update(-1.0)
        assert state.elapsed_s == 0.0


class TestIntroScreenState:
    def test_revealed_steps(self) -> None:
        state = IntroScreenState()
        assert state.revealed == 1  # 标题卡首帧即现
        state.update(1.0)
        assert state.revealed == 1
        state.update(0.7)  # 1.7s → 第二行
        assert state.revealed == 2
        state.skip()
        assert state.done is True and state.revealed == len(INTRO_LINES)

    def test_done_after_full_reveal_and_hold(self) -> None:
        state = IntroScreenState()
        while not state.done:
            state.update(0.1)
        assert state.revealed == len(INTRO_LINES)

    def test_narrative_lines_story(self) -> None:
        assert len(INTRO_LINES) == 4  # 开场叙事四行（剧情步进语义）


class TestDrawSmoke:
    def test_draw_load_screen_not_black(self, screen: pygame.Surface) -> None:
        state = LoadScreenState("任务 1 渡河突破口", 1.0)
        state.update(0.5)
        draw_load_screen(screen, state)
        colors = {screen.get_at((x, y))[:3] for x in range(0, 320, 8) for y in range(0, 240, 8)}
        assert len(colors) > 3  # 底色/条/字多色可辨

    def test_draw_intro_screen_not_black(self, screen: pygame.Surface) -> None:
        state = IntroScreenState()
        state.skip()
        draw_intro_screen(screen, state)
        colors = {screen.get_at((x, y))[:3] for x in range(0, 320, 8) for y in range(0, 240, 8)}
        assert len(colors) > 3  # 标题卡 + 叙事行多色可辨
