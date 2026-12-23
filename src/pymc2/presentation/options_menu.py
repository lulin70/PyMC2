"""G3 选项屏（docs/G123_MISSION_SYSTEMS_PLAN_20261217.md §2 G3）。

主菜单「选项」项（官方 MainMenu.cpp Options 项语义）→ 音量调节：←→ 0.1
步进调 Music/Betty（prefs.cpp MusicVolume/BettyVolume 官方键直源），落盘
save_volumes + AudioBus.set_volumes 即时生效（调用方接线）。"""

from __future__ import annotations

import pygame

from pymc2.presentation.main_menu import _menu_font

_VOLUME_ITEMS: tuple[str, ...] = ("音乐 MusicVolume", "语音 BettyVolume")  # 官方 prefs 键
_STEP = 0.1
_PANEL_BG = (16, 24, 32)
_PANEL_BORDER = (90, 130, 170)
_TITLE_COLOR = (230, 220, 180)
_ITEM_COLOR = (200, 200, 200)
_SELECTED_COLOR = (255, 210, 80)
_BAR_BG = (50, 58, 70)
_BAR_FILL = (92, 148, 226)


class OptionsMenuState:
    """选项屏纯逻辑：两项音量（0-1 钳制）+ ←→ 调节 + ↑↓ 选择。"""

    def __init__(self, music_volume: float, betty_volume: float) -> None:
        self.selected = 0
        self.music_volume = max(0.0, min(1.0, music_volume))
        self.betty_volume = max(0.0, min(1.0, betty_volume))

    def move(self, delta: int) -> None:
        self.selected = (self.selected + delta) % len(_VOLUME_ITEMS)

    def adjust(self, delta: float) -> None:
        """当前项 ±_STEP（0-1 钳制）。"""
        value = (self.music_volume if self.selected == 0 else self.betty_volume) + delta
        value = max(0.0, min(1.0, value))
        if self.selected == 0:
            self.music_volume = value
        else:
            self.betty_volume = value


def handle_options_click(
    state: OptionsMenuState,
    pos: tuple[int, int],
    *,
    offset: tuple[int, int] = (0, 0),
    has_layout: bool,
    screen_size: tuple[int, int] | None = None,
) -> str | None:
    """鼠标点击处理（波R1 修复：C2 只接键盘的鼠标盲区——用户实机点击取消/确定
    无响应缺陷）：官方位图布局 → 取消/确定钮（官方按钮几何 _CANCEL/_ACCEPT
    直源）返回 "back" + 音量条点击设值（audio 页 MusicVolume/BettyVolume 官方
    键语义——点击条上 x 比例直接定值）；程序化回退面板 → 音量条点击设值（面板
    几何与 _draw_options_procedural 同源）。返回 "back"/"changed"/None（未命中）。"""
    ox, oy = offset
    px, py = pos
    if has_layout:
        for dest in (_CANCEL_DEST, _ACCEPT_DEST):
            rect = pygame.Rect(dest[0] + ox, dest[1] + oy, _CANCEL_SIZE[0], _CANCEL_SIZE[1])
            if rect.collidepoint(px, py):
                return "back"  # 取消/确定同效（音量已即时落盘——自动落盘口径）
        bars = [pygame.Rect(ox + 300, oy + 238 + i * 72, 200, 12) for i in range(2)]
    else:
        if screen_size is None:
            return None
        width, height = screen_size
        panel_h = 40 + len(_VOLUME_ITEMS) * 64 + 46
        panel = pygame.Rect((width - 520) // 2, (height - panel_h) // 2, 520, panel_h)
        bars = [pygame.Rect(panel.x + 40, panel.y + 92 + i * 64, 320, 12) for i in range(2)]
    for i, bar in enumerate(bars):
        if bar.inflate(0, 24).collidepoint(px, py):  # 垂直容差（细条易点空）
            value = max(0.0, min(1.0, (px - bar.x) / bar.w))
            if i == 0:
                state.music_volume = value
            else:
                state.betty_volume = value
            return "changed"
    return None


def handle_options_event(state: OptionsMenuState, event: pygame.event.Event) -> str | None:
    """事件 → 结果（"back" = ESC 返回 / "changed" = 音量已调 / None = 未消费）。"""
    if event.type != pygame.KEYDOWN:
        return None
    if event.key == pygame.K_ESCAPE:
        return "back"
    if event.key in (pygame.K_UP, pygame.K_w):
        state.move(-1)
    elif event.key in (pygame.K_DOWN, pygame.K_s):
        state.move(1)
    elif event.key == pygame.K_LEFT:
        state.adjust(-_STEP)
        return "changed"
    elif event.key == pygame.K_RIGHT:
        state.adjust(_STEP)
        return "changed"
    return None


# C2 官方几何直源（mcl_options.fit）：四页签 @132（graphics/audio/gameplay/
# hotkeys）+ cancel/accept @525——按钮 tga 无内嵌文字（官方 TextID 字体渲染），
# PyMC2 文案中心叠加（_blit_label 同语义）。
_TAB_LABEL_DESTS = ((95, 132), (247, 132), (399, 132), (550, 132))
_TAB_LABELS = ("画质", "音频", "玩法", "热键")
_CANCEL_DEST = (144, 525)
_CANCEL_SIZE = (176, 40)
_ACCEPT_DEST = (481, 525)


def draw_options_menu(
    surface: pygame.Surface,
    state: OptionsMenuState,
    layout: object | None = None,
    offset: tuple[int, int] = (0, 0),
) -> None:
    """选项屏绘制（C2 位图化双路径）：官方 mcl_options.fit Statics 铺底 +
    页签/按钮文案中心叠加（官方 TextID 语义）+ 音量控件叠加（audio 页
    MusicVolume/BettyVolume 官方键语义——MVP 现有条形控件映射）；layout
    缺失 → 现状程序化面板逐字节不变（回退红线）。画布 800×600 → offset
    居中（官方口径窗口映射）。"""
    if layout is None:
        _draw_options_procedural(surface, state)
        return
    ox, oy = offset
    surface.fill((0, 0, 0))  # 官方拼贴不满窗——清屏防跨屏文字残留
    for piece in layout.pieces:  # type: ignore[attr-defined]
        surface.blit(piece.surface, (piece.dest[0] + ox, piece.dest[1] + oy))
    font_label, font_item, font_hint = _menu_font(17), _menu_font(16), _menu_font(14)
    if font_label is None:
        return
    for (bx, by), label in zip(_TAB_LABEL_DESTS, _TAB_LABELS, strict=True):
        rendered = font_label.render(label, True, _TITLE_COLOR)
        surface.blit(rendered, rendered.get_rect(center=(bx + ox + 88, by + oy + 16)))
    for dest, label in ((_CANCEL_DEST, "取消"), (_ACCEPT_DEST, "确定")):
        rendered = font_label.render(label, True, _TITLE_COLOR)
        surface.blit(rendered, rendered.get_rect(center=(dest[0] + ox + _CANCEL_SIZE[0] // 2, dest[1] + oy + 20)))
    # 音量控件叠加（官方 audio 页键直源语义）：页签内容区（Rect1 内）两行条形。
    values = (state.music_volume, state.betty_volume)
    for i, item in enumerate(_VOLUME_ITEMS):
        color = _SELECTED_COLOR if i == state.selected else _ITEM_COLOR
        surface.blit(font_item.render(item, True, color), (ox + 300, oy + 210 + i * 72))
        bar = pygame.Rect(ox + 300, oy + 238 + i * 72, 200, 12)
        pygame.draw.rect(surface, _BAR_BG, bar, border_radius=3)
        pygame.draw.rect(surface, _BAR_FILL, (bar.x, bar.y, round(bar.w * values[i]), bar.h), border_radius=3)
        pct = font_item.render(f"{values[i] * 100:.0f}%", True, color)
        surface.blit(pct, (bar.right + 12, bar.y - 6))
    surface.blit(
        font_hint.render("←→ 调节 · ↑↓ 选择 · ESC 返回（自动落盘）", True, (120, 128, 140)), (ox + 280, oy + 330)
    )


def _draw_options_procedural(surface: pygame.Surface, state: OptionsMenuState) -> None:
    """程序化选项屏（现状口径——官方件缺失回退，逐字节不变）。"""
    surface.fill((8, 12, 18))
    w, h = surface.get_size()
    panel_w, panel_h = 520, 40 + len(_VOLUME_ITEMS) * 64 + 46
    panel = pygame.Rect((w - panel_w) // 2, (h - panel_h) // 2, panel_w, panel_h)
    pygame.draw.rect(surface, _PANEL_BG, panel, border_radius=8)
    pygame.draw.rect(surface, _PANEL_BORDER, panel, 2, border_radius=8)
    title = _menu_font(24, bold=True).render("选项", True, _TITLE_COLOR)
    surface.blit(title, title.get_rect(center=(panel.centerx, panel.y + 24)))
    values = (state.music_volume, state.betty_volume)
    font = _menu_font(16)
    for i, item in enumerate(_VOLUME_ITEMS):
        color = _SELECTED_COLOR if i == state.selected else _ITEM_COLOR
        surface.blit(font.render(item, True, color), (panel.x + 40, panel.y + 64 + i * 64))
        bar = pygame.Rect(panel.x + 40, panel.y + 92 + i * 64, 320, 12)
        pygame.draw.rect(surface, _BAR_BG, bar, border_radius=3)
        pygame.draw.rect(surface, _BAR_FILL, (bar.x, bar.y, round(bar.w * values[i]), bar.h), border_radius=3)
        pct = font.render(f"{values[i] * 100:.0f}%", True, color)
        surface.blit(pct, (bar.right + 14, bar.y - 6))
    hint = _menu_font(13).render("←→ 调节 · ↑↓ 选择 · ESC 返回（自动落盘）", True, (120, 128, 140))
    surface.blit(hint, hint.get_rect(center=(panel.centerx, panel.bottom - 22)))
