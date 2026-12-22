"""C2 选项屏位图化单测：官方 fit 解析（Static/Button 默认前缀）+ draw_options_menu
双路径（官方铺底控件叠加 / 程序化回退逐字节不变）。

官方直源（OptionsScreenWrapper.cpp:36 mcl_options.fit 入口 + OptionsArea.cpp:115
LogisticsScreen::init Static/Text/Rect/Button 前缀族）。合成 fit fixture
（官方块结构简化版）零官方资产入库。"""

from __future__ import annotations

import pygame

from pymc2.infrastructure.mc2_assets import MC2AssetPack
from pymc2.presentation.options_menu import OptionsMenuState, draw_options_menu

_FIXTURE_FIT = """FITini

[Static0]
l XLocation = 0
l YLocation = 0
l Width = 256
l Height = 128
l UNormal = 0
l VNormal = 0
l UWidth = 256
l VHeight = 128
st FileName = "mcl_options_1"

[Button0]
l XLocation = 100
l YLocation = 100
l Width = 64
l Height = 24
st FileName = "mcl_options_2"
"""


def _pack_with_options(tmp_path: object) -> MC2AssetPack:
    """合成 mini 资产根（fit fixture + 自造 TGA 面）：官方解析链可复现。

    调用方须已 pygame.init()（Surface 生命周期随 display 会话——quit 后失效）。"""
    art = tmp_path / "Data" / "Art"  # type: ignore[union-attr]
    art.mkdir(parents=True)
    (art / "mcl_options.fit").write_text(_FIXTURE_FIT, encoding="utf-8")
    sprites = {
        "mcl_options_1": pygame.Surface((256, 256), pygame.SRCALPHA),
        "mcl_options_2": pygame.Surface((64, 24), pygame.SRCALPHA),
    }
    return MC2AssetPack(tmp_path, sprites=sprites)  # type: ignore[arg-type]


class TestOptionsMenuBitmap:
    """options_layout 解析 + 双路径绘制。"""

    def test_layout_pieces(self, tmp_path: object) -> None:
        """Static/Button 默认前缀：两件 pieces + 画布 bbox。"""
        pygame.init()
        try:
            pack = _pack_with_options(tmp_path)
            layout = pack.options_layout
            assert layout is not None and len(layout.pieces) == 2
            assert layout.pieces[0].dest == (0, 0)
            assert layout.canvas_size == (256, 128)  # bbox：max(128, 100+24) - min(0)
        finally:
            pygame.quit()

    def test_bitmap_path_draws(self, tmp_path: object) -> None:
        """layout 非 None → 黑底铺底路径（非程序化深蓝底）。"""
        pygame.init()
        try:
            surface = pygame.display.set_mode((800, 600))
            pack = _pack_with_options(tmp_path)
            draw_options_menu(surface, OptionsMenuState(0.4, 0.6), pack.options_layout, (0, 0))
            assert surface.get_at((2, 2))[:3] == (0, 0, 0)  # 位图路径清屏黑
        finally:
            pygame.quit()

    def test_none_fallback_procedural(self) -> None:
        """layout 缺失 → 程序化回退：深蓝底 (8,12,18)（现状逐字节不变）。"""
        pygame.init()
        try:
            surface = pygame.display.set_mode((800, 600))
            draw_options_menu(surface, OptionsMenuState(0.4, 0.6))
            assert surface.get_at((2, 2))[:3] == (8, 12, 18)
        finally:
            pygame.quit()
