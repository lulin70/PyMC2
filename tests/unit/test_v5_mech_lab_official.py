"""V5 官方装配 Lab 屏单测（合成布局，CI 无资产可跑）。

直源依据：mcl_mc.fit（MechLabScreen.cpp:109）官方 800×600 机库准备屏——
Static0..46 图集铺底 + Button0=cancel(5,536,128,59)/Button1=accept(666,536,128,59)。
合成 Surface 复刻几何，断言解析→偏移→绘制→交互四链路。"""

from __future__ import annotations

import pygame

from pymc2.infrastructure.mc2_assets import ButtonLayout, PanelPiece
from pymc2.presentation.mech_lab import (
    CANCEL_RECT,
    CONFIRM_RECT,
    MechLabState,
    draw_mech_lab,
    handle_mech_lab_event,
)

WINDOW = (1280, 720)
OFFSET = (240, 60)  # 官方 800×600 画布 → 窗口居中


def _solid(width: int, height: int, color: tuple[int, int, int]) -> pygame.Surface:
    surface = pygame.Surface((width, height), pygame.SRCALPHA)
    surface.fill(color)
    return surface


def _layout() -> ButtonLayout:
    """合成官方布局：Button1=accept 蓝块（666,536）/Button0=cancel 灰块（5,536）
    + 一块背景铺底（0,0,800,600 深色）。"""
    return ButtonLayout(
        pieces=(
            PanelPiece(name="Static0", dest=(0, 0), surface=_solid(800, 600, (30, 34, 40))),
            PanelPiece(name="Button0", dest=(5, 536), surface=_solid(128, 59, (70, 76, 88))),
            PanelPiece(name="Button1", dest=(666, 536), surface=_solid(128, 59, (40, 90, 180))),
        ),
        canvas_origin=(0, 0),
        canvas_size=(800, 600),
        rp_text_pos=None,
        help_text_pos=None,
        dropteam_origin=None,
        dropteam_stride=160,
        compalette_top_pos=None,
    )


def test_official_button_rect_remapped() -> None:
    """官方按钮几何 = dest − canvas_origin + offset：accept (906,596)、cancel (245,596)。"""
    state = MechLabState(layout=_layout(), layout_offset=OFFSET)
    assert state.confirm_rect is not None
    assert state.confirm_rect.topleft == (666 + OFFSET[0], 536 + OFFSET[1])
    assert state.confirm_rect.size == (128, 59)
    assert state.cancel_rect is not None
    assert state.cancel_rect.topleft == (5 + OFFSET[0], 536 + OFFSET[1])


def test_no_layout_keeps_programmatic_rects() -> None:
    """无布局 → confirm/cancel rect None → 交互与绘制回退程序化常量（逐字节不变）。"""
    state = MechLabState()
    assert state.confirm_rect is None and state.cancel_rect is None
    surface = pygame.Surface(WINDOW)
    draw_mech_lab(surface, state)
    assert surface.get_at(CONFIRM_RECT.center)[:3] == (60, 180, 90)  # _OK 程序化按钮在场


def test_official_backdrop_blitted_and_programmatic_buttons_hidden() -> None:
    """有布局：官方背景/按钮位图上屏，程序化 CONFIRM/CANCEL 色块不再绘制。"""
    state = MechLabState(layout=_layout(), layout_offset=OFFSET)
    surface = pygame.Surface(WINDOW)
    draw_mech_lab(surface, state)
    # 官方背景铺底（画布空白带 (400,515) —— 程序化面板/按钮均未覆盖；程序化路径此处为 _BG）
    assert surface.get_at((240 + 400, 60 + 515))[:3] == (30, 34, 40)
    # 官方按钮位图（accept/cancel 左缘非文字区；中心已被本地文案标签覆盖）
    assert surface.get_at((state.confirm_rect.x + 12, state.confirm_rect.centery))[:3] == (40, 90, 180)
    assert surface.get_at((state.cancel_rect.x + 12, state.cancel_rect.centery))[:3] == (70, 76, 88)
    # 官方按钮文字标签（本地文案留痕——H1 先例）
    assert surface.get_at(state.confirm_rect.center)[:3] == (230, 230, 230)
    # 旧程序化按钮位置不再绘制（官方布局接管）
    assert surface.get_at(CONFIRM_RECT.center)[:3] != (60, 180, 90)
    assert surface.get_at(CANCEL_RECT.center)[:3] != (70, 76, 88)


def test_official_accept_click_confirms() -> None:
    """点击官方 accept 矩形 → on_confirm 触发（官方几何接管交互，非孤儿契约）。"""
    state = MechLabState(layout=_layout(), layout_offset=OFFSET)
    confirmed: list[object] = []
    state.on_confirm = confirmed.append
    event = pygame.event.Event(pygame.MOUSEBUTTONUP, pos=state.confirm_rect.center, button=1)
    assert handle_mech_lab_event(state, event) is True
    assert len(confirmed) == 1


def test_official_cancel_click_resets() -> None:
    """点击官方 cancel 矩形 → 配置复位（回退默认装配）。"""
    state = MechLabState(layout=_layout(), layout_offset=OFFSET)
    state.config.weapons.append(
        __import__("pymc2.domain.loadout", fromlist=["WeaponSlotConfig"]).WeaponSlotConfig("Laser Medium", "ct")
    )
    before_len = len(state.config.weapons)
    event = pygame.event.Event(pygame.MOUSEBUTTONUP, pos=state.cancel_rect.center, button=1)
    assert handle_mech_lab_event(state, event) is True
    assert len(state.config.weapons) != before_len
