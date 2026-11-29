"""W5 行走动画渲染集成测试：移动/静止 × isometric/top 四象限 + 回归钉 + 脚影锚定（I1-I7）。

资产红线：真 .ase 零入库——walk/heading 帧全部来自 helpers.ase_fixture 合成场景。
I8（存档 roundtrip 零修改回归）由 W4 存量 test_save_game/test_save_service 全量通过即验，
不在此重复。
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pygame
import pytest

from helpers.ase_fixture import write_arrow_ase, write_arrow_texture, write_walk_ase
from pymc2.domain.entities.mech import Faction, Mech, Weapon
from pymc2.infrastructure.mc2_assets import MC2AssetPack
from pymc2.presentation.renderer import (
    WALK_PHASE_COUNT,
    WINDOW_HEIGHT_PX,
    WINDOW_WIDTH_PX,
    Renderer,
)
from pymc2.services.battle_service import BattleService

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
MECH_CENTER = (300, 300)


@pytest.fixture()
def screen() -> Iterator[pygame.Surface]:
    pygame.init()
    yield pygame.display.set_mode(SCREEN_SIZE)
    pygame.quit()


def make_walk_pack(tmp_path: Path) -> MC2AssetPack:
    """walk mini pack：TestMechWalk.ase（动画）+ MadCat.ase（静态帧）+ 配套纹理。"""
    root = tmp_path / "mc2-walk"
    write_walk_ase(root / "Data" / "TGL" / "MadcatWalk.ase")
    write_arrow_ase(root / "Data" / "TGL" / "MadCat.ase")
    write_arrow_texture(root / "Data" / "TGL" / "128" / "MadcatRGB.tga")
    pack = MC2AssetPack.load(root)
    assert pack is not None
    return pack


def make_static_only_pack(tmp_path: Path) -> MC2AssetPack:
    """仅静态 .ase（无 Walk 文件）：FR-5.1 回退链验证用。"""
    root = tmp_path / "mc2-static"
    write_arrow_ase(root / "Data" / "TGL" / "MadCat.ase")
    write_arrow_texture(root / "Data" / "TGL" / "128" / "MadcatRGB.tga")
    pack = MC2AssetPack.load(root)
    assert pack is not None
    return pack


def make_mech(*, moving: bool) -> Mech:
    mech = Mech("px-01", Faction.PLAYER, 300.0, 300.0, weapon=Weapon("ppc", 25, 420.0, 2.0))
    if moving:
        mech.move_to(500.0, 400.0)
    return mech


def render_screen(renderer: Renderer, service: BattleService) -> bytes:
    renderer.render(service, 0.0, 0.0)
    return pygame.image.tobytes(renderer.screen, "RGB")


class TestWalkRenderMatrix:
    """移动/静止 × isometric/top 四象限（I1-I4）。"""

    @staticmethod
    def make_service(mech: Mech) -> BattleService:
        service = BattleService()
        service.add_mech(mech)
        return service

    def test_i1_isometric_moving_uses_walk_frames(
        self, screen: pygame.Surface, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """isometric + 移动：_unit_sprite 返回 walk 帧，相位切换帧内容互异。"""
        service = self.make_service(make_mech(moving=True))
        renderer = Renderer(screen, asset_pack=make_walk_pack(tmp_path), projection="isometric")
        renderer.render(service, 0.0, 0.0)
        mech = service.mechs["px-01"]
        phase_a = renderer._unit_sprite(mech)
        assert phase_a is not None
        # fixture 采样组 [0,0,1,1,1,2,2,3]：相位 0=组 0，相位 2=组 1（可辨帧对）
        monkeypatch.setattr(renderer, "_walk_phase", lambda: 0)
        phase_b = renderer._unit_sprite(mech)
        monkeypatch.setattr(renderer, "_walk_phase", lambda: 2)
        phase_c = renderer._unit_sprite(mech)
        assert phase_b is not None and phase_c is not None
        assert pygame.image.tobytes(phase_b, "RGBA") != pygame.image.tobytes(phase_c, "RGBA")
        assert phase_a is not None

    def test_i2_isometric_static_byte_identical(self, screen: pygame.Surface, tmp_path: Path) -> None:
        """isometric + 静止：walk 资产在场但输出与无 Walk 文件包逐字节一致（FR-2.3/6.1 钉）。"""
        mech = make_mech(moving=False)
        with_walk = pygame.Surface(SCREEN_SIZE)
        Renderer(with_walk, asset_pack=make_walk_pack(tmp_path), projection="isometric").render(
            self.make_service(make_mech(moving=False)), 0.0, 0.0
        )
        without_walk = pygame.Surface(SCREEN_SIZE)
        Renderer(without_walk, asset_pack=make_static_only_pack(tmp_path), projection="isometric").render(
            self.make_service(make_mech(moving=False)), 0.0, 0.0
        )
        assert mech.move_target is None  # 静止前提自检
        assert pygame.image.tobytes(with_walk, "RGB") == pygame.image.tobytes(without_walk, "RGB")

    def test_i3_top_moving_uses_walk_frames(self, screen: pygame.Surface, tmp_path: Path) -> None:
        """top + 移动：walk 帧命中（默认投影分支，无投影旁路）。"""
        service = self.make_service(make_mech(moving=True))
        renderer = Renderer(screen, asset_pack=make_walk_pack(tmp_path))  # 缺省 top
        renderer.render(service, 0.0, 0.0)
        sprite = renderer._unit_sprite(service.mechs["px-01"])
        assert sprite is not None
        static_only = make_static_only_pack(tmp_path)
        heading = static_only.scaled_mech_heading_sprite("px-01", service.mechs["px-01"].heading, sprite.get_width())
        assert heading is not None
        # walk 帧来自动画 bake（相位变换后与静态朝向帧不同）
        assert pygame.image.tobytes(sprite, "RGBA") != pygame.image.tobytes(heading, "RGBA")

    def test_i4_top_static_byte_identical(self, screen: pygame.Surface, tmp_path: Path) -> None:
        """top + 静止：与无 Walk 文件包逐字节一致（FR-6.1 钉，top 分支）。"""
        with_walk = pygame.Surface(SCREEN_SIZE)
        Renderer(with_walk, asset_pack=make_walk_pack(tmp_path)).render(
            self.make_service(make_mech(moving=False)), 0.0, 0.0
        )
        without_walk = pygame.Surface(SCREEN_SIZE)
        Renderer(without_walk, asset_pack=make_static_only_pack(tmp_path)).render(
            self.make_service(make_mech(moving=False)), 0.0, 0.0
        )
        assert pygame.image.tobytes(with_walk, "RGB") == pygame.image.tobytes(without_walk, "RGB")


class TestWalkShadowAndFallback:
    """脚影锚定与回退链（I5-I7）。"""

    def test_i5_shadow_offset_constant_across_phases(
        self, screen: pygame.Surface, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """帧切换脚影无漂移：sprite 高度相位间恒定 → 锚点公式输出恒定（FR-4.2）。"""
        service = BattleService()
        service.add_mech(make_mech(moving=True))
        renderer = Renderer(screen, asset_pack=make_walk_pack(tmp_path))
        mech = service.mechs["px-01"]
        heights = set()
        for phase in range(WALK_PHASE_COUNT):
            monkeypatch.setattr(renderer, "_walk_phase", lambda phase=phase: phase)
            sprite = renderer._unit_sprite(mech)
            assert sprite is not None
            heights.add(sprite.get_height())
        assert len(heights) == 1  # 帧尺寸恒定 → (sx+off, sy+h//4+off) 恒定
        assert screen.get_size() == SCREEN_SIZE  # 渲染面自检

    def test_i6_no_walk_file_falls_back_to_heading(self, screen: pygame.Surface, tmp_path: Path) -> None:
        """无 Walk .ase：移动单位回退 heading 帧，输出与静止渲染同链（FR-5.1）。"""
        service = BattleService()
        service.add_mech(make_mech(moving=True))
        renderer = Renderer(screen, asset_pack=make_static_only_pack(tmp_path))
        renderer.render(service, 0.0, 0.0)
        mech = service.mechs["px-01"]
        sprite = renderer._unit_sprite(mech)
        heading = make_static_only_pack(tmp_path).scaled_mech_heading_sprite(
            "px-01", mech.heading, sprite.get_width() if sprite else 32
        )
        assert sprite is not None and heading is not None
        assert pygame.image.tobytes(sprite, "RGBA") == pygame.image.tobytes(heading, "RGBA")

    def test_i7_no_pack_procedural_unchanged(self, screen: pygame.Surface) -> None:
        """无资产包：移动单位走阵营色方块路径（FR-6.3），中心像素为阵营色。"""
        service = BattleService()
        service.add_mech(make_mech(moving=True))
        renderer = Renderer(screen)
        renderer.render(service, 0.0, 0.0)
        pixel = screen.get_at(MECH_CENTER)
        assert pixel[:3] == (70, 130, 230)  # PLAYER faction block
