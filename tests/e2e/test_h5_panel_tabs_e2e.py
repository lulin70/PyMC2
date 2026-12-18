"""H5 底栏三页签 e2e 用户旅程（docs/H_UI_INTERACTION_PLAN_20261218.md §2 H5）。

真实旅程复演（dummy 驱动 + handle_event/run_frame 全链）：TAB 循环 TACMAP/INFO/
VEHICLE 页签 + TabRect 金色高亮 + 悬停说明（helpText 槽位）。截图留痕
（docs/assets/uat_h5/）。"""

from __future__ import annotations

import pathlib

import pygame
import pytest

import pymc2.main as main_module
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SHOT_DIR = "docs/assets/uat_h5"


@pytest.fixture()
def game() -> main_module.Game:
    pygame.init()
    built = main_module.create_game(pygame.display.set_mode(SCREEN_SIZE), projection="top")
    pathlib.Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)
    return built


def _keydown(key: int, mod: int = 0) -> pygame.event.Event:
    return pygame.event.Event(pygame.KEYDOWN, key=key, mod=mod)


def _shot(game: main_module.Game, name: str) -> None:
    pygame.image.save(game.screen, f"{SHOT_DIR}/{name}.png")


def test_tab_cycle_journey(game: main_module.Game) -> None:
    """页签循环旅程：TAB ×3 → 0=TACMAP（存量地图+信息窗）→ 1=INFO（信息窗常显）
    → 2=VEHICLE（编队清单）→ 回 0；Game.panel_tab 状态机三态齐验证。"""
    uid = next(iter(game.service.mechs))
    game.service.selected_ids = [uid]
    assert game.panel_tab == 0
    main_module.run_frame(game, 1 / 60)
    _shot(game, "h5_tab0_tacmap")
    main_module.handle_event(game, _keydown(pygame.K_TAB))
    assert game.panel_tab == 1
    main_module.run_frame(game, 1 / 60)
    _shot(game, "h5_tab1_info")
    main_module.handle_event(game, _keydown(pygame.K_TAB))
    assert game.panel_tab == 2
    main_module.run_frame(game, 1 / 60)
    _shot(game, "h5_tab2_vehicle")
    main_module.handle_event(game, _keydown(pygame.K_TAB))
    assert game.panel_tab == 0  # 循环回 TACMAP
    main_module.run_frame(game, 1 / 60)


def test_tab_highlight_with_assets(game: main_module.Game) -> None:
    """官方面板页签高亮（资产 skipif——CI 跳过；本地取证）：注入资产包 → TAB 切
    INFO 页签 → TabRect0 金色描边高亮（官方 blink 语义 MVP 静态化）。"""
    from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root

    root = default_pack_root()
    if root is None:
        pytest.skip("无真实 MC2 资产环境（CI 跳过；本地全量取证）")
    game.renderer = main_module.Renderer(
        game.screen,
        asset_pack=MC2AssetPack.load(root),
        elevation=game.service.elevation,
        projection="top",
    )
    main_module.handle_event(game, _keydown(pygame.K_TAB))
    assert game.panel_tab == 1
    main_module.run_frame(game, 1 / 60)
    _shot(game, "h5_tab_highlight")


def test_uat_screenshot_sizes(game: main_module.Game) -> None:
    """截图子门禁尺寸校验（三张全量目检人工复核）。"""
    for name in ("h5_tab0_tacmap", "h5_tab1_info", "h5_tab2_vehicle", "h5_tab_highlight"):
        path = pathlib.Path(f"{SHOT_DIR}/{name}.png")
        if not path.is_file() and name == "h5_tab_highlight":
            continue  # 无资产环境（CI）跳过高亮截图
        assert pygame.image.load(f"{SHOT_DIR}/{name}.png").get_size() == SCREEN_SIZE
