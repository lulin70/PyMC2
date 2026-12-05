"""任务简报屏（2.33，M2 命令缓冲状态组）：screen_state 全屏分派（mech_lab/roster 先例）。

三区块（数据源零新增，W9_DESIGN §1 M2）：
- 地图缩略：复用 tactical_hud.bake_minimap（renderer.minimap_base 底图降采样）；
- 敌军情报：敌方单位表（id + hull 余量百分比）；
- 目标说明：ObjectiveSet 目标行（缺省回退敌全灭口径——胜利谓词同源）。

键位仲裁（评审条件项）：RETURN/空格确认进 battle。briefing 态事件路由先于暂停
路由（handle_event 分派顺序），确认路径与 2.16 暂停互斥零串扰——与批 A 结算
overlay 先例同款。战役经济展示走 C_BILLS 单点映射（2.32 三处一致）。
"""

from __future__ import annotations

from dataclasses import dataclass

import pygame

from pymc2.presentation.fonts import ascii_fallback_text, load_ui_font
from pymc2.services.campaign_state import C_BILLS

# 确认键位（RETURN 主键 / 小键盘回车 / 空格——结算 overlay 同款三键惯例）。
BRIEFING_CONFIRM_KEYS = frozenset({pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE})

# 区块布局（1280×720 参照系，居中深底面板三列）。
_BRIEFING_BG = (16, 20, 26)
_BRIEFING_BORDER = (110, 118, 128)
_BRIEFING_TITLE = (255, 210, 90)
_BRIEFING_TEXT = (225, 228, 232)
_BRIEFING_ENEMY = (235, 120, 100)
_PANEL_RECT = pygame.Rect(240, 80, 800, 480)
_MINIMAP_RECT = pygame.Rect(268, 140, 220, 220)
_INTEL_RECT = pygame.Rect(520, 140, 230, 380)
_OBJECTIVE_RECT = pygame.Rect(780, 140, 230, 380)
_LINE_STEP = 18

_FALLBACK_OBJECTIVE_TEXT = "ELIMINATE ALL ENEMY FORCES"  # 无 ObjectiveSet 回退（胜利谓词口径）


@dataclass
class BriefingData:
    """简报呈现模型（纯数据，构建/绘制/测试同源）。"""

    mission_id: str
    title: str
    minimap: pygame.Surface | None  # bake_minimap 缩略（None = 区块留空框）
    enemy_lines: tuple[str, ...]  # 敌军情报行（id + hull%）
    objective_lines: tuple[str, ...]  # 目标行（ObjectiveSet 派生或回退口径）
    c_bills: int  # 2.32：战役账本展示值（C-Bills 单点映射）


def is_confirm_key(key: int) -> bool:
    """RETURN/小键盘回车/空格 → 确认（handle_event briefing 路由消费）。"""
    return key in BRIEFING_CONFIRM_KEYS


def build_briefing_data(
    mission_id: str,
    title: str,
    minimap: pygame.Surface | None,
    enemies: tuple[tuple[str, float], ...],
    objectives: object | None,
    c_bills: int,
) -> BriefingData:
    """组装简报数据（main 组合根调用；objectives 为 ObjectiveSet 或 None）。

    敌军情报 = 敌方单位表（id + hull 余量百分比）；目标 = ObjectiveSet 目标行
    （按 PRIMARY/SECONDARY/BONUS 顺序），None/空集回退敌全灭口径。
    """
    objective_lines: list[str] = []
    for obj in getattr(objectives, "objectives", ()) or ():
        objective_lines.append(f"[{str(obj.type).upper()[:3]}] {obj.description}")
    if not objective_lines:
        objective_lines = [_FALLBACK_OBJECTIVE_TEXT]
    return BriefingData(
        mission_id=mission_id,
        title=title,
        minimap=minimap,
        enemy_lines=tuple(f"{unit_id}  HULL {ratio * 100:.0f}%" for unit_id, ratio in enemies),
        objective_lines=tuple(objective_lines),
        c_bills=c_bills,
    )


def _ensure_font() -> tuple[pygame.font.Font | None, bool]:
    """字体解析单点（W9 D2 走 presentation.fonts）：返回 (字体, 是否 CJK 字形)。

    系统 CJK 字体命中 → 中文任务名渲染为真实字形（原豆腐块缺陷修复）；打包/CI
    无 CJK 环境 → 回退 pygame 默认字体，中文文案由调用方 ASCII 化。字体构造轻量
    且模块级缓存一次；无字体/模块重启环境降级为无文字区块（结算遮罩同口径）。"""
    font, has_cjk = load_ui_font(18)
    return font, has_cjk


def _title_line(data: BriefingData, has_cjk: bool) -> str:
    """简报标题行（W9 D2）：有 CJK 字形 → 原样含任务名；无 → 任务名 ASCII 化
    （中文段剔除；纯中文标题折叠为空 → 只留 mission_id，不出现豆腐块残段）。"""
    if has_cjk:
        suffix = f" - {data.title}"
    else:
        folded = ascii_fallback_text(data.title).strip()
        suffix = f" - {folded}" if folded else ""
    return f"MISSION BRIEFING: {data.mission_id}{suffix}"


def draw_briefing(screen: pygame.Surface, data: BriefingData) -> None:
    """简报屏三区块绘制（契约表 draw_briefing(screen, data) -> None）：深底面板 +
    地图缩略/敌军情报/目标说明三列 + 账本行 + 确认提示。确认回调在 handle_event
    （briefing 态事件路由），本函数纯呈现。"""
    pygame.draw.rect(screen, _BRIEFING_BG, _PANEL_RECT)
    pygame.draw.rect(screen, _BRIEFING_BORDER, _PANEL_RECT, 2)
    font, has_cjk = _ensure_font()
    if font is None:
        return
    title = font.render(_title_line(data, has_cjk), True, _BRIEFING_TITLE)
    screen.blit(title, title.get_rect(midtop=(_PANEL_RECT.centerx, _PANEL_RECT.y + 14)))
    ledger = font.render(f"{C_BILLS}: {data.c_bills}", True, _BRIEFING_TEXT)
    screen.blit(ledger, ledger.get_rect(midtop=(_PANEL_RECT.centerx, _PANEL_RECT.y + 40)))
    hint = font.render("PRESS ENTER / SPACE TO DEPLOY", True, _BRIEFING_TEXT)
    screen.blit(hint, hint.get_rect(midbottom=(_PANEL_RECT.centerx, _PANEL_RECT.bottom - 14)))
    for rect, heading, lines, color in (
        (_MINIMAP_RECT, "TACTICAL MAP", (), _BRIEFING_TEXT),
        (_INTEL_RECT, "ENEMY INTEL", data.enemy_lines, _BRIEFING_ENEMY),
        (_OBJECTIVE_RECT, "OBJECTIVES", data.objective_lines, _BRIEFING_TEXT),
    ):
        pygame.draw.rect(screen, _BRIEFING_BG, rect)
        pygame.draw.rect(screen, _BRIEFING_BORDER, rect, 1)
        screen.blit(font.render(heading, True, _BRIEFING_TITLE), (rect.x + 8, rect.y + 6))
        if rect is _MINIMAP_RECT:
            if data.minimap is not None:
                thumb = (
                    pygame.transform.smoothscale(data.minimap, (rect.w - 8, rect.h - 8))
                    if data.minimap.get_size() != (rect.w - 8, rect.h - 8)
                    else data.minimap
                )
                screen.blit(thumb, thumb.get_rect(center=rect.center))
            continue
        y = rect.y + 30
        for line in lines:
            screen.blit(font.render(line, True, color), (rect.x + 8, y))
            y += _LINE_STEP
            if y > rect.bottom - 24:
                break
