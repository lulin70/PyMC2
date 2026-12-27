"""T-C2 预热单测（docs/TC2_WIRING_PLAN_20261207 §4）：preload_mech_frames 战前
官方帧预热——首帧零卡顿（缓存命中 <5ms）、资产缺失零副作用、全桶完整性（FR-3）。

真 .ase 零入库：合成 fixture 走 helpers.ase_fixture（W9 M5 先例）；真资产用例
skipif 无包根（CI 无 ~/.pymc2/mc2-assets → 跳过，本地全量取证）。私有探针
_ase_walk_phase_set 沿 test_tb 私有常量先例（I4）。"""

from __future__ import annotations

import time
from pathlib import Path

import pygame
import pytest

from helpers.ase_fixture import write_arrow_ase, write_arrow_texture, write_static_card, write_walk_ase
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.presentation.renderer import MECH_SPRITE_PX, Renderer

_SIZE = 64
_REAL_ROOT = default_pack_root()
_WALK_PHASE_COUNT = 8
_HEADING_STEPS = 16


def _pack_with_madcat(tmp_path: Path) -> MC2AssetPack:
    """合成 mini 资产根（箭头 ase + walk 轨迹 + 贴图）：Madcat 族命中链可复现。"""
    root = tmp_path / "tc2"
    write_arrow_ase(root / "Data" / "TGL" / "MadCat.ase")
    write_walk_ase(root / "Data" / "TGL" / "MadcatWalk.ase")
    write_arrow_texture(root / "Data" / "TGL" / "128" / "MadcatRGB.tga")
    return MC2AssetPack.load(root)


@pytest.fixture()
def screen() -> pytest.Iterator[pygame.Surface]:
    pygame.init()
    try:
        yield pygame.display.set_mode((640, 480))
    finally:
        pygame.quit()


class TestPreloadMechFrames:
    """preload_mech_frames：预热 → 帧循环全缓存命中；缺失环境零副作用。"""

    def test_preload_warms_cache_first_call_fast(self, tmp_path: Path) -> None:
        """FR-1：预热后首调用 ≤5ms（未预热首 bake ~200ms，≫33ms 帧预算）。"""
        pack = _pack_with_madcat(tmp_path)
        pack.preload_mech_frames(["px-04"], _SIZE)  # id 语义：hire 编号剥尾回退 px→madcat
        t0 = time.perf_counter()
        walk = pack.scaled_mech_walk_sprite("px-04", 0, 0, _SIZE)
        heading = pack.scaled_mech_heading_sprite("px-04", 0, _SIZE)
        dt_ms = (time.perf_counter() - t0) * 1000
        assert walk is not None and heading is not None
        assert walk.get_size() == (_SIZE, _SIZE) and heading.get_size() == (_SIZE, _SIZE)
        assert dt_ms < 5

    def test_preload_full_phase_heading_matrix_hit(self, tmp_path: Path) -> None:
        """预热一次 bake 全量（16 桶 × 8 相位）→ 全矩阵查询恒非 None（无缺桶回退）。"""
        pack = _pack_with_madcat(tmp_path)
        pack.preload_mech_frames(["px-04"], _SIZE)
        for phase in range(_WALK_PHASE_COUNT):
            for heading in range(_HEADING_STEPS):
                assert pack.scaled_mech_walk_sprite("px-04", heading, phase, _SIZE) is not None

    def test_preload_missing_assets_noop(self, tmp_path: Path) -> None:
        """资产缺失环境（有 tga 无 ase）：预热不抛错，帧查询恒 None（程序化回退路径输出不变）。"""
        root = tmp_path / "empty"
        write_static_card(root / "Data" / "TGL" / "128" / "Misc.tga")  # 零命中 → load 返回 None，需 1 命中
        pack = MC2AssetPack.load(root)
        assert pack is not None
        pack.preload_mech_frames(["madcat"], _SIZE)
        assert pack.scaled_mech_walk_sprite("madcat", 0, 0, _SIZE) is None
        assert pack.scaled_mech_heading_sprite("madcat", 0, _SIZE) is None


class TestRendererPreloadDelegate:
    """Renderer.preload_mech_frames：有包委托预热 / 无包零操作。"""

    def test_noop_without_pack(self, screen: pygame.Surface) -> None:
        renderer = Renderer(screen)
        renderer.preload_mech_frames(["px-01"])  # 无资产包：不抛错零操作
        assert renderer._assets is None

    def test_delegates_to_pack(self, screen: pygame.Surface, tmp_path: Path) -> None:
        renderer = Renderer(screen, asset_pack=_pack_with_madcat(tmp_path))
        renderer.preload_mech_frames(
            ["px-04"],
        )
        assert renderer._assets is not None
        assert renderer._assets.scaled_mech_heading_sprite("px-04", 0, MECH_SPRITE_PX) is not None


@pytest.mark.skipif(
    _REAL_ROOT is None or not (_REAL_ROOT / "Data" / "TGL").is_dir(),
    reason="无真实 MC2 资产环境（CI 跳过）",
)
class TestRealAssetBucketIntegrity:
    """FR-3：真实资产 3 白名单 stem 全桶完整性（8 相位 × 16 朝向无缺桶）。"""

    def test_whitelist_stems_full_matrix(self) -> None:
        assert _REAL_ROOT is not None
        pack = MC2AssetPack.load(_REAL_ROOT)
        for stem in ("madcat", "thor", "urbanmech"):
            phases = pack._ase_walk_phase_set(stem + "walk")
            assert phases is not None, f"{stem} walk bake 未命中"
            assert len(phases) == _WALK_PHASE_COUNT, f"{stem} 相位数 {len(phases)} != 8"
            for i, frames in enumerate(phases):
                assert len(frames) == _HEADING_STEPS, f"{stem} 相位 {i} 朝向数 {len(frames)} != 16"
                assert all(f is not None for f in frames), f"{stem} 相位 {i} 含缺桶"
