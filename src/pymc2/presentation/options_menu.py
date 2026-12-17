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


def draw_options_menu(surface: pygame.Surface, state: OptionsMenuState) -> None:
    """选项屏绘制：面板 + 两行音量条（选中高亮 + 百分比）。"""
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
