"""B3 打捞屏 e2e（真资产 skipif——CI 无资产跳过；本地全量取证）。

官方打捞旅程（SalvageMechScreen 官方语义）：MCUI_MR_Layout 位图铺底 →
SalvageAreaRect3 列表勾选（两残骸）→ CBills 读数差额 → DONE 收口。程序化
回退面板截图对照（无资产逐字节回退红线）。截图留痕（docs/assets/uat_b3/）。
"""

from __future__ import annotations

import pathlib

import pygame
import pytest

from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.presentation.salvage_screen import SALVAGE_CONFIRM, SalvageItem, SalvageMechState, draw_salvage_screen

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SHOT_DIR = "docs/assets/uat_b3"
OFFSET = (0, 0)
_REAL_ROOT = default_pack_root()

pytestmark = pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")


def _state() -> SalvageMechState:
    return SalvageMechState(
        items=[SalvageItem("ex-01", "残骸甲", 29), SalvageItem("ex-02", "残骸乙", 29)],
        cbills=100,
    )


def test_official_salvage_journey() -> None:
    """官方打捞旅程：MR 布局铺底 → Rect3 列表勾选 → CBills 读数 → DONE 收口。"""
    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)
    pack = MC2AssetPack.load(_REAL_ROOT)
    layout = pack.salvage_layout
    assert layout is not None  # MCUI_MR_Layout.fit 直读（SalvageArea 前缀族）
    list_rect = pack.salvage_list_rect
    assert list_rect is not None and (list_rect.x, list_rect.y) == (29, 95)  # Rect3 官方数值
    salvage = _state()
    origin = draw_salvage_screen(screen, salvage, layout, list_rect, OFFSET)
    assert len(salvage._row_rects) == 2  # 两行登记（官方列表区命中）

    # 勾选第一行 → CBills 读数差额（100 → 129）
    click = pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=salvage._row_rects[0].center, button=1)
    outcome = salvage.handle(click, origin, 36, 480)
    assert outcome == ("toggle", 0)
    assert salvage.checked == {"ex-01"} and salvage.checked_value == 29

    # 重绘（勾选态）→ 截图 → DONE 收口
    draw_salvage_screen(screen, salvage, layout, list_rect, OFFSET)
    pathlib.Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)
    pygame.image.save(screen, f"{SHOT_DIR}/b3_salvage_official.png")
    assert pygame.image.load(f"{SHOT_DIR}/b3_salvage_official.png").get_size() == SCREEN_SIZE
    confirm = salvage.handle(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN), origin, 36)
    assert confirm == SALVAGE_CONFIRM


def test_programmatic_salvage_fallback() -> None:
    """无官方布局 → 程序化面板回退（勾选/收口同官方语义）。"""
    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)
    salvage = _state()
    origin = draw_salvage_screen(screen, salvage, None, None, OFFSET)
    salvage.handle(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_SPACE), origin, 36)
    assert salvage.checked == {"ex-01"}
    draw_salvage_screen(screen, salvage, None, None, OFFSET)
    pathlib.Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)
    pygame.image.save(screen, f"{SHOT_DIR}/b3_salvage_fallback.png")
    assert pygame.image.load(f"{SHOT_DIR}/b3_salvage_fallback.png").get_size() == SCREEN_SIZE
