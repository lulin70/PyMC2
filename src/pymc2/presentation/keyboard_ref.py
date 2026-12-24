"""G3 键位帮助浮层（docs/G123_MISSION_SYSTEMS_PLAN_20261217.md §2 G3）。

H 键翻转（battle 路由）→ run_frame 渲染尾叠加；任意键关闭（handle_event
首分支消费）。纯展示（无状态机——Game.show_keyboard_ref 布尔直控）。"""

from __future__ import annotations

import pygame

from pymc2.presentation.main_menu import _menu_font

_PANEL_BG = (12, 16, 22)
_PANEL_BORDER = (110, 140, 180)
_TITLE_COLOR = (230, 220, 180)
_KEY_COLOR = (150, 200, 240)
_TEXT_COLOR = (210, 214, 222)

# 键位表（与 main.py 常量同步——KEYBOARD_REF_LINES 单一来源留痕；ALT 组 = 原版
# commands 表 missiongui.cpp:197-290 语义 + Mac 键盘 Option 前缀重排，裁决 2026-12-18）。
KEYBOARD_REF_LINES: tuple[tuple[str, str], ...] = (
    ("左键拖拽 / 右键", "框选 / 上下文指令（touchpad 双指点按=右键）"),
    ("左键点地面", "移动指令（选中时——Mac 单指全流程）"),
    ("OPTION+拖拽 / 右键拖拽", "相机旋转俯仰（true3d——Mac 触控板友好）"),
    ("双指滚动 / +/-", "相机缩放（true3d；top·iso 三档）"),
    ("方向键 / WASD", "编队移动（长按连续）"),
    ("F / Q", "火力姿态 / 托管开关"),
    ("J / SPACE", "跳跃 / 暂停"),
    ("[ / ]", "变速 0.25-4x"),
    ("O / I", "快存 / 快读"),
    ("R / P / M / V", "驾驶员面板 / 机体百科 / 静音 / 战报开关"),
    ("CTRL+1-9 / 1-9", "创建编队 / 召回编队"),
    ("ALT+S/M/L/A/D", "攻击模式：短/中/远程/能量/默认（原版 S/M/L/A/D）"),
    ("ALT+2 / 5 / 8", "部位瞄准：腿 / 臂 / 头（原版小键盘 2/5/8）"),
    ("ALT+U", "空袭：左/右键选弹着区（原版小键盘 *）"),
    ("左键点残骸 / 维修站", "打捞入账 / 驻留维修（Mac 单指同右键语义）"),
    ("ALT+K", "传感器打击：左/右键选脉冲区（原版小键盘 ÷）"),
    ("SHIFT+SPACE", "跑 / 走切换（原版 SPACE 跑走）"),
    ("PageUp / PageDown", "启机 / 停机（tacordr POWERUP/DOWN）"),
    ("End", "弹射（tacordr EJECT）"),
    ("CTRL+SHIFT+W", "撤离战场（原版走 GUI，Mac 重排留痕）"),
    ("F2-F5 / CTRL+F2-F5", "相机视图召回 / 赋槽（true3d）"),
    ("H", "本帮助（任意键关闭）"),
)


def draw_keyboard_ref(surface: pygame.Surface) -> None:
    """键位帮助浮层：居中半透明面板 + 双列键位（标题 + 底部提示）。"""
    overlay = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
    overlay.fill((0, 0, 0, 150))
    surface.blit(overlay, (0, 0))
    w, h = surface.get_size()
    panel_w, panel_h = 560, 44 + len(KEYBOARD_REF_LINES) * 30 + 40
    panel = pygame.Rect((w - panel_w) // 2, (h - panel_h) // 2, panel_w, panel_h)
    pygame.draw.rect(surface, _PANEL_BG, panel, border_radius=8)
    pygame.draw.rect(surface, _PANEL_BORDER, panel, 2, border_radius=8)
    title = _menu_font(22, bold=True).render("键位帮助", True, _TITLE_COLOR)
    surface.blit(title, title.get_rect(center=(panel.centerx, panel.y + 26)))
    line_font = _menu_font(15)
    for i, (key, action) in enumerate(KEYBOARD_REF_LINES):
        y = panel.y + 52 + i * 30
        key_surf = line_font.render(key, True, _KEY_COLOR)
        action_surf = line_font.render(action, True, _TEXT_COLOR)
        surface.blit(key_surf, (panel.x + 28, y))
        surface.blit(action_surf, (panel.x + 250, y))
    hint = _menu_font(13).render("任意键关闭", True, (120, 128, 140))
    surface.blit(hint, hint.get_rect(center=(panel.centerx, panel.bottom - 20)))
