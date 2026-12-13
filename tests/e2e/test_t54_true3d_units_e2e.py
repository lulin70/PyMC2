"""T5-4 真 3D 载具/炮塔单位 E2E（docs/TRUE3D_DESIGN_20261209.md §8/T5-4）：

fit 单位全类 3D 化（kind → UNIT_SPRITE_NAMES stem 回退链 + ASE BITMAP
纹理回退——Storm/Centipede/MediumAutoCannonTurret 直源）→ 载具群对焦截图
人工终审。无真实资产或 GL 栈环境 skipif（CI 跳过；本地取证）。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pygame
import pytest

import pymc2.main as main_module
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.infrastructure.mission_pak import load_mission_pak, load_mission_water
from pymc2.presentation.renderer3d import Renderer3D
from pymc2.presentation.scene3d import GLScene
from pymc2.services.mission_pak_builder import build_battle_from_mission_pak

SCREEN_SIZE = (1280, 800)
SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "docs" / "assets" / "uat_t54"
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


@pytest.fixture(scope="module")
def pack() -> MC2AssetPack:
    assert _REAL_ROOT is not None
    loaded = MC2AssetPack.load(_REAL_ROOT)
    assert loaded is not None
    return loaded


def _build_game(screen: pygame.Surface, pack: MC2AssetPack, mission: str) -> main_module.Game:
    assert _REAL_ROOT is not None
    missions_dir = _REAL_ROOT / "Data" / "Missions"
    built = build_battle_from_mission_pak(
        missions_dir / f"{mission}.pak",
        missions_dir / f"{mission}.fit",
        _REAL_ROOT / "Data" / "Objects" / "object2.pak",
    )
    return main_module.create_game(
        screen,
        service=built.service,
        asset_pack=pack,
        projection="true3d",
        mission_terrain=load_mission_pak(missions_dir / f"{mission}.pak"),
        water_params=load_mission_water(missions_dir / f"{mission}.fit"),
        mission_crop=built.crop_origin,
    )


class TestTrue3dUnitClasses:
    """T5-4 DOD：载具/炮塔 mesh+纹理解析全链（真资产钉）。"""

    def test_vehicle_resolves(self, pack: MC2AssetPack) -> None:
        """m02a storm-06（载具）→ Storm.ase mesh + Storm.tga 纹理。"""
        renderer = Renderer3D.__new__(Renderer3D)  # 解析链纯对象路径（不建 GL）
        renderer.asset_pack = pack
        renderer._mech_cache = {}
        entry = renderer._mech_meshes("storm-06", kind="vehicle")
        assert entry is not None
        mesh, walk, texture = entry
        assert mesh.face_count > 0
        assert walk is None  # 载具无 walk 相位（静态 mesh）
        assert texture is not None and texture.get_size() == (128, 128)  # Storm.tga

    def test_turret_resolves_by_kind(self, pack: MC2AssetPack) -> None:
        """turret-15（通用编号）→ kind 分派 mediumautocannonturret。"""
        renderer = Renderer3D.__new__(Renderer3D)
        renderer.asset_pack = pack
        renderer._mech_cache = {}
        entry = renderer._mech_meshes("turret-15", kind="turret")
        assert entry is not None
        mesh, _walk, texture = entry
        assert mesh.face_count == 60  # MediumAutoCannonTurret.ase 全节点实测（2 节点）
        assert texture is not None  # Turrets.tga（ASE BITMAP 回退）

    def test_unknown_id_still_misses(self, pack: MC2AssetPack) -> None:
        """未知 id + 未知 kind → None（负缓存口径不回归）。"""
        renderer = Renderer3D.__new__(Renderer3D)
        renderer.asset_pack = pack
        renderer._mech_cache = {}
        assert renderer._mech_meshes("no-such-thing", kind="mech") is None

    def test_units_render_in_game(self, screen: pygame.Surface, pack: MC2AssetPack) -> None:
        """m02a 战局渲染不炸：全单位走 kind 链（载具+机甲混合编制）。"""
        game = _build_game(screen, pack, "mc2_m02a")
        for _ in range(3):
            main_module.run_frame(game, 1 / 60)

    def test_vehicle_screenshot(self, screen: pygame.Surface, pack: MC2AssetPack) -> None:
        """对焦 m02a 载具群 → uat_t54 截图（人工终审 = 坦克/装甲车成型贴图）。"""
        game = _build_game(screen, pack, "mc2_m02a")
        vehicles = [u for u in game.service.mechs.values() if type(u).__name__.lower() == "vehicle"]
        assert vehicles, "m02a 无载具（编制漂移）"
        game.camera.x = vehicles[0].x - game.screen.get_width() / 2
        game.camera.y = vehicles[0].y - game.screen.get_height() / 2
        for _ in range(2):
            main_module.run_frame(game, 1 / 60)
        r: Renderer3D = game.renderer
        assert isinstance(r, Renderer3D)
        img = pygame.transform.flip(
            pygame.image.frombuffer(r._gl.read_pixels(components=3), r._gl.size, "RGB"), False, True
        )
        SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        path = SCREENSHOT_DIR / "t54_true3d_units.png"
        pygame.image.save(img, str(path))
        assert path.stat().st_size > 0
