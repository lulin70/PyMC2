"""波3 官方弹色单测：武器 .fit [BoltProjectileData] 四段色解析
（weaponbolt.cpp:224-238 读取 + :304-306 bgrTorgb 官方 BGR→RGB + :156-162
MidEdge/Middle 缺省 0x00ffffff）+ pack.weapon_bolt_colors 映射缓存。

合成 fixture（FITini 文本现场生成）零官方资产入库；真资产定向测试 skipif
门控（CI 无资产跳过）。"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from pymc2.infrastructure.mc2_assets import MC2AssetPack


def _write_weapon_fit(
    root: Path,
    stem: str,
    *,
    front: int = 65535,
    mid_edge: int | None = None,
    middle: int | None = None,
    back: int = 44718,
    edge_a: int = 200,
    bolt_a: int = 255,
    omit: tuple[str, ...] = (),
) -> None:
    """合成武器 fit（ac10.fit [BoltProjectileData] 直源同构）。"""
    obj = root / "Data" / "Objects"
    obj.mkdir(parents=True, exist_ok=True)
    fields = {
        "FrontRGB": front,
        "MidEdgeRGB": mid_edge,
        "MiddleRGB": middle,
        "BackRGB": back,
        "EdgeAlpha": edge_a,
        "BoltAlpha": bolt_a,
    }
    lines = ["FITini", "[ObjectClass]", "l ObjectTypeNum=24", "", "[BoltProjectileData]"]
    for key, value in fields.items():
        if key in omit:
            continue
        prefix = "ul" if "RGB" in key else "uc"
        lines.append(f"{prefix} {key}={value if value is not None else ''}")
    lines.append("FITend")
    (obj / f"{stem}.fit").write_text("\n".join(lines), encoding="ascii")


def _pack(root: Path) -> MC2AssetPack:
    return MC2AssetPack(root, sprites={})


class TestWeaponBoltColors:
    """pack.weapon_bolt_colors：四段色解析 + 缺省链 + 缓存 + 回退。"""

    def test_bgr_to_rgb_and_defaults(self, tmp_path: Path) -> None:
        """BGR→RGB（bgrTorgb 语义）+ MidEdge/Middle 缺省 0x00ffffff 白。"""
        _write_weapon_fit(tmp_path, "ac10")  # Front 65535=0x00FFFF BGR → RGB(0xFF,0xFF,0x00) 黄
        colors = _pack(tmp_path).weapon_bolt_colors("ac")
        assert colors is not None
        assert colors.front == (255, 255, 0)  # BGR 0x00FFFF → RGB 黄（ac10 实证）
        assert colors.back == (174, 174, 0)  # 44718=0xAEAE → RGB(0xAE,0xAE,0x00) 暗黄
        assert colors.mid_edge == (255, 255, 255)  # 缺省链（weaponbolt.cpp:158-162）
        assert colors.middle == (255, 255, 255)
        assert colors.edge_alpha == 200 and colors.bolt_alpha == 255

    def test_explicit_mid_and_alphas(self, tmp_path: Path) -> None:
        """MidEdge/Middle/双 Alpha 非缺省直读（ac5 全字段实证口径）。"""
        _write_weapon_fit(tmp_path, "ac10", front=8454143, mid_edge=12582911, middle=8454143, edge_a=128, bolt_a=200)
        colors = _pack(tmp_path).weapon_bolt_colors("autocannon")
        assert colors is not None
        assert colors.front == (255, 255, 128)  # 8454143=0x80FFFF BGR → (0xFF,0xFF,0x80)
        assert colors.edge_alpha == 128 and colors.bolt_alpha == 200

    def test_cache_and_no_mapping(self, tmp_path: Path) -> None:
        """identity 缓存 + 无映射武器（ppc——激光系调色板挂起）→ None。"""
        _write_weapon_fit(tmp_path, "gauss", front=8421504)
        pack = _pack(tmp_path)
        first = pack.weapon_bolt_colors("gauss")
        assert first is not None
        assert first is pack.weapon_bolt_colors("gauss")
        assert pack.weapon_bolt_colors("ppc") is None  # 激光系挂起（不虚构映射）
        assert pack.weapon_bolt_colors("mlaser") is None
        assert pack.weapon_bolt_colors("ppc") is pack.weapon_bolt_colors("ppc")  # None 负缓存

    def test_missing_file_or_fatal_fields(self, tmp_path: Path) -> None:
        """缺件/缺 Front（官方 Fatal 面 weaponbolt.cpp:226）→ None 回退。"""
        pack = _pack(tmp_path)
        assert pack.weapon_bolt_colors("lrm") is None  # 映射在但件缺
        _write_weapon_fit(tmp_path, "lrm", omit=("FrontRGB",))
        assert pack.weapon_bolt_colors("lrm") is None
        _write_weapon_fit(tmp_path, "srm", omit=("BackRGB",))
        assert pack.weapon_bolt_colors("srm") is None  # Back 同 Fatal 面（:238）

    def test_upper_case_fit_file(self, tmp_path: Path) -> None:
        """大小写宽容（Data/Objects 混合大小写实证——LASER.FIT）：缺省名扫描命中。"""
        obj = tmp_path / "Data" / "Objects"
        obj.mkdir(parents=True, exist_ok=True)
        (obj / "SWARM.FIT").write_text(
            "FITini\n[BoltProjectileData]\nul FrontRGB=255\nul BackRGB=255\nFITend", encoding="ascii"
        )
        colors = _pack(tmp_path).weapon_bolt_colors("swarm")
        assert colors is None  # swarm 不在映射表——映射面外零虚构
        colors2 = _pack(tmp_path)._parse_bolt_colors("SWARM")  # noqa: SLF001
        assert colors2 is not None and colors2.front == (255, 0, 0)  # BGR 255 → RGB 红（大小写扫描）


class TestRealBoltColors:
    """真资产定向（skipif 门控）：官方弹色真值钉死。"""

    _ROOT = os.path.expanduser("~/.pymc2/mc2-assets")

    def test_official_color_values(self) -> None:
        if not Path(self._ROOT).is_dir():
            pytest.skip("无真实 MC2 资产环境")
        pack = MC2AssetPack.load(self._ROOT)
        assert pack is not None
        ac10 = pack.weapon_bolt_colors("ac")
        assert ac10 is not None
        assert ac10.front == (255, 255, 0)  # ac10.fit FrontRGB=65535 BGR → 黄
        assert ac10.edge_alpha == 200
        lrm = pack.weapon_bolt_colors("lrm")
        assert lrm is not None
        assert lrm.front == (0x5C, 0x62, 0x63)  # 灰弹头（lrm.fit 实证）
        assert lrm.back == (0xF4, 0x50, 0x00)  # 红橙尾焰
        gauss = pack.weapon_bolt_colors("gauss")
        assert gauss is not None
        assert gauss.front == (0x00, 0x80, 0x80)  # 青系（gauss.fit 实证）
