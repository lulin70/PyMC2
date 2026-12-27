#!/usr/bin/env python3
"""W13 帧预算基准（真机口径——不入 CI 阈值，软渲 CI 数值无意义）。

用法（真机 Mac，真实视频驱动）：
    python scripts/benchmark_frame_budget.py [--frames 300] [--mc2-assets PATH]

口径：
- 战斗局 = create_game 缺省注入（或 --mc2-assets 官方资产包）；
- 每帧 = 一次 run_frame_fixed(elapsed=1/60)（固定 1 子步 + 插值渲染——主循环
  高帧率路径单帧成本上界口径）；
- 输出 p50/p95/最大 帧耗时 + <16.67ms（60Hz）/<8.33ms（120Hz）占比 + 渲染
  分段（GL render vs overlays）留痕。
"""

from __future__ import annotations

import argparse
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pygame  # noqa: E402

import pymc2.main as main_module  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frames", type=int, default=300, help="采样帧数（缺省 300 = 5s@60Hz 口径）")
    parser.add_argument("--mc2-assets", type=str, default=None, help="官方资产包路径（缺省自动发现）")
    args = parser.parse_args()

    pygame.init()
    pygame.display.set_caption("PyMC2 帧预算基准")
    screen = pygame.display.set_mode((1280, 720))
    assets = None
    if args.mc2_assets:
        from pymc2.infrastructure.mc2_assets import MC2AssetPack

        assets = MC2AssetPack.load(args.mc2_assets)
    game = main_module.create_game(screen, asset_pack=assets, projection="true3d")
    game.renderer.sensor_radius_tiles = main_module.DEFAULT_SENSOR_RADIUS_TILES

    gl_ms: list[float] = []
    frame_ms: list[float] = []
    elapsed = main_module.SIMULATION_DT_S
    for _ in range(args.frames):
        t0 = time.perf_counter()
        main_module.run_frame_fixed(game, elapsed)
        t1 = time.perf_counter()
        frame_ms.append((t1 - t0) * 1000.0)
        gl_ms.append(getattr(game.renderer, "_last_render_ms", 0.0))

    def pct(values: list[float], q: float) -> float:
        ordered = sorted(values)
        return ordered[min(int(len(ordered) * q), len(ordered) - 1)]

    budget_60 = sum(1 for v in frame_ms if v < 16.67) / len(frame_ms) * 100.0
    budget_120 = sum(1 for v in frame_ms if v < 8.33) / len(frame_ms) * 100.0
    print(f"帧数 {args.frames}（run_frame_fixed 1 子步 + 渲染，1280×720 true3d）")
    print(f"帧耗时 ms: p50={pct(frame_ms, 0.5):.2f} p95={pct(frame_ms, 0.95):.2f} max={max(frame_ms):.2f}")
    if any(v > 0 for v in gl_ms):
        print(f"GL render ms: p50={pct(gl_ms, 0.5):.2f} p95={pct(gl_ms, 0.95):.2f}")
    print(f"60Hz 预算占比（<16.67ms）: {budget_60:.1f}%")
    print(f"120Hz 预算占比（<8.33ms）: {budget_120:.1f}%")
    print(f"均值 {statistics.fmean(frame_ms):.2f} ms → 解锁帧率上限 ≈ {1000.0 / statistics.fmean(frame_ms):.0f} fps")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
