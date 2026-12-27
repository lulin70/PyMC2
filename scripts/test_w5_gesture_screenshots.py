"""W5 E2E：官方掷骰击倒 + fall 方向直源截图生成器（无头模式）。

用法：
    .venv/bin/python scripts/test_w5_gesture_screenshots.py
产出 → docs/assets/uat_w5/：
    w5_roll_knockdown.png   重击掷骰失败 → falling（正面来向 → fallbackward 官方向）
    w5_roll_saved.png       同伤害检定通过 → 站姿不倒（概率制直源）
    w5_weak_no_pulse.png    weak（<10）击中 → 无踉跄脉冲（mech.cpp:7519 分级）

程序断言（不依赖目视）：
    ① roll 99 ≥ skill 50 → 击倒状态机 falling；正面来向 hit_dir=front
    ② roll 0 < skill → knock_state=none（同伤害同射手）
    ③ weak 击中 hit_pulse_s == 0
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tests" / "integration"))

import pygame  # noqa: E402
from test_battle_service import SequencedRng  # noqa: E402

from pymc2.domain.entities.mech import Faction, Mech, Weapon  # noqa: E402
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX  # noqa: E402
from pymc2.services.battle_service import create_m1_battle  # noqa: E402

OUT_DIR = Path(__file__).resolve().parent.parent / "docs" / "assets" / "uat_w5"
SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)


def _save(screen: pygame.Surface, name: str) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / name
    pygame.image.save(screen, str(path))
    print(f"Screenshot saved: {path}")


def _setup(rng_values: list[float]) -> tuple[object, Mech, Mech]:
    service = create_m1_battle(rng=SequencedRng(rng_values))
    heavy = Mech("px-heavy", Faction.PLAYER, 592.0, 150.0, weapon=Weapon("ac20", 25, 420.0, 2.0))
    service.add_mech(heavy)
    tough = Mech("ex-tough", Faction.ENEMY, 592.0, 336.0, hull=400, weapon=Weapon("mlaser", 5, 500.0, 2.0))
    service.add_mech(tough)
    return service, heavy, tough


def _fire_to_impact(service, attacker_id: str, target_id: str) -> None:
    assert service.fire_at(attacker_id, target_id)
    for _ in range(10):
        service.tick(0.25)
        if not service.projectiles:
            break


def main() -> None:
    import pymc2.main as main_module

    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)
    game = main_module.create_game(screen, projection="top", asset_pack=None)

    # ① 掷骰失败 → 击倒（正面来向 → fallbackward 官方向）
    service, heavy, tough = _setup([0.0, 0.99])
    game.service = service
    assert service.fire_at("px-heavy", "ex-tough")
    for _ in range(10):
        service.tick(0.25)
        if not service.projectiles:
            break
    assert tough.alive and tough.knock_state == "falling"  # 检定失败 → 击倒
    assert tough.hit_dir == "front"  # 正面来向
    main_module.run_frame(game, 1 / 60)
    _save(screen, "w5_roll_knockdown.png")

    # ② 检定通过 → 不倒（概率制直源）
    service, heavy, tough = _setup([0.0, 0.0])
    game.service = service
    assert service.fire_at("px-heavy", "ex-tough")
    for _ in range(10):
        service.tick(0.25)
        if not service.projectiles:
            break
    assert tough.alive and tough.knock_state == "none" and tough.hit_pulse_s > 0.0
    main_module.run_frame(game, 1 / 60)
    _save(screen, "w5_roll_saved.png")

    # ③ weak（<10）击中 → 无踉跄脉冲（官方分级）
    service, _heavy, tough = _setup([0.0])
    game.service = service
    tough.register_hit((tough.x, tough.y - 64.0), 5.0)
    assert tough.hit_pulse_s == 0.0
    main_module.run_frame(game, 1 / 60)
    _save(screen, "w5_weak_no_pulse.png")

    pygame.quit()


if __name__ == "__main__":
    main()
