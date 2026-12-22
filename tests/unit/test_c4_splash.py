"""C4 开场 splash 单测：SplashIntro logo 件解析（AnimObject1 直源）+
draw_intro_screen 双路径（官方 logo 铺底文案叠加 / 程序化回退逐字节不变）。

官方直源（MainMenu.cpp:56 SplashIntro::init——mcl_splashscreenintro.fit；
fit 注释「// logo」AnimObject1 = mcl_splashscreenintro_1.tga @0,0 256×256）。
合成 fit fixture 零官方资产入库。"""

from __future__ import annotations

import pygame

from pymc2.infrastructure.mc2_assets import MC2AssetPack
from pymc2.presentation.load_screen import IntroScreenState, draw_intro_screen

_FIXTURE_FIT = """FITini

[AnimObject1] //  logo
l XLocation = 0
l YLocation = 0
l Width = 256
l Height = 256
l UNormal = 0
l VNormal = 0
l UWidth = 256
l VHeight = 256
st FileName = "mcl_splashscreenintro_1"
"""


def _pack_with_splash(tmp_path: object) -> MC2AssetPack:
    """合成 mini 资产根（fit fixture + 自造 TGA 面）：官方解析链可复现。

    调用方须已 pygame.init()（Surface 生命周期随 display 会话——quit 后失效）。"""
    art = tmp_path / "Data" / "Art"  # type: ignore[union-attr]
    art.mkdir(parents=True)
    (art / "mcl_splashscreenintro.fit").write_text(_FIXTURE_FIT, encoding="utf-8")
    sprites = {"mcl_splashscreenintro_1": pygame.Surface((256, 256), pygame.SRCALPHA)}
    return MC2AssetPack(tmp_path, sprites=sprites)  # type: ignore[arg-type]


class TestSplashLogo:
    """splash_logo 解析 + 双路径绘制。"""

    def test_logo_parts(self, tmp_path: object) -> None:
        """AnimObject1 直源：dest (0,0)、尺寸 (256,256)、logo 面 identity。"""
        pygame.init()
        try:
            pack = _pack_with_splash(tmp_path)
            logo = pack.splash_logo
            assert logo is not None
            assert logo.dest == (0, 0) and logo.size == (256, 256)
            assert logo.logo is pack._sprites["mcl_splashscreenintro_1"]
        finally:
            pygame.quit()

    def test_bitmap_path_draws(self, tmp_path: object) -> None:
        """logo 非 None → 黑底铺底路径（非程序化深底 (8,10,14)）。"""
        pygame.init()
        try:
            surface = pygame.display.set_mode((800, 600))
            pack = _pack_with_splash(tmp_path)
            draw_intro_screen(surface, IntroScreenState(), pack.splash_logo, (0, 0))
            assert surface.get_at((700, 500))[:3] == (0, 0, 0)
        finally:
            pygame.quit()

    def test_none_fallback_procedural(self) -> None:
        """logo 缺失 → 程序化标题卡回退：深底 (8,10,14)（现状逐字节不变）。"""
        pygame.init()
        try:
            surface = pygame.display.set_mode((800, 600))
            draw_intro_screen(surface, IntroScreenState())
            assert surface.get_at((2, 2))[:3] == (8, 10, 14)
        finally:
            pygame.quit()
