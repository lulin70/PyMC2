"""V5b 官方主菜单/任务简报 e2e（docs/VISUAL_INTERACTION_GAP V5 收口余项波）。

真实资产环境（skipif 门控——CI 无资产跳过；本地全量取证）：mcl_mm.fit 官方主
菜单底图 + 官方按钮几何接管（新战役/读档/选项/退出）；mcl_mn.fit 官方简报底图
+ 官方 Rect 区块映射 + PLAY 按钮接管 deploy。用户旅程：官方主菜单点击新战役
→ 简报官方底图 → PLAY 点击进战斗。截图留痕（docs/assets/uat_v5b/）。"""

from __future__ import annotations

import pathlib

import pygame
import pytest

import pymc2.main as main_module
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.presentation.main_menu import MainMenuState, draw_main_menu, official_menu_rects
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SHOT_DIR = "docs/assets/uat_v5b"
_REAL_ROOT = default_pack_root()

pytestmark = pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")


def test_official_main_menu_journey() -> None:
    """官方主菜单旅程：官方底图铺底 → 官方按钮矩形（campaign/load/options/quit）
    → 官方 campaign 板点击 → "campaign" 动作 → 截图留痕。"""
    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)
    pack = MC2AssetPack.load(_REAL_ROOT)
    layout = pack.main_menu_layout
    assert layout is not None and layout.canvas_size == (800, 549)
    offset = (
        max(0, (WINDOW_WIDTH_PX - layout.canvas_size[0]) // 2),
        max(0, (WINDOW_HEIGHT_PX - layout.canvas_size[1]) // 2),
    )
    rects = official_menu_rects(layout, offset)
    assert set(rects) == {"campaign", "load", "options", "quit"}
    menu = MainMenuState(official_rects=rects)
    draw_main_menu(screen, menu, layout, offset)
    pathlib.Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)
    pygame.image.save(screen, f"{SHOT_DIR}/v5b_main_menu_official.png")
    assert pygame.image.load(f"{SHOT_DIR}/v5b_main_menu_official.png").get_size() == SCREEN_SIZE
    # 官方 campaign 板点击 → 新战役（官方几何接管；程序化 origin 路径不消费）
    click = pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=rects["campaign"].center, button=1)
    assert menu.handle(click, (0, 0), 40) == "campaign"
    # 退出板点击 → quit
    click_quit = pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=rects["quit"].center, button=1)
    assert menu.handle(click_quit, (0, 0), 40) == "quit"


def test_official_briefing_journey() -> None:
    """官方简报旅程：create_game 注入 briefing_layout → _open_briefing_state 官方
    PLAY 几何 → run_frame 官方底图渲染 + 截图 → 官方 PLAY 点击进战斗。"""
    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)
    pack = MC2AssetPack.load(_REAL_ROOT)
    game = main_module.create_game(screen, projection="top", asset_pack=pack)
    assert game.briefing_layout is not None
    main_module._open_briefing_state(game, "m1", "测试任务", None, 1000)
    # A4 过渡时序：切屏延迟到 out-anim 收口（mainmenu.cpp:479 直源）——泵帧穿越。
    for _ in range(120):
        main_module.run_frame(game, 1 / 60)
        if game.screen_state == "briefing" and not (
            game.screen_transition is not None and game.screen_transition.active
        ):
            break
    assert game.screen_state == "briefing"
    assert game.briefing_deploy_rect is not None
    assert game.briefing_deploy_rect.topleft == (666 + 240, 536 + 60)  # 官方 PLAY dest 居中偏移
    main_module.run_frame(game, 0.0)  # 官方底图渲染帧（briefing 分支挂起战斗推进）
    pygame.image.save(screen, f"{SHOT_DIR}/v5b_briefing_official.png")
    assert pygame.image.load(f"{SHOT_DIR}/v5b_briefing_official.png").get_size() == SCREEN_SIZE
    # 官方 PLAY 点击 → 进战斗（键盘路径单测已覆盖；mcl_mn.fit Button5 直源）。
    # A4 过渡时序：out-anim 收口才切 battle——泵帧穿越。
    event = pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=game.briefing_deploy_rect.center, button=1)
    main_module.handle_event(game, event)
    for _ in range(120):
        main_module.run_frame(game, 1 / 60)
        if game.screen_state == "battle":
            break
    assert game.screen_state == "battle"
