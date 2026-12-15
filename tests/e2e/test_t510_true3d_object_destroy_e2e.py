"""T5-10 静态对象摧毁态 E2E（docs/TRUE3D_DESIGN_20261209.md §8）：

m04 真战局全链——弹丸落点命中 BattleObject（Building::setDamage 语义）→
destroyed → 渲染层 destroyed 签名重建 → [TGLDamage] stump/dam mesh 分派 +
毁坏态影子。两帧对照截图（正常树 vs 树桩）人工终审产物。
无真实资产或 GL 栈环境 skipif（CI 跳过；本地全量取证）。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pygame
import pytest

import pymc2.main as main_module
from pymc2.domain.systems.ballistic import Projectile
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.infrastructure.mission_pak import load_mission_pak, load_mission_water
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.presentation.renderer3d import Renderer3D
from pymc2.presentation.scene3d import GLScene
from pymc2.services.mission_pak_builder import build_battle_from_mission_pak

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "docs" / "assets" / "uat_t510"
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
    data = renderer._gl.read_pixels(components=3)  # type: ignore[union-attr]
    image = pygame.image.frombuffer(data, renderer._gl.size, "RGB")  # type: ignore[union-attr]
    return pygame.transform.flip(image, False, True)


def _frame(game: main_module.Game) -> None:
    """单帧推进（鼠标居中防 CameraController 边缘滚动拉偏取证相机）。"""
    pygame.mouse.set_pos(game.screen.get_width() // 2, game.screen.get_height() // 2)
    main_module.run_frame(game, FRAME_DT)


@pytest.fixture()
def m04_game(screen: pygame.Surface) -> main_module.Game:
    """mc2_m04 战局（窗内 391 静态对象实体注入）→ create_game(projection="true3d")。"""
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
    game.renderer.sensor_radius_tiles = 6
    return game


class TestT510ObjectDestroy:
    """T5-10 DOD：对象摧毁全链（落点命中 → destroyed → 毁坏 mesh 渲染）+ 截图。"""

    def test_full_destroy_chain_and_screenshots(self, m04_game: main_module.Game) -> None:
        game = m04_game
        service = game.service
        # 目检对象选围墙（d_mediumwall 灰白条状高体——T5-8 官方暗调下清晰可见；
        # 摧毁链 = D_mediumWalldam 官方毁坏网格）。结构钉 = 摧毁前后批顶点数变化
        # （dmg mesh 换装的直接证据）。
        target = next(
            obj for obj in service.objects.values() if obj.object_class == 1 and obj.appearance == "d_mediumwall"
        )

        def _batch_verts() -> int:
            assert game.renderer._decor_build is not None
            batch = next(b for b in game.renderer._decor_build.batches if b.appearance == "d_mediumwall")
            return len(batch.positions)

        # 相机对焦目标墙（tile 中心粒度 = BattleObject 位；alt 缺省——低空钻地形）
        game.camera.x = target.x - game.screen.get_width() / 2
        game.camera.y = target.y - game.screen.get_height() / 2
        for _ in range(3):
            _frame(game)
        assert isinstance(game.renderer, Renderer3D)
        verts_before = _batch_verts()
        normal_frame = _readback(game.renderer)
        assert save_screenshot(normal_frame, "t510_building_normal.png").exists()
        # 摧毁前结构：对象在装饰批 + 签名空
        assert game.renderer._destroyed_sig == frozenset()
        # 弹丸落点波及（确定性构造：impact = 对象位；will_hit=False 散布弹同口径）
        service.projectiles.append(
            Projectile(
                attacker_id="px-01",
                target_id="ex-01",
                x=target.x - 200,
                y=target.y,
                impact_x=target.x,
                impact_y=target.y,
                damage=25.0,
                will_hit=False,
                speed_px_s=4800.0,
            )
        )
        destroyed_frames = 0
        for _ in range(60):
            _frame(game)
            if target.destroyed:
                destroyed_frames += 1
                break
        assert destroyed_frames >= 1, "弹丸落点未触发对象摧毁（全链断）"
        assert game.renderer._destroyed_sig == frozenset({target.index})
        _frame(game)  # 摧毁签名 → 装饰重建帧
        verts_after = _batch_verts()
        destroyed_frame = _readback(game.renderer)
        assert save_screenshot(destroyed_frame, "t510_building_damaged.png").exists()
        # 官方 genDmgShape 换装语义：实例不消失（instance_count 恒定）+ mesh 已换
        # （dmg mesh 顶点数 ≠ 正常 mesh）+ 中心区像素分布变化（毁坏形态遮蔽差异）
        assert game.renderer._decor_build is not None
        assert game.renderer._decor_build.instance_count == 391
        assert verts_after != verts_before, "摧毁后批顶点数未变（dmg mesh 未换装）"

        def _center_rgb(surface: pygame.Surface) -> tuple[float, float, float]:
            arr = np.asarray(
                [surface.get_at((x, y))[:3] for x in range(600, 680, 8) for y in range(320, 400, 8)],
                dtype=float,
            )
            return tuple(float(v) for v in arr.mean(axis=0))

        normal_rgb = _center_rgb(normal_frame)
        damaged_rgb = _center_rgb(destroyed_frame)
        drift = sum(abs(a - b) for a, b in zip(normal_rgb, damaged_rgb, strict=True))
        assert drift > 4.0, f"中心区像素无毁坏差异（ΔRGB={drift:.2f}）"

    def test_object_destroy_hook_event(self, m04_game: main_module.Game) -> None:
        """combat_hook object_destroyed 事件（渲染层订阅方先例：battle_service 咽喉）。"""
        game = m04_game
        service = game.service
        obj = next(iter(service.objects.values()))
        events: list[tuple[str, dict]] = []
        service.combat_hook = lambda kind, payload: events.append((kind, payload))
        service.projectiles.append(
            Projectile(
                attacker_id="px-01",
                target_id="ex-01",
                x=obj.x - 200,
                y=obj.y,
                impact_x=obj.x,
                impact_y=obj.y,
                damage=25.0,
                will_hit=False,
                speed_px_s=4800.0,
            )
        )
        for _ in range(60):
            _frame(game)
            if obj.destroyed:
                break
        assert obj.destroyed is True
        kinds = [kind for kind, _payload in events]
        assert "object_destroyed" in kinds
