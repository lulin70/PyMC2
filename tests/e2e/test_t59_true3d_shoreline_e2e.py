"""T5-9 水面泡沫渐变终审 E2E（差异清单第 5 项收口——docs/TRUE3D_DESIGN_20261209.md §8）：

岸线同 zoom 截图 + 三档渐变结构钉。T4-5 实装后终审发现观感缺陷根因链（S1 考证）：
packed dword alpha 直读爆炸 / 水面平面与 alphaDepth 判据域错位（×0.25 vs ×16）——
修复后 m04 岸滩取景：浅水透水床（alpha 0x7D）→ 深水实色（0xFF）渐变可见。
无真实资产或 GL 栈环境 skipif（CI 跳过；本地全量取证）。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import numpy as np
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
SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "docs" / "assets" / "uat_t59"
FRAME_DT = 1 / 60
_REAL_ROOT = default_pack_root()
# 全图岸滩 tile (21,36)（elev≈51.3 贴水面 50）→ mesh 窗内 (col=8, row=12)——crop(13,24)
SHORE_WORLD = ((21 - 13 + 0.5) * 32, (36 - 24 + 0.5) * 32)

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
    data = renderer._gl.read_pixels(components=3)  # type: ignore[union-attr]
    image = pygame.image.frombuffer(data, renderer._gl.size, "RGB")  # type: ignore[union-attr]
    return pygame.transform.flip(image, False, True)


@pytest.fixture()
def shoreline_game(screen: pygame.Surface) -> main_module.Game:
    """mc2_m04 战局（岸滩 (21,36) 取景）→ create_game(projection="true3d") 全链。"""
    assert _REAL_ROOT is not None
    missions_dir = _REAL_ROOT / "Data" / "missions"
    mission = load_mission_pak(missions_dir / "mc2_m04.pak")
    water = load_mission_water(missions_dir / "mc2_m04.fit")
    built = build_battle_from_mission_pak(
        missions_dir / "mc2_m04.pak",
        missions_dir / "mc2_m04.fit",
        _REAL_ROOT / "Data" / "Objects" / "object2.pak",
    )
    pack = MC2AssetPack.load(_REAL_ROOT)
    assert pack is not None
    game = main_module.create_game(
        screen,
        service=built.service,
        asset_pack=pack,
        projection="true3d",
        mission_terrain=mission,
        water_params=water,
        mission_crop=built.crop_origin,
    )
    game.camera.x = SHORE_WORLD[0] - game.screen.get_width() / 2
    game.camera.y = SHORE_WORLD[1] - game.screen.get_height() / 2
    return game


class TestT59ShorelineGradient:
    """T5-9 DOD：三档渐变结构生效 + 岸线同 zoom 截图（浅透深实人工终审产物）。"""

    def test_gradient_structure_active(self, shoreline_game: main_module.Game) -> None:
        """mesh 级结构钉：水域顶点 alpha 分布含浅/深两档以上（归一化 + 同域换算生效）。"""
        game = shoreline_game
        for _ in range(3):
            main_module.run_frame(game, FRAME_DT)
        renderer = game.renderer
        assert isinstance(renderer, Renderer3D)
        mesh = renderer._mesh
        assert mesh is not None and mesh.water_tile_count() > 0, "裁剪窗内无水域 tile"
        plane = renderer._water_plane_z()
        depth = renderer._water_alpha_depth_px()
        assert plane == pytest.approx(50.0 * 0.25)  # m04 fit elevation 同域（WU_TO_PX）
        assert depth == pytest.approx(15.0 * 0.25)  # m04 fit alphaDepth 同域
        alphas = mesh.water_alphas(plane, depth, *renderer._water_alpha_levels())
        # m04 缓坡岸滩（elev 35..50 edge 域 / 5..35 mid / <5 deep）三档完整分布
        # = 渐变生效锚；packed dword 归一化失效时 min clamp 到 1.0（回归钉）。
        assert alphas.min() < 0.6, "无浅水透档（packed dword 归一化失效？）"
        assert alphas.max() > 0.9, "无深水实档（深域判据失效？）"
        assert (alphas < 0.6).sum() >= 4, "浅水顶点过少（缓坡带未入判据域）"

    def test_shoreline_screenshots(self, shoreline_game: main_module.Game) -> None:
        """岸线两档 zoom 截图：缺省 + 滚轮拉远（差异 5「同 zoom 对比」行动项收口）。"""
        game = shoreline_game
        for _ in range(3):
            main_module.run_frame(game, FRAME_DT)
        default_frame = _readback(game.renderer)
        assert save_screenshot(default_frame, "t59_shoreline_default.png").exists()
        for _ in range(60):  # 滚轮拉远（CameraKeys zoomOut 线性步进）
            main_module.handle_event(game, pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=(400, 300), button=5))
        main_module.run_frame(game, FRAME_DT)
        far_frame = _readback(game.renderer)
        assert save_screenshot(far_frame, "t59_shoreline_far.png").exists()

    def test_shallow_brighter_than_deep(self, shoreline_game: main_module.Game) -> None:
        """像素钉：浅/深带像素色彩显著不同（α 混合生效——0.49 透水床 vs 1.0 纯水纹
        数学上必不同色；亮度方向不钉——水床纹理受 shadow@30 压暗，方向随任务）。"""
        game = shoreline_game
        renderer = game.renderer
        for _ in range(3):
            main_module.run_frame(game, FRAME_DT)
        mesh = renderer._mesh
        assert mesh is not None
        plane = renderer._water_plane_z()
        depth_px = renderer._water_alpha_depth_px()
        alphas = mesh.water_alphas(plane, depth_px, *renderer._water_alpha_levels())
        rows, cols = np.nonzero(mesh._water_mask())

        def _band_rgb(lo: float, hi: float) -> tuple[float, float, float] | None:
            """alpha ∈ (lo,hi] 顶点（距取景中心最近 12 个）→ 投影采样均值 RGB。"""
            hits = (alphas > lo) & (alphas <= hi)
            if not hits.any():
                return None
            surface = _readback(renderer)
            scored: list[tuple[float, int]] = []
            for vertex in np.nonzero(hits)[0]:
                r, c = rows[vertex // 4], cols[vertex // 4]
                wx = float((c + (vertex % 4) % 2) * 32)
                wy = float((r + (vertex % 4) // 2) * 32)
                dist = abs(wx - SHORE_WORLD[0]) + abs(wy - SHORE_WORLD[1])
                scored.append((dist, int(vertex)))
            scored.sort()
            pixels: list[tuple[int, int, int]] = []
            for _dist, vertex in scored[:12]:
                r, c = rows[vertex // 4], cols[vertex // 4]
                wx = float((c + (vertex % 4) % 2) * 32)
                wy = float((r + (vertex % 4) // 2) * 32)
                sx, sy = renderer.world_to_screen(wx, wy, game.camera.x, game.camera.y)
                if not (0 <= sx < SCREEN_SIZE[0] and 0 <= sy < SCREEN_SIZE[1]):
                    continue
                for dx in (-2, 0, 2):
                    for dy in (-2, 0, 2):
                        if 0 <= sx + dx < SCREEN_SIZE[0] and 0 <= sy + dy < SCREEN_SIZE[1]:
                            pixels.append(surface.get_at((int(sx) + dx, int(sy) + dy))[:3])
            if not pixels:
                return None
            arr = np.asarray(pixels, dtype=float)
            return tuple(float(v) for v in arr.mean(axis=0))

        shallow = _band_rgb(0.3, 0.6)  # alpha 0x7D≈0.49 浅水透带
        deep = _band_rgb(0.9, 1.01)  # alpha 0xFF 深水实带
        assert shallow is not None and deep is not None, "取景窗内浅/深带未入画"
        dist = sum(abs(a - b) for a, b in zip(shallow, deep, strict=True))
        assert dist > 15.0, f"浅/深带色彩无差异（ΔRGB={dist:.1f}——三档渐变观感失效）"

    def test_middle_band_present(self, shoreline_game: main_module.Game) -> None:
        """三档中档（alpha 0xC8）在岸线缓坡带分布——渐变过渡连续性锚。"""
        game = shoreline_game
        renderer = game.renderer
        for _ in range(2):
            main_module.run_frame(game, FRAME_DT)
        mesh = renderer._mesh
        assert mesh is not None
        alphas = mesh.water_alphas(
            renderer._water_plane_z(), renderer._water_alpha_depth_px(), *renderer._water_alpha_levels()
        )
        mid_mask = (alphas > 0.61) & (alphas < 0.9)
        assert mid_mask.sum() >= 4, "无中档过渡带（三档判据断裂）"
