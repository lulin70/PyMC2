"""T-C1 官方倒地动画单测（MC2_ASSET_COLLECTION_PLAN §3 T-C1）：FallForward 帧
进度选帧（端点精确映射）、缺失回退程序化倾倒（恒等）、预热落位。

真 .ase 零入库：合成 fixture 走 helpers.ase_fixture（CONTROL 轨迹与 Fall 文件
同构，PoC 实证 bake 8 相位）；真资产用例 skipif 无包根（CI 跳过）。"""

from __future__ import annotations

from pathlib import Path

import pytest

from helpers.ase_fixture import write_arrow_ase, write_arrow_texture, write_walk_ase
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root

_SIZE = 64
_WALK_PHASE_COUNT = 8
_HEADING_STEPS = 16
_REAL_ROOT = default_pack_root()


def _pack_with_madcat_fall(tmp_path: Path) -> MC2AssetPack:
    """合成 mini 资产根：MadCat.ase（静态）+ MadcatWalk.ase + MadcatFallForward.ase。"""
    root = tmp_path / "tc1"
    write_arrow_ase(root / "Data" / "TGL" / "MadCat.ase")
    write_walk_ase(root / "Data" / "TGL" / "MadcatWalk.ase")
    write_walk_ase(root / "Data" / "TGL" / "MadcatFallForward.ase")  # CONTROL 轨迹同构
    write_arrow_texture(root / "Data" / "TGL" / "128" / "MadcatRGB.tga")
    return MC2AssetPack.load(root)


class TestFallSprite:
    """scaled_mech_fall_sprite：进度端点选帧 + 缺失回退恒等。"""

    def test_fall_progress_endpoints_hit(self, tmp_path: Path) -> None:
        pack = _pack_with_madcat_fall(tmp_path)
        start = pack.scaled_mech_fall_sprite("px-01", 0, 0.0, _SIZE)
        mid = pack.scaled_mech_fall_sprite("px-01", 0, 0.5, _SIZE)
        end = pack.scaled_mech_fall_sprite("px-01", 0, 1.0, _SIZE)
        assert start is not None and mid is not None and end is not None
        assert start.get_size() == (_SIZE, _SIZE)
        assert len(pack._ase_gesture_phase_set("madcatfallforward", "fallforward") or ()) == _WALK_PHASE_COUNT

    def test_fall_progress_out_of_range_none(self, tmp_path: Path) -> None:
        pack = _pack_with_madcat_fall(tmp_path)
        assert pack.scaled_mech_fall_sprite("px-01", 0, -0.1, _SIZE) is None
        assert pack.scaled_mech_fall_sprite("px-01", 0, 1.1, _SIZE) is None

    def test_fall_missing_fallback_none(self, tmp_path: Path) -> None:
        """无 FallForward 文件 → None（渲染层回退程序化倾倒，W9 现行为恒等）。"""
        root = tmp_path / "nofall"
        write_arrow_ase(root / "Data" / "TGL" / "MadCat.ase")
        write_arrow_texture(root / "Data" / "TGL" / "128" / "MadcatRGB.tga")
        pack = MC2AssetPack.load(root)
        assert pack is not None
        assert pack.scaled_mech_fall_sprite("px-01", 0, 0.5, _SIZE) is None

    def test_preload_warms_fall_stem(self, tmp_path: Path) -> None:
        pack = _pack_with_madcat_fall(tmp_path)
        pack.preload_mech_frames(["px-01"], _SIZE)
        assert "madcatfallforward" in pack._gesture_stems_baked


@pytest.mark.skipif(
    _REAL_ROOT is None or not (_REAL_ROOT / "Data" / "TGL").is_dir(),
    reason="无真实 MC2 资产环境（CI 跳过）",
)
class TestRealFallAsset:
    """真资产 Fall 帧链：8 相位 × 16 朝向全量（PoC 实证同构）。"""

    def test_madcat_fall_full_matrix(self) -> None:
        assert _REAL_ROOT is not None
        pack = MC2AssetPack.load(_REAL_ROOT)
        phases = pack._ase_gesture_phase_set("madcatfallforward", "fallforward")
        assert phases is not None, "MadcatFallForward.ase bake 未命中"
        assert len(phases) == _WALK_PHASE_COUNT
        for i, frames in enumerate(phases):
            assert len(frames) == _HEADING_STEPS, f"相位 {i} 朝向数 {len(frames)} != 16"
            assert all(f is not None for f in frames), f"相位 {i} 含缺桶"

    def test_fall_progress_endpoints_real(self) -> None:
        assert _REAL_ROOT is not None
        pack = MC2AssetPack.load(_REAL_ROOT)
        for progress in (0.0, 0.25, 0.5, 0.75, 1.0):
            frame = pack.scaled_mech_fall_sprite("px-01", 0, progress, _SIZE)
            assert frame is not None and frame.get_size() == (_SIZE, _SIZE)
