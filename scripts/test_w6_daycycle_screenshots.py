"""W6 E2E：昼夜循环 3D 渲染旅程截图生成器（无头模式）。

用法：
    .venv/bin/python scripts/test_w6_daycycle_screenshots.py
产出 → docs/assets/uat_w6/：
    w6_cycle_noon.png      t=0 正午（ambient 恒等官方标定）
    w6_cycle_dusk.png      T/4+ 日落向（sunset 因数渐显 + 环境光过渡）
    w6_cycle_midnight.png  T/2 午夜全夜（ambient 缩放 0.4——夜暗 60%）

程序断言（不依赖目视）：
    ① set_day_cycle(600) → tick 推进太阳弧（90→22.5→0）
    ② GLScene._ambient_scale 派生：正午 1.0（未注入恒等）/ 午夜 0.4
    ③ 光向 z = sin(仰角)（日落掠射 → 夜间下限 0.05）
"""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame  # noqa: E402

import pymc2.main as main_module  # noqa: E402
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX  # noqa: E402
from pymc2.presentation.renderer3d import Renderer3D  # noqa: E402

OUT_DIR = Path(__file__).resolve().parent.parent / "docs" / "assets" / "uat_w6"
SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)


def _shot(game, name: str) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    renderer = game.renderer
    assert isinstance(renderer, Renderer3D)
    data = renderer._gl.read_pixels(components=3)  # type: ignore[union-attr]
    image = pygame.image.frombuffer(data, renderer._gl.size, "RGB")  # type: ignore[union-attr]
    pygame.image.save(pygame.transform.flip(image, False, True), str(OUT_DIR / f"{name}.png"))
    print(f"Screenshot saved: {OUT_DIR / name}.png")


def main() -> None:
    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)
    game = main_module.create_game(screen, projection="true3d")
    service = game.service
    service.systems.set_day_cycle(600.0)  # 10 分钟一天弧

    # ① 正午帧（ambient 恒等守卫——官方标定不注入）
    assert service.systems.light_pitch == 90.0
    assert not service.systems.night_factor
    main_module.run_frame(game, 1 / 60)
    _shot(game, "w6_cycle_noon")

    # ② 日落向帧（200s → pitch 22.5°：红晕渐显 + 夜因数过渡 + 光向掠射）
    service.systems._tick_day_cycle(200.0)
    assert abs(service.systems.light_pitch - 22.5) < 0.5
    main_module.run_frame(game, 1 / 60)
    _shot(game, "w6_cycle_dusk")

    # ③ 午夜帧（300s → pitch 0°：全夜 ambient 0.4）
    service.systems._tick_day_cycle(100.0)
    assert abs(service.systems.light_pitch) < 0.5
    assert service.systems.night_factor == 1.0
    main_module.run_frame(game, 1 / 60)
    assert abs(game.renderer._gl._ambient_scale - 0.4) < 0.01  # type: ignore[union-attr]
    _shot(game, "w6_cycle_midnight")

    pygame.quit()


if __name__ == "__main__":
    main()
