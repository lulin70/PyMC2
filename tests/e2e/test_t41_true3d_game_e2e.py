"""T4-1 真 3D 集成 E2E（docs/TRUE3D_DESIGN_20261209.md §5/T4-1 DOD）：

main 组合根 create_game(projection="true3d") 全链——Renderer3D 注入 Game、run_frame
推进（地形/水面/机甲/粒子/HUD 一帧全管线）、点击选中（screen_to_world 逆变换）、
SHIFT+方向键旋转、滚轮缩放、walk/idle 两态截图（人工终审产物）。
无真实资产或 GL 栈环境 skipif（CI 跳过；本地全量取证）。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pygame
import pytest

import pymc2.main as main_module
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.infrastructure.mission_pak import load_mission_pak, load_mission_water
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.presentation.renderer3d import Renderer3D
from pymc2.presentation.scene3d import GLScene
from pymc2.services.mission_pak_builder import build_battle_from_mission_pak

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "docs" / "assets" / "uat_t41"
FRAME_DT = 1 / 60
_REAL_ROOT = default_pack_root()

pytestmark = [
    pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）"),
    pytest.mark.skipif(GLScene.create(SCREEN_SIZE) is None, reason="无 GL 栈（dummy 驱动 + 无 EGL/OSMesa）"),
]


@pytest.fixture()
def screen() -> Iterator[pygame.Surface]:
    pygame.init()
    try:
        yield pygame.display.set_mode(SCREEN_SIZE)
    finally:
        pygame.quit()


def save_screenshot(surface: pygame.Surface, name: str) -> Path:
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    path = SCREENSHOT_DIR / name
    pygame.image.save(surface, str(path))
    assert path.stat().st_size > 0
    return path


def _readback(renderer: Renderer3D) -> pygame.Surface:
    """standalone FBO readback → pygame 面（GL 原点左下翻转）。"""
    data = renderer._gl.read_pixels(components=3)  # type: ignore[union-attr]
    image = pygame.image.frombuffer(data, renderer._gl.size, "RGB")  # type: ignore[union-attr]
    return pygame.transform.flip(image, False, True)


def _pixel(surface: pygame.Surface, x: int, y: int) -> tuple[int, int, int]:
    return surface.get_at((x, y))[:3]


def _center_camera_on_players(game: main_module.Game) -> tuple[float, float]:
    """相机对准最密集玩家群（3D 视场 ~±96 世界 px——透视窄视场；全体 mean 会
    落在两群之间的空地，机甲不入画）。"""
    players = [u for u in game.service.mechs.values() if u.alive]
    best: tuple[int, float, float] | None = None
    for anchor in players:
        count = sum(1 for p in players if abs(p.x - anchor.x) <= 90 and abs(p.y - anchor.y) <= 90)
        if best is None or count > best[0]:
            best = (count, anchor.x, anchor.y)
    assert best is not None, "m04 战局无存活玩家单位"
    _, cx, cy = best
    game.camera.x = cx - game.screen.get_width() / 2
    game.camera.y = cy - game.screen.get_height() / 2
    return (cx, cy)


@pytest.fixture()
def m04_game(screen: pygame.Surface) -> main_module.Game:
    """mc2_m04 pak 战局（水陆同框）→ create_game(projection="true3d") 组合根全链。"""
    assert _REAL_ROOT is not None
    missions_dir = _REAL_ROOT / "Data" / "missions"
    mission = load_mission_pak(missions_dir / "mc2_m04.pak")
    water = load_mission_water(missions_dir / "mc2_m04.fit")
    built = build_battle_from_mission_pak(
        missions_dir / "mc2_m04.pak",
        missions_dir / "mc2_m04.fit",
        _REAL_ROOT / "Data" / "Objects" / "object2.pak",
    )
    battle = built.service
    pack = MC2AssetPack.load(_REAL_ROOT)
    assert pack is not None
    game = main_module.create_game(
        screen,
        service=battle,
        asset_pack=pack,
        projection="true3d",
        mission_terrain=mission,
        water_params=water,
        mission_crop=built.crop_origin,  # 3D 网格切片对齐逻辑层 40×40 裁剪窗
    )
    game.renderer.sensor_radius_tiles = 6
    _center_camera_on_players(game)  # 3D 视场窄（~6 tiles）——取证前对准玩家群
    return game


class TestTrue3dGameIntegration:
    """T4-1 DOD：true3d 分派 + run_frame 全管线 + 交互链 + walk/idle 终审产物。"""

    def test_full_pipeline_and_screenshot(self, m04_game: main_module.Game) -> None:
        """run_frame ×3 全管线不炸 + 截图：地形非空 + HUD 顶条 + 玩家机甲入画。"""
        game = m04_game
        assert isinstance(game.renderer, Renderer3D)
        cx, cy = _center_camera_on_players(game)
        for _ in range(3):
            main_module.run_frame(game, FRAME_DT)
        surface = _readback(game.renderer)
        assert save_screenshot(surface, "t41_true3d_game.png").exists()
        # HUD 顶条（0,0 起 34px 暗板——_HUD_TOP 配色直源）
        assert sum(_pixel(surface, 400, 8)) < 220, "HUD 顶条未命中"
        # 地形已接管画面（多样本色彩差异 > 纯色清屏）
        samples = {_pixel(surface, x, y) for x in range(200, 1000, 100) for y in range(120, 700, 100)}
        assert len(samples) >= 8, "地形未入画（画面近纯色）"
        # 玩家机甲入画：群心投影位邻域含非草绿像素（机甲贴图/选中环）
        mx, my = game.renderer.world_to_screen(cx, cy, game.camera.x, game.camera.y)
        mx, my = max(0, min(SCREEN_SIZE[0] - 1, mx)), max(0, min(SCREEN_SIZE[1] - 1, my))
        mech_hits = sum(
            1
            for dx in range(-40, 41, 4)
            for dy in range(-40, 41, 4)
            if 0 <= mx + dx < SCREEN_SIZE[0]
            and 0 <= my + dy < SCREEN_SIZE[1]
            and (lambda p: not (p[1] > p[0] and p[1] > p[2]))(_pixel(surface, mx + dx, my + dy))
        )
        assert mech_hits >= 5, f"玩家机甲未入画（screen={mx},{my} hits={mech_hits}）"

    def test_click_select_roundtrip(self, m04_game: main_module.Game) -> None:
        """点击选中：unit → world_to_screen → MOUSEBUTTONDOWN/UP → selected_ids 命中。"""
        game = m04_game
        unit = next(u for u in game.service.mechs.values() if u.alive)
        cam = game.camera
        sx, sy = game.renderer.world_to_screen(unit.x, unit.y, cam.x, cam.y)
        main_module.handle_event(game, pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=(sx, sy), button=1))
        main_module.handle_event(game, pygame.event.Event(pygame.MOUSEBUTTONUP, pos=(sx, sy), button=1))
        assert unit.id in game.service.selected_ids, "真 3D 点击选中失败（screen_to_world 逆变换断链）"

    def test_shift_arrow_rotates_camera(self, m04_game: main_module.Game) -> None:
        """SHIFT+右方向键长按 → realRotation 累进达 rotationInc 步进（源码语义）。"""
        game = m04_game
        yaw_before = game.renderer._camera.yaw_deg
        for _ in range(120):  # 长按 120 帧（累进器达阈值才步进）
            main_module.handle_event(
                game, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RIGHT, mod=pygame.KMOD_SHIFT)
            )
        assert game.renderer._camera.yaw_deg != yaw_before

    def test_wheel_zooms_camera(self, m04_game: main_module.Game) -> None:
        """滚轮上 → zoomChoiceIn（×5 档距；altitude 单步 ~12px 即下降）。"""
        game = m04_game
        alt_before = game.renderer._camera.altitude
        main_module.handle_event(game, pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=(400, 300), button=4))
        assert game.renderer._camera.altitude < alt_before

    def test_walk_idle_states_screenshots(self, m04_game: main_module.Game) -> None:
        """T4-4 两态：静止 = idle 静态网格；move_target 非空 = walk 相位推进 + 截图。"""
        game = m04_game
        unit = next(u for u in game.service.mechs.values() if u.alive)
        # idle 帧
        main_module.run_frame(game, FRAME_DT)
        idle = _readback(game.renderer)
        assert save_screenshot(idle, "t41_idle_mech.png").exists()
        # 下达移动指令 → moving → walk 相位随时钟推进
        tile = (int(unit.x // 32) + 2, int(unit.y // 32))
        game.service.selected_ids = [unit.id]
        game.dispatcher.issue_move((unit.id,), tile, game.service)
        main_module.run_frame(game, FRAME_DT)
        assert unit.move_target is not None, "移动指令未生效（walk 前置）"
        phase0 = game.renderer.walk_phase()
        game.renderer.advance_animation(170.0)
        assert game.renderer.walk_phase() != phase0
        main_module.run_frame(game, FRAME_DT)
        walk = _readback(game.renderer)
        assert save_screenshot(walk, "t41_walk_mech.png").exists()
