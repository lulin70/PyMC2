"""C1 载入屏位图化单测：官方 fit 解析（AnimObject 前缀 + LoadingBar 双件）+
draw_load_screen 双路径（官方裁切合成 / 程序化回退逐字节不变）。

官方直源（LoadScreen.cpp）：:116-123 mcl_loadingscreen.fit 入口、:344-346
LogisticsScreen::init(file, ..., "AnimObject") 前缀族、:486-566 ProgressTimer
按 loadProgress% 横向裁切合成（底图全幅 + 前景左起覆盖）。合成 fit fixture
（官方块结构简化版）零官方资产入库。"""

from __future__ import annotations

import pygame

from pymc2.infrastructure.mc2_assets import MC2AssetPack
from pymc2.presentation.load_screen import LoadScreenState, draw_load_screen

_FIXTURE_FIT = """FITini

[LoadingBar]
l XLocation = 251
l YLocation = 203
l Width = 64
l Height = 16
st FileName = "bar_fill"
st backgroundFileName = "bar_back"

[AnimObject0]
l XLocation = 0
l YLocation = 0
l Width = 256
l Height = 128
l UNormal = 0
l VNormal = 0
l UWidth = 256
l VHeight = 128
st FileName = "mcl_loadingscreen_1"
"""


def _pack_with_loading(tmp_path: object) -> MC2AssetPack:
    """合成 mini 资产根（fit fixture + 自造 TGA 面）：官方解析链可复现。

    调用方须已 pygame.init()（Surface 生命周期随 display 会话——quit 后失效）。"""
    art = tmp_path / "Data" / "Art"  # type: ignore[union-attr]
    art.mkdir(parents=True)
    (art / "mcl_loadingscreen.fit").write_text(_FIXTURE_FIT, encoding="utf-8")
    sprites = {
        "mcl_loadingscreen_1": pygame.Surface((256, 256), pygame.SRCALPHA),
        "bar_fill": pygame.Surface((64, 16), pygame.SRCALPHA),
        "bar_back": pygame.Surface((64, 16), pygame.SRCALPHA),
    }
    return MC2AssetPack(tmp_path, sprites=sprites)  # type: ignore[arg-type]


class TestLoadingScreenLayout:
    """loading_screen_layout / loading_bar：官方块直源解析。"""

    def test_animobject_prefix_pieces(self, tmp_path: object) -> None:
        """AnimObject 前缀泛化：pieces 非空 + dest/尺寸直源（0,0 256×128）。"""
        pygame.init()
        try:
            pack = _pack_with_loading(tmp_path)
            layout = pack.loading_screen_layout
            assert layout is not None and len(layout.pieces) == 1
            assert layout.pieces[0].dest == (0, 0)
            assert layout.pieces[0].surface.get_size() == (256, 128)
        finally:
            pygame.quit()

    def test_loading_bar_parts(self, tmp_path: object) -> None:
        """[LoadingBar] 双件：dest (251,203)、尺寸 (64,16)、fill/back 分离。"""
        pygame.init()
        try:
            pack = _pack_with_loading(tmp_path)
            bar = pack.loading_bar
            assert bar is not None
            assert bar.dest == (251, 203) and bar.size == (64, 16)
            assert bar.fill is pack._sprites["bar_fill"] and bar.back is pack._sprites["bar_back"]
        finally:
            pygame.quit()

    def test_caching_stable(self, tmp_path: object) -> None:
        """lazy 缓存：重复取值同一对象（identity 断言）。"""
        pygame.init()
        try:
            pack = _pack_with_loading(tmp_path)
            first = pack.loading_bar
            assert first is not None and first is pack.loading_bar
        finally:
            pygame.quit()


class TestDrawLoadScreen:
    """draw_load_screen 双路径：官方裁切合成 / 程序化回退。"""

    def test_official_bar_crops_by_progress(self, tmp_path: object) -> None:
        """progress=0.5：前景左半覆盖 + 右半露底图（ProgressTimer 合成语义）。"""
        pygame.init()
        try:
            surface = pygame.display.set_mode((800, 600))
            pack = _pack_with_loading(tmp_path)
            pack._sprites["bar_back"].fill((10, 20, 30))  # 底图槽色
            pack._sprites["bar_fill"].fill((200, 30, 30))  # 满条色
            state = LoadScreenState("px-01 任务", 1.0)
            state.elapsed_s = 0.5  # 半程进度
            draw_load_screen(surface, state, pack.loading_screen_layout, pack.loading_bar, (0, 0))
            # fill 左缘（bar 内 x=2）= 满条色；右缘（x=62）= 底图色（0.5 裁切）
            assert surface.get_at((251 + 2, 203 + 8))[:3] == (200, 30, 30)
            assert surface.get_at((251 + 62, 203 + 8))[:3] == (10, 20, 30)
        finally:
            pygame.quit()

    def test_none_fallback_procedural(self) -> None:
        """layout/bar 缺失 → 程序化回退：深底 (16,18,24)（现状逐字节不变）。"""
        pygame.init()
        try:
            surface = pygame.display.set_mode((800, 600))
            draw_load_screen(surface, LoadScreenState("t", 1.0))
            assert surface.get_at((4, 4))[:3] == (16, 18, 24)
        finally:
            pygame.quit()
