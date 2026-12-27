#!/usr/bin/env python3
"""W17 uat：PilotReview 屏官方布局渲染截图（docs/assets/uat_w17/）。

真资产路径（缺资产 → 程序化面板回退也截图留痕）：
- PilotReviewStatic0..18 官方铺底 + PilotReviewRect0 列表区（29,75-586,569）
- 条目 = 幸存（名/kills/rank）+ 阵亡（KIA 前缀深红行——DeadPilotListItem 语义）
- PilotReviewButton0 DONE @641,512 官方位文案叠加
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pygame  # noqa: E402

from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root  # noqa: E402
from pymc2.presentation.pilot_review import (  # noqa: E402
    PilotReviewEntry,
    PilotReviewState,
    draw_pilot_review_screen,
)


def main() -> int:
    pygame.init()
    screen = pygame.display.set_mode((1280, 720))
    pygame.display.set_caption("PyMC2 uat W17 PilotReview")
    out_dir = Path(__file__).resolve().parent.parent / "docs" / "assets" / "uat_w17"
    out_dir.mkdir(parents=True, exist_ok=True)

    pack = MC2AssetPack.load(default_pack_root()) if default_pack_root() else None
    layout = pack.pilot_review_layout if pack is not None else None
    list_rect = pack.pilot_review_list_rect if pack is not None else None
    print(f"资产包：{'真资产' if pack else '缺省（程序化回退）'}；官方布局：{'在' if layout else '缺'}")

    entries = [
        PilotReviewEntry(name="player-gunner", kills=7, rank_label="Rank 3", dead=False, mech_id="px-01"),
        PilotReviewEntry(name="player-rookie", kills=2, rank_label="Rank 1", dead=False, mech_id="px-02"),
        PilotReviewEntry(name="veteran", kills=4, rank_label="Rank 2", dead=False, mech_id="px-03"),
        PilotReviewEntry(name="hero", kills=0, rank_label="", dead=True, mech_id="px-04"),
    ]
    state = PilotReviewState(entries=entries)
    offset = (0, 0)
    if layout is not None:
        width, height = layout.canvas_size
        offset = (max(0, (1280 - width) // 2), max(0, (720 - height) // 2))
    draw_pilot_review_screen(screen, state, layout, list_rect, offset)
    pygame.display.flip()
    out = out_dir / "w17_pilot_review.png"
    pygame.image.save(screen, out)
    print(f"截图：{out}（条目 4 = 幸存 3 + KIA 1；Rect0={list_rect}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
