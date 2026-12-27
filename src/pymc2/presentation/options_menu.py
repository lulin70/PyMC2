"""G3 选项屏（docs/G123_MISSION_SYSTEMS_PLAN_20261217.md §2 G3）。

主菜单「选项」项（官方 MainMenu.cpp Options 项语义）→ 音量调节：←→ 0.1
步进调 Music/Betty（prefs.cpp MusicVolume/BettyVolume 官方键直源），落盘
save_volumes + AudioBus.set_volumes 即时生效（调用方接线）。

W11 Mac 画面包：画质页全屏开关（prefs.cpp:191 FullScreen 官方键直源——
返回 "display_changed" 由调用方重建 set_mode）；热键页键位重绑（WASD 四向
+ F/Q 六动作——keymap.py prefs "KeyBindings" 节持久化 + 冲突检测，重绑
即时生效）。"""

from __future__ import annotations

from pathlib import Path

import pygame

from pymc2.infrastructure.keymap import (
    ACTION_LABELS,
    BINDINGS,
    REBINDABLE_ACTIONS,
    key_label,
    set_binding,
)
from pymc2.presentation.keyboard_ref import KEYBOARD_REF_LINES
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
    """选项屏纯逻辑（波R2）：四页签（画质/音频/玩法/热键——官方 fit 页签语义）
    + 音频页两项音量（0-1 钳制）+ ←→ 调节 + ↑↓ 选择 + TAB 循环页。
    W11：画质页全屏开关（full_screen 布尔——prefs.cpp:191 官方键）；热键页
    六动作重绑（hotkey_selected + rebinding 监听态 + bind_message 冲突提示）。"""

    def __init__(self, music_volume: float, betty_volume: float) -> None:
        self.selected = 0
        self.selected_tab = 1  # 缺省音频页（MVP 主控件=音量）
        self.music_volume = max(0.0, min(1.0, music_volume))
        self.betty_volume = max(0.0, min(1.0, betty_volume))
        # W11 画质页：全屏开关（运行态由调用方注入——缺省读 prefs 由 main 接线）。
        self.full_screen: bool | None = None
        # W11 热键页：选中动作下标 + 监听态（None = 浏览；str = 等待按键的动作）
        # + 最近一次重绑结果提示（冲突/成功）。
        self.hotkey_selected = 0
        self.rebinding: str | None = None
        self.bind_message = ""
        self.bind_path: Path | None = None  # W11 重绑落盘路径（None = 真 prefs——测试注入 tmp 防污染）

    def move(self, delta: int) -> None:
        self.selected = (self.selected + delta) % len(_VOLUME_ITEMS)

    def cycle_tab(self, delta: int) -> None:
        """页签循环（TAB 键/点击共用——波R2 页签切换）。"""
        self.selected_tab = (self.selected_tab + delta) % len(_TAB_LABELS)

    def adjust(self, delta: float) -> None:
        """当前项 ±_STEP（0-1 钳制）。"""
        value = (self.music_volume if self.selected == 0 else self.betty_volume) + delta
        value = max(0.0, min(1.0, value))
        if self.selected == 0:
            self.music_volume = value
        else:
            self.betty_volume = value

    def toggle_fullscreen(self) -> bool:
        """W11 画质页全屏开关翻转（返回新值；落盘由调用方 save_window_prefs）。"""
        self.full_screen = not bool(self.full_screen)
        return self.full_screen

    def hotkey_move(self, delta: int) -> None:
        """热键页动作选择（↑↓——REBINDABLE_ACTIONS 环形）。"""
        self.hotkey_selected = (self.hotkey_selected + delta) % len(REBINDABLE_ACTIONS)

    def hotkey_bind(self, key: int) -> bool:
        """W11 监听态按键落绑：keymap.set_binding（冲突/固定键拒绝 → bind_message
        提示；成功 → BINDINGS 原地更新 + 落盘）。返回是否落绑成功（False = 提示态）。"""
        if self.rebinding is None:
            return False
        action = self.rebinding
        self.rebinding = None
        conflict = set_binding(action, key, self.bind_path)
        if conflict == "arrow":
            self.bind_message = "方向键组固定保留（防失联）"
            return False
        if conflict == "invalid":
            self.bind_message = "仅支持字母键重绑"
            return False
        if conflict is not None:
            self.bind_message = f"与「{ACTION_LABELS.get(conflict, conflict)}」冲突"
            return False
        self.bind_message = f"{ACTION_LABELS[action]} → {key_label(key)} 已生效"
        return True

    def hotkey_cancel(self) -> None:
        """监听态取消（ESC——不改绑定）。"""
        if self.rebinding is not None:
            self.rebinding = None
            self.bind_message = ""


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
    几何与 _draw_options_procedural 同源）。W11：画质页开关行点击切换（返回
    "display_changed"）、热键页动作行点击进入监听。返回 "back"/"changed"/
    "display_changed"/None（未命中）。"""
    ox, oy = offset
    px, py = pos
    if has_layout:
        # 页签切换（波R2：用户实机缺陷——页签点击无响应）：官方四页签几何直源
        for i, (bx, by) in enumerate(_TAB_LABEL_DESTS):
            if pygame.Rect(bx + ox, by + oy, 152, 32).collidepoint(px, py):
                state.selected_tab = i
                return None  # 状态已切（无落盘面）
        for dest in (_CANCEL_DEST, _ACCEPT_DEST):
            rect = pygame.Rect(dest[0] + ox, dest[1] + oy, _CANCEL_SIZE[0], _CANCEL_SIZE[1])
            if rect.collidepoint(px, py):
                return "back"  # 取消/确定同效（音量已即时落盘——自动落盘口径）
        # W11 画质页开关行点击（_draw_tab_page tab0 行位直源 210）
        if state.selected_tab == 0 and pygame.Rect(ox + 280, oy + 202, 320, 32).collidepoint(px, py):
            state.toggle_fullscreen()
            return "display_changed"
        # W11 热键页动作行点击进入监听（六动作双列 3 行——_draw_tab_page tab3 直源）
        if state.selected_tab == 3:
            for i, action in enumerate(REBINDABLE_ACTIONS):
                col = 0 if i < 3 else 1
                row = i - col * 3
                if pygame.Rect(ox + 250 + col * 220, oy + 182 + row * 26, 200, 26).collidepoint(px, py):
                    state.hotkey_selected = i
                    state.rebinding = action
                    state.bind_message = ""
                    return None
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
    """事件 → 结果（"back" = ESC 返回 / "changed" = 音量已调 / "display_changed"
    = 全屏开关翻转（W11——调用方重建 set_mode）/ "bindings_changed" = 重绑
    落盘 / None = 未消费）。

    波R2：TAB 循环页签；↑↓/←→ 音量调节仅音频页生效（页签语义后各页独立）。
    W11：热键页监听态（rebinding）吞掉全部 KEYDOWN（字母落绑/ESC 取消）；
    画质页 ENTER/←→ 切全屏开关。"""
    if event.type != pygame.KEYDOWN:
        return None
    if state.rebinding is not None:
        # W11 监听态：任意键先过 ESC 取消，再试落绑（字母落绑/冲突提示）。
        if event.key == pygame.K_ESCAPE:
            state.hotkey_cancel()
            return None
        return "bindings_changed" if state.hotkey_bind(event.key) else None
    if event.key == pygame.K_ESCAPE:
        return "back"
    if event.key == pygame.K_TAB:
        state.cycle_tab(1)
        return None
    if state.selected_tab == 0:  # W11 画质页：全屏开关（ENTER/←→ 切换）
        if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_LEFT, pygame.K_RIGHT):
            state.toggle_fullscreen()
            return "display_changed"
        return None
    if state.selected_tab == 3:  # W11 热键页：↑↓ 选择动作 + ENTER 进入监听
        if event.key in (pygame.K_UP, pygame.K_w):
            state.hotkey_move(-1)
        elif event.key in (pygame.K_DOWN, pygame.K_s):
            state.hotkey_move(1)
        elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            state.rebinding = REBINDABLE_ACTIONS[state.hotkey_selected]
            state.bind_message = ""
        return None
    if state.selected_tab != 1:
        return None  # 非音频页：无音量控件面（画质/玩法页说明、热键页只读）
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
    for i, ((bx, by), label) in enumerate(zip(_TAB_LABEL_DESTS, _TAB_LABELS, strict=True)):
        # 页签高亮（波R2：选中页金色——视觉反馈与点击切换配套）
        color = _SELECTED_COLOR if i == state.selected_tab else _TITLE_COLOR
        rendered = font_label.render(label, True, color)
        surface.blit(rendered, rendered.get_rect(center=(bx + ox + 88, by + oy + 16)))
    for dest, label in ((_CANCEL_DEST, "取消"), (_ACCEPT_DEST, "确定")):
        rendered = font_label.render(label, True, _TITLE_COLOR)
        surface.blit(rendered, rendered.get_rect(center=(dest[0] + ox + _CANCEL_SIZE[0] // 2, dest[1] + oy + 20)))
    _draw_tab_page(surface, state, ox, oy, font_item, font_hint)


def _draw_tab_page(
    surface: pygame.Surface,
    state: OptionsMenuState,
    ox: int,
    oy: int,
    font_item: pygame.font.Font,
    font_hint: pygame.font.Font,
) -> None:
    """页内容分派（波R2）：音频=音量条（MVP 现有控件）；热键页=W11 六动作
    重绑列表（↑↓ 选择 + ENTER 监听）+ 官方键位表真数据（下移留白）；画质页
    =W11 全屏开关（ENTER/←→ 切换，prefs.cpp:191 官方键直源）；玩法页说明行
    （诚实留痕，不做假开关）。"""
    if state.selected_tab == 0:  # W11 画质页：全屏开关 + 分辨率留痕
        color = _SELECTED_COLOR
        mark = "开" if state.full_screen else "关"
        surface.blit(font_item.render("全屏 FullScreen", True, color), (ox + 280, oy + 210))
        surface.blit(font_item.render(f"[{mark}]", True, _BAR_FILL), (ox + 470, oy + 210))
        surface.blit(
            font_hint.render(
                "ENTER/←→ 切换 · Alt+Enter 战斗中同效 · 逻辑分辨率固定 1280×720（SCALED 物理上屏）",
                True,
                (120, 128, 140),
            ),
            (ox + 280, oy + 246),
        )
        surface.blit(
            font_hint.render(
                "原版 ResolutionX/Y 分辨率档位留痕：布局画布 1280×720，SCALED 负责物理清晰度", True, (120, 128, 140)
            ),
            (ox + 280, oy + 272),
        )
        surface.blit(font_hint.render("TAB 切页 · ESC 返回", True, (120, 128, 140)), (ox + 340, oy + 340))
        return
    if state.selected_tab == 1:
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
            font_hint.render("←→ 调节 · ↑↓ 选择 · TAB 切页 · ESC 返回（自动落盘）", True, (120, 128, 140)),
            (ox + 280, oy + 330),
        )
        return
    if state.selected_tab == 3:  # W11 热键页：六动作重绑列表 + 官方键位表真数据
        col_x = (ox + 250, ox + 470)
        for i, action in enumerate(REBINDABLE_ACTIONS):
            col = 0 if i < 3 else 1
            y = oy + 190 + (i - col * 3) * 26
            selected = i == state.hotkey_selected
            color = _SELECTED_COLOR if selected else _ITEM_COLOR
            surface.blit(font_item.render(ACTION_LABELS[action], True, color), (col_x[col], y))
            surface.blit(font_item.render(key_label(BINDINGS[action]), True, _BAR_FILL), (col_x[col] + 90, y))
        if state.rebinding is not None:
            hint = f"按新键重绑「{ACTION_LABELS[state.rebinding]}」· ESC 取消"
            surface.blit(font_hint.render(hint, True, _SELECTED_COLOR), (ox + 280, oy + 288))
        elif state.bind_message:
            surface.blit(font_hint.render(state.bind_message, True, _SELECTED_COLOR), (ox + 280, oy + 288))
        else:
            surface.blit(
                font_hint.render("↑↓ 选择 · ENTER 重绑（即时生效）· 箭头键组固定保留", True, (120, 128, 140)),
                (ox + 280, oy + 288),
            )
        lines = KEYBOARD_REF_LINES
        base_y = oy + 320
        for i, (key, desc) in enumerate(lines):
            col = 0 if i < (len(lines) + 1) // 2 else 1
            y = base_y + (i - col * ((len(lines) + 1) // 2)) * 24
            surface.blit(font_item.render(key, True, _SELECTED_COLOR), (col_x[col], y))
            surface.blit(font_hint.render(desc, True, _ITEM_COLOR), (col_x[col] + 110, y + 2))
        surface.blit(font_hint.render("TAB 切页 · ESC 返回", True, (120, 128, 140)), (ox + 340, oy + 540))
        return
    page = _TAB_INFO[state.selected_tab]
    for i, line in enumerate(page):
        color = _TITLE_COLOR if i == 0 else _ITEM_COLOR
        surface.blit(font_item.render(line, True, color), (ox + 280, oy + 210 + i * 30))
    surface.blit(font_hint.render("TAB 切页 · ESC 返回", True, (120, 128, 140)), (ox + 340, oy + 340))


# 波R2 页面说明（诚实留痕：MVP 未开放的功能面不做假开关）。
# W11：画质页/热键页有专属绘制分支（全屏开关 + 键位重绑）——不经说明面。
_TAB_INFO: tuple[tuple[str, ...], ...] = (
    (),  # 画质页（W11 真控件：全屏开关）
    (),  # 音频页（真控件，不经说明面）
    (
        "玩法（原版 gameplay 面板）",
        "难度/教学等开关未开放（留痕）",
    ),
    (),  # 热键页（W11 真控件：六动作重绑 + 官方键位表）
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
