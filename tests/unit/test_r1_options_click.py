"""波R1 选项屏鼠标点击单测：handle_options_click（用户实机缺陷回归钉测——
C2 只接键盘的鼠标盲区：点击取消/确定无响应）。

官方布局按钮几何（_CANCEL/_ACCEPT dest 直源）+ 音量条点击设值（点击条上 x
比例直接定值）+ 画布 offset 换算（SHELL_OFFSET 240,60）+ 程序化面板几何。"""

from __future__ import annotations

from pymc2.presentation.options_menu import OptionsMenuState, handle_options_click

SHELL_OFFSET = (240, 60)  # 与 main.py SHELL_OFFSET 同口径（官方 800×600 画布居中）
_CANCEL_CENTER = (144 + 176 // 2, 525 + 40 // 2)  # 官方取消钮画布内中心
_ACCEPT_CENTER = (481 + 176 // 2, 525 + 40 // 2)  # 官方确定钮画布内中心


def _screen_pos(canvas_pos: tuple[int, int], offset: tuple[int, int]) -> tuple[int, int]:
    """画布坐标 → 屏幕坐标（offset 换算——用户实点的是屏幕像素）。"""
    return (canvas_pos[0] + offset[0], canvas_pos[1] + offset[1])


class TestOptionsClick:
    """handle_options_click：按钮命中/音量条设值/offset 换算/未命中。"""

    def test_cancel_and_accept_buttons(self) -> None:
        """官方布局：点击取消/确定钮 → "back"（用户实机缺陷回归——修复前 None 卡死）。"""
        state = OptionsMenuState(0.5, 0.5)
        assert (
            handle_options_click(state, _screen_pos(_CANCEL_CENTER, SHELL_OFFSET), offset=SHELL_OFFSET, has_layout=True)
            == "back"
        )
        assert (
            handle_options_click(state, _screen_pos(_ACCEPT_CENTER, SHELL_OFFSET), offset=SHELL_OFFSET, has_layout=True)
            == "back"
        )
        # 原点直点（未换算的画布坐标——回归钉死 offset 换算必要）
        assert handle_options_click(state, _CANCEL_CENTER, offset=SHELL_OFFSET, has_layout=True) is None

    def test_volume_bar_click_sets_value(self) -> None:
        """音量条点击设值：点击条 60% 处 → music_volume≈0.6；第二条 → betty。"""
        state = OptionsMenuState(0.0, 0.0)
        bar_x = 300 + 200 * 6 // 10  # 条 60% 处（画布内）
        assert (
            handle_options_click(state, _screen_pos((bar_x, 244), SHELL_OFFSET), offset=SHELL_OFFSET, has_layout=True)
            == "changed"
        )
        assert state.music_volume == 0.6
        assert (
            handle_options_click(
                state, _screen_pos((bar_x, 244 + 72), SHELL_OFFSET), offset=SHELL_OFFSET, has_layout=True
            )
            == "changed"
        )
        assert state.betty_volume == 0.6

    def test_bar_click_proportional(self) -> None:
        """条内点击按 x 比例定值：左端 0 / 90% 处 0.9（pygame Rect 右缘半开——端点内取值）。"""
        state = OptionsMenuState(0.5, 0.5)
        assert (
            handle_options_click(state, _screen_pos((300, 244), SHELL_OFFSET), offset=SHELL_OFFSET, has_layout=True)
            == "changed"
        )
        assert state.music_volume == 0.0
        assert (
            handle_options_click(state, _screen_pos((480, 244), SHELL_OFFSET), offset=SHELL_OFFSET, has_layout=True)
            == "changed"
        )
        assert state.music_volume == 0.9

    def test_miss_returns_none(self) -> None:
        """未命中（页签/空白区）→ None（零扰动）。"""
        state = OptionsMenuState(0.5, 0.5)
        assert (
            handle_options_click(state, _screen_pos((132, 148), SHELL_OFFSET), offset=SHELL_OFFSET, has_layout=True)
            is None
        )

    def test_procedural_panel_bar(self) -> None:
        """程序化回退面板：音量条点击设值（面板几何同源计算）。"""
        state = OptionsMenuState(0.0, 0.0)
        size = (1280, 720)
        panel_x = (1280 - 520) // 2
        panel_y = (720 - (40 + 128 + 46)) // 2
        bar_x = panel_x + 40 + 320 * 5 // 10  # 条 50% 处
        assert (
            handle_options_click(state, (bar_x, panel_y + 92 + 6), offset=(0, 0), has_layout=False, screen_size=size)
            == "changed"
        )
        assert state.music_volume == 0.5

    def test_state_mutation_only_on_hit(self) -> None:
        """未命中不改状态（音量零扰动）。"""
        state = OptionsMenuState(0.3, 0.7)
        handle_options_click(state, (10, 10), offset=SHELL_OFFSET, has_layout=True)
        assert (state.music_volume, state.betty_volume) == (0.3, 0.7)
