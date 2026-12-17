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


def draw_load_screen(surface: pygame.Surface, state: LoadScreenState) -> None:
    """载入屏绘制：深底 + 任务名 + 进度条（含百分比刻度）。"""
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


def draw_intro_screen(surface: pygame.Surface, state: IntroScreenState) -> None:
    """开场叙事屏绘制：程序化标题卡（黑底 + 大标题 + 副题）+ 叙事行渐显。"""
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
