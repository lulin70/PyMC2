"""G2 过场与载入（docs/G123_MISSION_SYSTEMS_PLAN_20261217.md §2 G2）——官方语义复刻。

源码对照（2026-12-17 实证）：

- LoadScreen（MissionSelection 确认 → 战场载入）：进度步进 + 任务名 ≥1.2s，
  按键/点击可跳过（官方载入屏为资源加载等待——本复刻为确定性时长语义屏）；
- 开场叙事屏（新战役首关前）：Cinema1.wav 音轨（Data/Sound 官方直源）+ 程序化
  标题卡——Data/Movies 实测全为 tga 图标（无 bik 视频），过场动画挂起留痕。

纯展示状态机（无战斗依赖）：main() 战役循环 create_game 前 / _run_main_menu
新战役路径消费（非孤儿契约：菜单选关即调用）。"""

from __future__ import annotations

import pygame

from pymc2.infrastructure.d3f_font import render_text
from pymc2.presentation.main_menu import _menu_font

LOAD_SCREEN_MIN_S = 1.2  # 载入屏最短停留（官方资源加载等待语义的确定性近似）
INTRO_LINE_S = 1.6  # 叙事行步进间隔
INTRO_TITLE = "MECHCOMMANDER"
INTRO_SUBTITLE = "PyMC2 复刻 · 战役开场"
INTRO_LINES: tuple[str, ...] = (
    "3067 年，内天体战火再燃。",
    "一支佣兵连队在荒漠行星坠落。",
    "收拢残部，重建机甲连——",
    "合同的代价，由钢铁清偿。",
)


class LoadScreenState:
    """载入屏状态机：elapsed 步进 → progress 0-1；skip() 即达终态。"""

    def __init__(self, title: str, duration_s: float = LOAD_SCREEN_MIN_S) -> None:
        self.title = title
        self.duration_s = max(0.0, duration_s)
        self.elapsed_s = 0.0

    def update(self, dt: float) -> None:
        self.elapsed_s = min(self.duration_s, self.elapsed_s + max(0.0, dt))

    @property
    def progress(self) -> float:
        if self.duration_s <= 0.0:
            return 1.0
        return self.elapsed_s / self.duration_s

    @property
    def done(self) -> bool:
        return self.elapsed_s >= self.duration_s

    def skip(self) -> None:
        self.elapsed_s = self.duration_s


class IntroScreenState:
    """开场叙事屏状态机：标题卡 + 叙事行步进（INTRO_LINE_S 间隔）；skip 全显。"""

    def __init__(self, lines: tuple[str, ...] = INTRO_LINES, line_s: float = INTRO_LINE_S) -> None:
        self.lines = lines
        self.line_s = max(0.0, line_s)
        self.elapsed_s = 0.0

    def update(self, dt: float) -> None:
        self.elapsed_s += max(0.0, dt)

    @property
    def revealed(self) -> int:
        """已揭示叙事行数（标题卡首帧即现，叙事行逐行步进）。"""
        if self.line_s <= 0.0:
            return len(self.lines)
        return min(len(self.lines), int(self.elapsed_s / self.line_s) + 1)

    @property
    def done(self) -> bool:
        return self.revealed >= len(self.lines) and self.elapsed_s >= self.line_s * len(self.lines) + INTRO_LINE_S

    def skip(self) -> None:
        self.elapsed_s = self.line_s * len(self.lines) + INTRO_LINE_S


def draw_load_screen(
    surface: pygame.Surface,
    state: LoadScreenState,
    layout: object | None = None,
    bar: object | None = None,
    offset: tuple[int, int] = (0, 0),
    official_font: object | None = None,
) -> None:
    """载入屏绘制（C1 位图化双路径）：官方 mcl_loadingscreen.fit 铺底 +
    [LoadingBar] 双 TGA 按 progress% 横向裁切（LoadScreen.cpp:486-566 ProgressTimer
    直源）+ 官方文本槽位（AnimObject18 @249,171）任务名/LOADING% 叠加；
    C5：LOADING 文案走官方 .d3f 字形（fit Font=27781「agency fb 17」直源
    语义——ASCII 段官方字形，任务名 CJK 仍系统字体）；layout 或 bar 缺失
    → 现状程序化绘制逐字节不变（回退红线）。

    画布 800×600 → offset 居中（官方 800 口径窗口映射）；
    anim 滑入门动画挂起留痕（静态初帧 = 合拢态）。"""
    if layout is None or bar is None:
        _draw_load_screen_procedural(surface, state)
        return
    ox, oy = offset
    surface.fill((0, 0, 0))  # 官方拼贴不满窗——清屏防跨屏文字残留
    for piece in layout.pieces:  # type: ignore[attr-defined]
        surface.blit(piece.surface, (piece.dest[0] + ox, piece.dest[1] + oy))
    # 官方文本槽位（AnimObject18 直源）：LOADING... NN%（任务名随后一行）
    pct = int(state.progress * 100)
    text_font = _menu_font(17)
    loading_text = f"LOADING... {pct}%"
    official_surface = (
        render_text(official_font, loading_text)  # type: ignore[arg-type]
        if official_font is not None
        else None
    )
    if official_surface is not None:  # C5 官方字形直源（官方白字语义）
        surface.blit(official_surface, (249 + ox, 171 + oy + 4))
    elif text_font is not None:
        surface.blit(text_font.render(loading_text, True, (146, 83, 0)), (249 + ox, 171 + oy))
    if text_font is not None:
        title = text_font.render(state.title, True, (220, 224, 232))
        surface.blit(title, title.get_rect(center=(251 + ox + 297 // 2, 203 + oy + 32 + 24)))
    # 官方进度条：底图全幅 + 前景左起 progress% 裁切（ProgressTimer 合成语义）
    bx, by = bar.dest[0] + ox, bar.dest[1] + oy  # type: ignore[attr-defined]
    bw, bh = bar.size  # type: ignore[attr-defined]
    surface.blit(bar.back, (bx, by))  # type: ignore[attr-defined]
    fill_w = int(bw * state.progress)
    if fill_w > 0:
        surface.blit(bar.fill.subsurface(pygame.Rect(0, 0, fill_w, bh)), (bx, by))  # type: ignore[attr-defined]
    hint = _menu_font(14).render("任意键 / 点击跳过", True, (110, 118, 132))
    surface.blit(hint, hint.get_rect(center=(bx + bw // 2, by + bh + 48)))


def _draw_load_screen_procedural(surface: pygame.Surface, state: LoadScreenState) -> None:
    """程序化载入屏（现状口径——官方件缺失回退，逐字节不变）。"""
    surface.fill((16, 18, 24))
    title = _menu_font(28, bold=True).render(state.title, True, (220, 224, 232))
    surface.blit(title, title.get_rect(center=(surface.get_width() // 2, surface.get_height() // 2 - 60)))
    loading = _menu_font(16).render("LOADING", True, (140, 148, 160))
    surface.blit(loading, loading.get_rect(center=(surface.get_width() // 2, surface.get_height() // 2 - 16)))
    bar_w, bar_h = 420, 14
    bar_x = (surface.get_width() - bar_w) // 2
    bar_y = surface.get_height() // 2 + 20
    pygame.draw.rect(surface, (60, 66, 78), (bar_x, bar_y, bar_w, bar_h), border_radius=3)
    fill_w = int(bar_w * state.progress)
    if fill_w > 0:
        pygame.draw.rect(surface, (92, 148, 226), (bar_x, bar_y, fill_w, bar_h), border_radius=3)
    pygame.draw.rect(surface, (110, 118, 132), (bar_x, bar_y, bar_w, bar_h), 1, border_radius=3)
    hint = _menu_font(14).render("任意键 / 点击跳过", True, (110, 118, 132))
    surface.blit(hint, hint.get_rect(center=(surface.get_width() // 2, bar_y + 48)))


def draw_intro_screen(
    surface: pygame.Surface,
    state: IntroScreenState,
    logo: object | None = None,
    offset: tuple[int, int] = (0, 0),
) -> None:
    """开场叙事屏绘制（C4 位图化双路径）：官方 SplashIntro logo 件（黑幕 +
    logo tga 静态初帧——rectfade/logofade0/rect2fade 淡入淡出动画挂起留痕）
    + 程序化标题卡/叙事行叠加（官方 splash 无文字件语义）；logo 缺失 →
    现状程序化标题卡逐字节不变（回退红线）。画布 800×600 → offset 居中。"""
    if logo is None:
        _draw_intro_procedural(surface, state)
        return
    ox, oy = offset
    surface.fill((0, 0, 0))  # 官方 AnimObject0 黑幕初帧语义
    surface.blit(logo.logo, (logo.dest[0] + ox, logo.dest[1] + oy))  # type: ignore[attr-defined]
    cx, cy = 400 + ox, 200 + oy  # logo 右侧区（官方 800×600 画布中上）
    title = _menu_font(56, bold=True).render(INTRO_TITLE, True, (226, 188, 96))
    surface.blit(title, title.get_rect(center=(cx, cy - 20)))
    subtitle = _menu_font(18).render(INTRO_SUBTITLE, True, (150, 156, 168))
    surface.blit(subtitle, subtitle.get_rect(center=(cx, cy + 28)))
    line_font = _menu_font(20)
    start_y = cy + 140
    for i in range(state.revealed):
        line = line_font.render(state.lines[i], True, (210, 214, 222))
        surface.blit(line, line.get_rect(center=(cx, start_y + i * 34)))
    hint = _menu_font(14).render("任意键 / 点击跳过", True, (100, 106, 118))
    surface.blit(hint, hint.get_rect(center=(cx, surface.get_height() - 40)))


def _draw_intro_procedural(surface: pygame.Surface, state: IntroScreenState) -> None:
    """程序化开场叙事屏（现状口径——官方件缺失回退，逐字节不变）。"""
    surface.fill((8, 10, 14))
    cx, cy = surface.get_width() // 2, surface.get_height() // 3
    title = _menu_font(56, bold=True).render(INTRO_TITLE, True, (226, 188, 96))
    surface.blit(title, title.get_rect(center=(cx, cy - 36)))
    subtitle = _menu_font(18).render(INTRO_SUBTITLE, True, (150, 156, 168))
    surface.blit(subtitle, subtitle.get_rect(center=(cx, cy + 16)))
    line_font = _menu_font(20)
    start_y = cy + 88
    for i in range(state.revealed):
        line = line_font.render(state.lines[i], True, (210, 214, 222))
        surface.blit(line, line.get_rect(center=(cx, start_y + i * 34)))
    hint = _menu_font(14).render("任意键 / 点击跳过", True, (100, 106, 118))
    surface.blit(hint, hint.get_rect(center=(cx, surface.get_height() - 40)))
