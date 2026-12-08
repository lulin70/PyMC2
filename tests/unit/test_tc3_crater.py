"""T-C3 官方烧灼 overlay 单测（MC2_ASSET_COLLECTION_PLAN §3 T-C3）：crater_overlay
池加载 + seed 确定性选帧 + 缺失回退 None（渐变恒等口径）。真贴图零入库——合成
RGBA tga 走 PIL（Scorch 官方格式同构：RGBA 64×64 半透明烟熏）。"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from pymc2.infrastructure.mc2_assets import MC2AssetPack


def _pack_with_scorch(tmp_path: Path, count: int = 3) -> MC2AssetPack:
    """合成 mini 资产根：Data/Textures/64Overlays/Scorch000N.tga（RGBA 64×64 烟熏）。"""
    root = tmp_path / "tc3"
    overlay_dir = root / "Data" / "Textures" / "64Overlays"
    overlay_dir.mkdir(parents=True)
    for i in range(count):
        img = Image.new("RGBA", (64, 64), (27, 25, 24, 60 + i * 10))
        img.save(overlay_dir / f"Scorch000{i}.tga")
    return MC2AssetPack.load(root)


class TestCraterOverlay:
    """crater_overlay：池确定性选帧 + 缩放 + 缺失回退。"""

    def test_deterministic_pick_and_scale(self, tmp_path: Path) -> None:
        pack = _pack_with_scorch(tmp_path)
        first = pack.crater_overlay(12345, 32)
        again = pack.crater_overlay(12345, 32)
        assert first is not None and first is again  # 同 seed 同面（缓存）
        assert first.get_size() == (32, 32)
        picks = {pack.crater_overlay(seed, 32) for seed in range(12)}
        assert len(picks) > 1  # seed 空间覆盖池多帧（确定性非退化单选）

    def test_missing_pool_none(self, tmp_path: Path) -> None:
        root = tmp_path / "noscorch"
        (root / "Data" / "TGL" / "128").mkdir(parents=True)
        (root / "Data" / "Textures").mkdir(parents=True)
        Image.new("RGBA", (32, 32), (10, 20, 30, 255)).save(root / "Data" / "TGL" / "128" / "Misc.tga")
        pack = MC2AssetPack.load(root)
        assert pack is not None
        assert pack.crater_overlay(1, 32) is None

    def test_corrupt_file_skipped(self, tmp_path: Path) -> None:
        """坏文件跳过不炸（优雅降级口径）：坏 tga + 好文件 → 池仍可用。"""
        root = tmp_path / "mixed"
        overlay_dir = root / "Data" / "Textures" / "64Overlays"
        overlay_dir.mkdir(parents=True)
        (overlay_dir / "Scorch0000.tga").write_bytes(b"not-a-tga")
        Image.new("RGBA", (64, 64), (27, 25, 24, 60)).save(overlay_dir / "Scorch0001.tga")
        pack = MC2AssetPack.load(root)
        assert pack is not None
        surface = pack.crater_overlay(0, 32)
        assert surface is not None and surface.get_size() == (32, 32)
