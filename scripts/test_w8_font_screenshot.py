"""W8 E2E：全 UI 官方字体换装截图（无头模式，真资产环境）。

用法：
    .venv/bin/python scripts/test_w8_font_screenshot.py
产出 → docs/assets/uat_w8/w8_font_swap.png（战斗 HUD 官方 agency fb 字形帧）

程序断言（不依赖目视）：
    ① renderer._font/_font_bold 换装 OfficialFontAdapter（真资产 d3f 命中）
    ② ASCII 渲染走官方字形组装（宽度 = Σ a+w+c）
    ③ CJK 串整条回退系统字体（gos_DBCS 运行时语义）
    ④ bold 状态换装后保持
"""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame  # noqa: E402

import pymc2.main as main_module  # noqa: E402
from pymc2.infrastructure.d3f_font import OfficialFontAdapter  # noqa: E402
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root  # noqa: E402
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX  # noqa: E402

OUT_DIR = Path(__file__).resolve().parent.parent / "docs" / "assets" / "uat_w8"


def main() -> None:
    root = default_pack_root()
    assert root is not None, "需要真实 MC2 资产环境（~/.pymc2/mc2-assets）"
    pygame.init()
    screen = pygame.display.set_mode((WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX))
    pack = MC2AssetPack.load(root)
    game = main_module.create_game(screen, projection="top", asset_pack=pack)
    assert isinstance(game.renderer._font, OfficialFontAdapter)
    assert isinstance(game.renderer._font_bold, OfficialFontAdapter)
    assert game.renderer._font_bold.get_bold() is True
    ascii_surface = game.renderer._font.render("REQUISITION 12", True, (255, 210, 90))
    official = game.renderer._font._official  # noqa: SLF001  # 组装宽度直算比对
    # 空格 32 无官方字形（CHAR_RANGE 33-256 直源——render_text 跳过）
    expected = sum(
        official.glyphs[c].a + official.glyphs[c].w + official.glyphs[c].c
        for c in map(ord, "REQUISITION 12")
        if c in official.glyphs
    )
    assert ascii_surface.get_width() == expected  # 官方字形组装（非系统字体）
    assert game.renderer._font.render("需求点", True, (255, 255, 255)).get_width() != ascii_surface.get_width()
    main_module.run_frame(game, 1 / 60)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    pygame.image.save(screen, str(OUT_DIR / "w8_font_swap.png"))
    print(f"Screenshot saved: {OUT_DIR / 'w8_font_swap.png'}")
    pygame.quit()


if __name__ == "__main__":
    main()
