"""V5 官方装配 Lab 屏 e2e（docs/VISUAL_INTERACTION_GAP V5 收口波）。

真实资产环境（skipif 门控——CI 无资产跳过；本地全量取证）：mcl_mc.fit 官方
800×600 机库准备屏位图铺底 + 官方确认/取消按钮几何接管交互。用户旅程：进 Lab
→ 官方底图显形 → 官方 cancel 复位 → 退出回归战局。截图留痕（docs/assets/uat_v5/）。"""

from __future__ import annotations

import pathlib

import pygame
import pytest

import pymc2.main as main_module
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.presentation.mech_lab import CONFIRM_RECT, MechLabState, draw_mech_lab
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SHOT_DIR = "docs/assets/uat_v5"
_REAL_ROOT = default_pack_root()

pytestmark = pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")


def test_official_mech_lab_journey() -> None:
    """官方装配 Lab 旅程：create_game 注入 lab_layout → 进 Lab → 官方底图 + 按钮
    显形（官方 800×600 画布居中偏移 240,60）→ 官方 cancel 点击复位 → 无资产回退
    程序化确认按钮仍画（同屏双路径隔离）。"""
    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)
    pack = MC2AssetPack.load(_REAL_ROOT)
    game = main_module.create_game(screen, projection="top", asset_pack=pack)

    # create_game 注入（官方布局 lazy 解析缓存）
    assert game.lab_layout is not None
    assert len(game.lab_layout.pieces) >= 60  # 官方 Static0..46 + Button0..4 图集铺底
    button_names = {piece.name for piece in game.lab_layout.pieces if piece.name.startswith("Button")}
    assert {"Button0", "Button1"} <= button_names  # 官方 cancel/accept 直源

    # 进 Lab（主入口同链）→ 官方几何接管
    main_module._toggle_mech_lab(game)
    state = game.mech_lab
    assert isinstance(state, MechLabState) and state.layout is not None
    assert state.confirm_rect is not None
    assert state.confirm_rect.topleft == (666 + 240, 536 + 60)  # 官方 Button1 dest 居中偏移
    assert state.cancel_rect is not None and state.cancel_rect.topleft == (5 + 240, 536 + 60)

    # 绘制一帧 → 官方底图与按钮显形（像素取证）+ 截图留痕
    draw_mech_lab(screen, state)
    assert screen.get_at(state.confirm_rect.center)[:3] != screen.get_at((5, 5))[:3]  # 按钮位图非程序化底色
    pathlib.Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)
    pygame.image.save(screen, f"{SHOT_DIR}/v5_mech_lab_official.png")
    assert pygame.image.load(f"{SHOT_DIR}/v5_mech_lab_official.png").get_size() == SCREEN_SIZE

    # 官方 cancel 点击 → 配置复位回默认装配（写盘零副作用；确认路径单测已覆盖）
    state.config.weapons.append(
        __import__("pymc2.domain.loadout", fromlist=["WeaponSlotConfig"]).WeaponSlotConfig("Laser Medium", "ct")
    )
    event = pygame.event.Event(pygame.MOUSEBUTTONUP, pos=state.cancel_rect.center, button=1)
    assert main_module.handle_mech_lab_event(state, event) is True
    default = state.service.default_config(state.config.chassis_kind)
    assert len(state.config.weapons) == len(default.weapons)
    main_module._toggle_mech_lab(game)  # L 键退出 → 战局状态不变
    assert game.screen_state == "battle"


def test_no_pack_fallback_regression() -> None:
    """无资产包回归：lab_layout None → 程序化确认按钮仍在场（逐字节不变口径）。"""
    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)
    game = main_module.create_game(screen, projection="top", asset_pack=None)
    assert game.lab_layout is None
    main_module._toggle_mech_lab(game)
    state = game.mech_lab
    assert state is not None and state.confirm_rect is None
    draw_mech_lab(screen, state)
    assert screen.get_at(CONFIRM_RECT.center)[:3] == (60, 180, 90)  # 程序化 _OK 按钮回退显形
