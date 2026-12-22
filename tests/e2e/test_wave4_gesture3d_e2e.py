"""波4 3D gesture e2e（真实资产 + GL 栈——skipif 门控，CI 无环境跳过）。

旅程：Madcat 三姿态同框（Hit 受击 recoil pitch / HitLeft 侧倾 roll / Fall
击倒翻滚 pitch 90°）→ 渲染取景帧 → 截图留痕（docs/assets/uat_wave4/）。
_gesture_pose 官方方向语义直源（mech.h:97-122 + A3 Fall 映射）。"""

from __future__ import annotations

import pathlib

import pygame
import pytest

from pymc2.domain.elevation import ElevationGrid
from pymc2.domain.entities.mech import HIT_PULSE_S
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.presentation.camera3d import Camera3D
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.presentation.renderer3d import _HIT_PULSE_AMP, _gesture_pose
from pymc2.presentation.scene3d import TERRAIN_TILE_PX, GLScene, TerrainMesh

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SHOT_DIR = "docs/assets/uat_wave4"
_REAL_ROOT = default_pack_root()

pytestmark = [
    pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）"),
    pytest.mark.skipif(GLScene.create(SCREEN_SIZE) is None, reason="无 GL 栈（dummy 驱动 + 无 EGL/OSMesa）"),
]


def test_gesture_poses_journey() -> None:
    """三姿态旅程：受击 recoil（pitch）/侧倾（roll）/击倒翻滚（pitch ±90°）→
    同框渲染 → 截图目检（姿态方向差异显形）。"""
    pygame.init()
    pygame.display.set_mode(SCREEN_SIZE)  # convert/贴图管线依赖显示面（C1/C4 同口径）
    pack = MC2AssetPack.load(_REAL_ROOT)
    assert pack is not None
    ase_path = pack._find_ase("madcat")
    assert ase_path is not None
    scene_ase = _parse_ase_safe(ase_path)
    texture = pack._sprites.get("madcatrgb")
    assert texture is not None
    mesh = _build_mesh(scene_ase)
    gl = GLScene.create(SCREEN_SIZE)
    assert gl is not None
    grass = pygame.Surface((TERRAIN_TILE_PX, TERRAIN_TILE_PX))
    grass.fill((60, 140, 60))
    road = pygame.Surface((TERRAIN_TILE_PX, TERRAIN_TILE_PX))
    road.fill((120, 120, 120))
    gl.upload_terrain(TerrainMesh.from_elevation(ElevationGrid()), grass, road)
    camera = Camera3D(SCREEN_SIZE)
    camera.target = (20 * TERRAIN_TILE_PX, 20 * TERRAIN_TILE_PX)
    gl.upload_mech(mesh, texture)
    gl.render_frame()
    gl.render_terrain(camera)
    # 三姿态摆位：受击 recoil（pitch 负）/ HitLeft 侧倾（roll 负）/ Fall 击倒（pitch 90°）
    poses = [
        _gesture_pose(None, 0.8 * HIT_PULSE_S, "front"),  # 受击 recoil
        _gesture_pose(None, 0.8 * HIT_PULSE_S, "left"),  # HitLeft 侧倾
        _gesture_pose(1.0, 0.0, "front"),  # Fall 击倒翻滚 90°
    ]
    offsets = [(-60.0, 50.0), (0.0, 50.0), (60.0, 50.0)]
    center = 20 * TERRAIN_TILE_PX
    assert poses[0][0] == pytest.approx(-_HIT_PULSE_AMP)  # recoil 方向取证
    assert poses[1] == (pytest.approx(0.0), pytest.approx(-_HIT_PULSE_AMP))  # 侧倾取证
    assert poses[2][0] == 90.0  # 击倒全翻取证
    for (pitch_deg, roll_deg), (dx, dy) in zip(poses, offsets, strict=True):
        gl.render_mech(
            camera, (center + dx, center + dy), heading_deg=0.0, z=0.0, pitch_deg=pitch_deg, roll_deg=roll_deg
        )
    data = gl.read_pixels(components=3)
    surface = pygame.image.frombuffer(data, gl.size, "RGB")
    surface = pygame.transform.flip(surface, False, True)
    pathlib.Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)
    pygame.image.save(surface, f"{SHOT_DIR}/wave4_gesture_poses.png")
    assert surface.get_at((SCREEN_SIZE[0] // 2, SCREEN_SIZE[1] // 2))[:3] != (41, 64, 36)


def _parse_ase_safe(path: object) -> object:
    from pymc2.infrastructure.ase_parser import parse_ase

    return parse_ase(path)  # type: ignore[arg-type]


def _build_mesh(scene_ase: object) -> object:
    from pymc2.presentation.mech3d import MechMesh3D

    return MechMesh3D.from_nodes(scene_ase.nodes)  # type: ignore[attr-defined]
