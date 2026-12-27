"""波R1 选项屏鼠标点击单测：handle_options_click（用户实机缺陷回归钉测——
C2 只接键盘的鼠标盲区：点击取消/确定无响应）。

官方布局按钮几何（_CANCEL/_ACCEPT dest 直源）+ 音量条点击设值（点击条上 x
比例直接定值）+ 画布 offset 换算（SHELL_OFFSET 240,60）+ 程序化面板几何。"""

from __future__ import annotations

import pygame

from pymc2.presentation.options_menu import (
    OptionsMenuState,
    draw_options_menu,
    handle_options_click,
    handle_options_event,
)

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
        """空白区未命中 → None（页签零扰动——页签命中单独测）。"""
        state = OptionsMenuState(0.5, 0.5)
        assert (
            handle_options_click(state, _screen_pos((700, 200), SHELL_OFFSET), offset=SHELL_OFFSET, has_layout=True)
            is None
        )
        assert state.selected_tab == 1  # 页签零扰动

    def test_tab_click_switches(self) -> None:
        """波R2 回归钉测（用户实机缺陷：页签点击无响应）：四页签命中切换。"""
        state = OptionsMenuState(0.5, 0.5)
        assert state.selected_tab == 1  # 缺省音频页
        for dest_x, expected in ((95, 0), (247, 1), (399, 2), (550, 3)):
            assert (
                handle_options_click(
                    state, _screen_pos((dest_x + 76, 148), SHELL_OFFSET), offset=SHELL_OFFSET, has_layout=True
                )
                is None
            )
            assert state.selected_tab == expected
        # 音量条区域不再被误触（非音频页无条）——切回音频页后条点击仍设值
        handle_options_click(state, _screen_pos((247 + 76, 148), SHELL_OFFSET), offset=SHELL_OFFSET, has_layout=True)
        assert state.selected_tab == 1
        assert (
            handle_options_click(state, _screen_pos((420, 244), SHELL_OFFSET), offset=SHELL_OFFSET, has_layout=True)
            == "changed"
        )
        assert state.music_volume == 0.6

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


class TestTabStateR2:
    """波R2 页签状态/键盘/绘制：TAB 循环 + 音量键页门控 + 各页绘制 smoke。"""

    def test_tab_keyboard_cycle(self) -> None:
        """TAB 循环页签（1→2→3→0→1）。"""
        pygame.init()
        try:
            state = OptionsMenuState(0.5, 0.5)
            assert state.selected_tab == 1
            handle_options_event(state, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_TAB))
            assert state.selected_tab == 2
            handle_options_event(state, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_TAB))
            handle_options_event(state, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_TAB))
            handle_options_event(state, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_TAB))
            assert state.selected_tab == 1
        finally:
            pygame.quit()

    def test_volume_keys_gated_to_audio_tab(self) -> None:
        """←→ 音量调节仅音频页生效；画质页 W11 有真控件（←→ 切全屏开关——
        display_changed；音量零扰动）；玩法页 None 零扰动。"""
        pygame.init()
        try:
            state = OptionsMenuState(0.5, 0.5)
            state.full_screen = False
            state.selected_tab = 0  # 画质页（W11 全屏开关）
            assert handle_options_event(state, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RIGHT)) == (
                "display_changed"
            )
            assert state.music_volume == 0.5  # 音量零扰动
            assert state.full_screen is True
            state.selected_tab = 1  # 音频页
            assert handle_options_event(state, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RIGHT)) == "changed"
            assert state.music_volume == 0.6
            state.selected_tab = 2  # 玩法页（说明面，无控件）
            assert handle_options_event(state, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RIGHT)) is None
            assert state.music_volume == 0.6
        finally:
            pygame.quit()

    def test_tab_pages_draw(self) -> None:
        """四页绘制 smoke（官方位图布局路径）：切页后 draw 不崩。"""
        from types import SimpleNamespace

        pygame.init()
        pygame.display.set_mode((800, 600))  # convert 依赖显示面（C1/C4 同口径）
        try:
            surface = pygame.Surface((1280, 720))
            state = OptionsMenuState(0.4, 0.6)
            layout_stub = SimpleNamespace(pieces=[])
            for tab in range(4):
                state.selected_tab = tab
                draw_options_menu(surface, state, layout=layout_stub, offset=SHELL_OFFSET)
            state.selected_tab = 1
            draw_options_menu(surface, state, layout=None, offset=(0, 0))  # 程序化回退路径
        finally:
            pygame.quit()
