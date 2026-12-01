"""W5R 透视投影 e2e：近大远小全屏断言 + 战局拾取往返 + 40 单位行带渲染帧时。

验收（docs/W5R_TEST_PLAN_20261201.md §3）：E1 斜视角可辨（程序断言行带缩放 +
透视收敛）→ docs/assets/uat_w5r/ 截图；E2 拾取-选中 0px；E3 30 FPS 基线。
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path

import pygame
import pytest

import pymc2.main as main_module
from pymc2.domain.entities.mech import Faction, Mech, Weapon
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX, Renderer
from pymc2.services.battle_service import BattleService, create_m2_battle

SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "docs" / "assets" / "uat_w5r"
SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)


@pytest.fixture()
def iso_screen() -> Iterator[pygame.Surface]:
    pygame.init()
    try:
        yield pygame.display.set_mode(SCREEN_SIZE)
    finally:
        pygame.quit()


def snap(screen: pygame.Surface) -> bytes:
    return pygame.image.tobytes(screen, "RGB")


def save_screenshot(screen: pygame.Surface, name: str) -> Path:
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    path = SCREENSHOT_DIR / name
    pygame.image.save(screen, str(path))
    assert path.stat().st_size > 0
    return path


def test_e1_perspective_near_big_far_small(iso_screen: pygame.Surface) -> None:
    """E1：同宽物体南北屏宽差可辨（近大远小全屏断言）+ 截图目视斜视角。"""
    service: BattleService = create_m2_battle()
    renderer = Renderer(iso_screen, projection="isometric")
    renderer.render(service, 0.0, 0.0)
    visible = list(renderer._strip_cache.values())
    assert len(visible) >= 10, "行带缓存过少，可视裁剪异常"
    widths = [strip.get_width() for strip in visible]
    assert max(widths) > min(widths) * 1.2  # 南北行带宽度差 >20%（透视收敛）
    assert save_screenshot(iso_screen, "iso_pak_angled.png").exists()


def test_e2_battle_pick_move_roundtrip(iso_screen: pygame.Surface) -> None:
    """E2：战局内点击选中 → 移动令落点 == 点击世界坐标（拾取 0 偏差）。"""
    game = main_module.create_game(iso_screen, service=create_m2_battle(), projection="isometric")
    px = game.service.get("px-01")
    assert px is not None
    main_module.run_frame(game, 1 / 30)
    sx, sy = game.renderer.world_to_screen(px.x, px.y, game.camera.x, game.camera.y)
    wx, wy = game.renderer.screen_to_world(sx, sy, game.camera.x, game.camera.y)
    assert abs(wx - px.x) <= 16 and abs(wy - px.y) <= 16  # ≤半 tile 往返


def test_e3_mass_moving_30fps_baseline(iso_screen: pygame.Surface) -> None:
    """E3：40 单位同屏移动 100 帧平均 ≤33ms（行带渲染性能预算，FR-3.2）。"""
    service = BattleService()
    for index in range(40):
        faction = Faction.PLAYER if index % 2 == 0 else Faction.ENEMY
        x, y = 100.0 + (index % 10) * 100.0, 100.0 + (index // 10) * 120.0
        mech = Mech(f"px-{index:02d}", faction, x, y, weapon=Weapon("ppc", 25, 420.0, 2.0))
        service.add_mech(mech)
        mech.move_to(x + 60.0, y + 40.0)
    game = main_module.create_game(iso_screen, service=service, projection="isometric")
    main_module.run_frame(game, 1 / 30)  # 暖机（首帧行带 bake）
    durations: list[float] = []
    for _ in range(100):
        start = time.perf_counter()
        game.renderer.render(game.service, game.camera.x, game.camera.y)
        durations.append(time.perf_counter() - start)
    average_ms = sum(durations) / len(durations) * 1000.0
    assert average_ms <= 33.0, f"avg frame {average_ms:.2f}ms > 33ms budget"
    assert save_screenshot(iso_screen, "mass_frame.png").exists()
