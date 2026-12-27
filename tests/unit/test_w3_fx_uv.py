"""W3 特效贴图 UV 直源钉测（P1-W3，GAP_CLOSURE_PLAN A1 收尾波）：

mc2.fx Card/CardCloud/Tube UV 字段捕获（Card.cpp:388-416 直源：UOffset/VOffset/
USize/VSize 窗口 + animated 网格帧 + index 选格）+ _particle 子窗口渲染 +
官方拖尾直源（TRAIL_EFFECT_BY_WTYPE → Tube/Card 子特效 → 贴图拖尾粒）。
合成库 builder 复用 test_mc2_fx 流原语（字节布局同构）。
"""

from __future__ import annotations

import struct
from collections.abc import Iterator

import pygame
import pytest
from test_mc2_fx import (
    _complex_curve,
    _composite,
    _const,
    _effect_base,
    _library,
    _linear,
    _particle_body,
    _seeded,
    _spinning_tail,
    _spline,
)

from pymc2.domain.entities.mech import WeaponType
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.infrastructure.mc2_fx import parse_fx_library
from pymc2.presentation import particles as particles_mod
from pymc2.presentation.particles import FXDirector

_REAL_ROOT = default_pack_root()


def _card_cloud_uv(
    name: str,
    tex: str,
    uv_offset: tuple[float, float],
    uv_size: tuple[float, float],
    *,
    animated: bool = False,
    p_scale: float = 6.0,
    half_height: float = 1.0,
    speed: float = 80.0,
    alpha_mode: int = 1,
) -> bytes:
    """CardCloud 变体：pIndex + U/V Offset/Size 常量曲线 + animated（mc2_fx
    _cardcloud_fields 消费序同构——4 f32 + 1 byte）。"""
    return (
        struct.pack("<I", 1318)
        + _effect_base(name, [], 1.2, tex=tex, alpha_mode=alpha_mode)
        + _particle_body(8, speed, (1.0, 1.0, 1.0, 1.0))
        + _spinning_tail(p_scale)
        + _seeded(_complex_curve([half_height]), _complex_curve([0.0]))  # halfHeight
        + _seeded(_complex_curve([1.0]), _complex_curve([0.0]))  # aspectRatio
        + _seeded(_complex_curve([0.0]), _spline())  # pIndex
        + _const(uv_offset[0])
        + _const(uv_offset[1])
        + _const(uv_size[0])
        + _const(uv_size[1])
        + (b"\1" if animated else b"\0")
    )


def _tube(
    name: str,
    tex: str,
    p_scale: float,
    life: float,
    uv_offset: tuple[float, float],
    uv_size: tuple[float, float],
    alpha_mode: int = 1,
) -> bytes:
    """Tube 1324（mc2_fx._tube_fields 消费序同构）：pLifeSpan + pScale + RGBA +
    pU/VOffset + pU/VSize（seeded）+ maxProfileCount/profileType/insideOut。"""
    out = struct.pack("<I", 1324) + _effect_base(name, [], 1.2, tex=tex, alpha_mode=alpha_mode)
    out += _const(30.0)  # profilesPerSecond
    out += _const(life)  # pLifeSpan
    out += _linear(0.0) * 3  # emitterSizeXYZ
    out += _const(0.0)  # minimumDeviation
    out += _complex_curve([0.0])  # maximumDeviation
    out += _seeded(_complex_curve([0.0]), _spline())  # pDisplacement
    out += _seeded(_complex_curve([p_scale]), _spline())  # pScale
    for channel in (1.0, 1.0, 1.0, 1.0):
        out += _seeded(_complex_curve([channel]), _linear(0.0))  # RGBA
    out += _seeded(_complex_curve([uv_offset[0]]), _spline())  # pUOffset
    out += _seeded(_complex_curve([uv_offset[1]]), _spline())  # pVOffset
    out += _seeded(_spline(uv_size[0]), _spline())  # pUSize
    out += _seeded(_spline(uv_size[1]), _spline())  # pVSize
    out += struct.pack("<ii", 20, 0)  # maxProfileCount + profileType
    out += b"\0"  # insideOut
    return out


class _FakeProjectile:
    def __init__(self, wtype: WeaponType) -> None:
        self.x = 100.0
        self.y = 100.0
        self.impact_x = 200.0  # 弹着点（W3 拖尾后方偏移消费）
        self.impact_y = 100.0
        self.wtype = wtype


class _FakeService:
    def __init__(self, projectiles: list[_FakeProjectile]) -> None:
        self.projectiles = projectiles
        self.mechs: dict[str, object] = {}


@pytest.fixture()
def screen() -> Iterator[pygame.Surface]:
    pygame.init()
    try:
        yield pygame.display.set_mode((640, 480))
    finally:
        pygame.quit()


class TestParserUvCapture:
    """解析器 UV 字段捕获（合成库 roundtrip）。"""

    def test_card_uv_fields(self) -> None:
        lib = parse_fx_library(_library([_card_cloud_uv("Glow", "FX01", (0.25, 0.0), (0.5, 0.5), animated=True)]))
        spec = lib.get("Glow")
        assert spec.uv_offset == pytest.approx((0.25, 0.0))
        assert spec.uv_size == pytest.approx((0.5, 0.5))
        assert spec.uv_animated is True
        assert spec.uv_index_mean == pytest.approx(0.0)

    def test_tube_life_and_scale(self) -> None:
        lib = parse_fx_library(_library([_tube("Core", "FX_PPC", 2.5, 0.4, (0.0, 0.0), (1.0, 1.0))]))
        spec = lib.get("Core")
        assert spec.class_name == "Tube"
        assert spec.p_scale_mean == pytest.approx(2.5)
        assert spec.ring_life_mean == pytest.approx(0.4)
        assert spec.uv_size == pytest.approx((1.0, 1.0))

    def test_uv_rect_rejects_out_of_domain(self) -> None:
        """Tube 滚动语义（实证 PPC Core offset (0,1)/Rings size (2,1)）→ 静态窗口
        非法 → None（整幅渲染，subsurface 越界防线）。"""
        lib = parse_fx_library(_library([_tube("Scroll", "FX_S", 1.0, 0.3, (0.0, 1.0), (1.0, 1.0))]))
        spec = lib.get("Scroll")
        assert particles_mod._uv_rect(spec) is None  # noqa: SLF001 - 模块级助手钉测
        lib2 = parse_fx_library(_library([_tube("Wide", "FX_W", 1.0, 0.3, (0.0, 0.0), (2.0, 1.0))]))
        assert particles_mod._uv_rect(lib2.get("Wide")) is None  # noqa: SLF001


@pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")
class TestRealPackUv:
    """真库 UV 直源取证（S1 实测值钉测——官方数值防漂移）。"""

    @staticmethod
    def _lib() -> object:
        return parse_fx_library((_REAL_ROOT / "Data" / "Effects" / "mc2.fx").read_bytes())

    def test_sparks_uv_window(self) -> None:
        sparks = self._lib().get("Sparks")  # type: ignore[attr-defined]
        assert sparks.uv_offset == pytest.approx((0.0, 0.5))
        assert sparks.uv_size == pytest.approx((0.25, 0.5))
        assert sparks.uv_animated is False

    def test_rings_tube_calibration(self) -> None:
        rings = self._lib().get("Rings")  # type: ignore[attr-defined]
        assert rings.class_name == "Tube"
        assert rings.texture_name == "FX_ring"
        assert rings.p_scale_mean == pytest.approx(3.66846, abs=0.001)
        assert rings.ring_life_mean == pytest.approx(1.2, abs=0.01)

    def test_ppc_core_scroll_semantics_rejected(self) -> None:
        core = next(
            child
            for child in self._lib().children(self._lib().get("PPC_Trail"))  # type: ignore[attr-defined]
            if child.name == "Core"
        )
        assert core.texture_name == "FX_PPC"
        assert core.uv_offset == pytest.approx((0.0, 1.0))  # 沿程滚动（静态窗口非法）
        assert particles_mod._uv_rect(core) is None  # noqa: SLF001


class TestUvWindowRendering:
    """_particle UV 子窗口渲染：登记表命中 → subsurface 取窗（四角 uv 窗口的
    pygame 等价实现——官方 Card.cpp:418-425 四角 uv 口径）。"""

    @staticmethod
    def _half_texture() -> pygame.Surface:
        surf = pygame.Surface((16, 16), pygame.SRCALPHA)
        surf.fill((255, 0, 0))  # 左半红
        surf.fill((0, 0, 255), (8, 0, 8, 16))  # 右半蓝
        return surf

    def test_uv_window_samples_left_half(self, screen: pygame.Surface) -> None:
        fx = FXDirector(seed=7)
        specs = [_composite("Generic_Hit", [1]), _card_cloud_uv("Glow", "FX01", (0.0, 0.0), (0.5, 1.0))]
        fx.set_fx_library(
            parse_fx_library(_library(specs)),
            texture_source=lambda name: self._half_texture(),
        )
        fx.on_event(
            "impact",
            {"will_hit": True, "impact_x": 100.0, "impact_y": 100.0, "damage": 5, "location": None, "wtype": "ENERGY"},
        )
        assert "FX01" in fx._tex_uv  # noqa: SLF001 - UV 注册表状态钉测
        assert fx._tex_uv["FX01"] == pytest.approx((0.0, 0.0, 0.5, 1.0))  # noqa: SLF001
        cache: dict = {}
        surface, _half = fx._particle(("explosion", 12.0, 1.0, None, "FX01", True), cache)
        assert ("texadd#FX01@uv", 12, 8) in cache  # UV 档独立键
        pixel = surface.get_at((6, 6))  # 中心 = 子窗口（左半）缩放
        assert pixel.r > 200 and pixel.b < 60  # 红窗而非整幅混色

    def test_unregistered_tex_renders_full(self, screen: pygame.Surface) -> None:
        fx = FXDirector(seed=7)
        fx.set_fx_library(
            parse_fx_library(_library([_card_cloud_uv("Glow", "FX01", (0.0, 0.0), (0.5, 1.0))])),
            texture_source=lambda name: self._half_texture(),
        )
        cache: dict = {}
        # 未走 _burst_params（无登记）→ 整幅渲染：中心 = 红+蓝 mix
        surface, _half = fx._particle(("explosion", 12.0, 1.0, None, "FX01", True), cache)
        pixel = surface.get_at((6, 6))
        assert pixel.b > 60  # 右半蓝色混入（整幅口径）


class TestOfficialTrail:
    """W3 官方拖尾直源：wtype → Trail 复合特效 → UV 合法带纹理子特效。"""

    @staticmethod
    def _trail_library() -> bytes:
        return _library(
            [
                _composite("PPC_Trail", [1]),
                _tube("Core", "FX_PPC", 5.0, 0.4, (0.0, 1.0), (1.0, 1.0)),  # 滚动 UV → 不选
            ]
        )

    def test_trail_params_fallback_to_any_textured(self, screen: pygame.Surface) -> None:
        """PPC Trail 唯一带纹理子特效 UV 滚动 → 整幅回退（不空手）。W4 口径：
        _trail_params 收 Trail 特效名（wtype 级映射名由 _effect_name_for 解析）。"""
        fx = FXDirector(seed=7)
        fx.set_fx_library(parse_fx_library(self._trail_library()))
        params = fx._trail_params("PPC_Trail")  # noqa: SLF001 - memo 钉测
        assert params is not None
        tex, life, size, additive = params
        assert tex == "FX_PPC"
        assert life == pytest.approx(0.4)
        assert size == pytest.approx(6.0)  # 2×5.0×0.6
        assert additive is True

    def test_weapon_effects_override_trail(self, screen: pygame.Surface) -> None:
        """W4：Effects.csv 武器级名覆盖 wtype 级映射（gauss → gauss_trail）。"""
        fx = FXDirector(seed=7)
        fx.set_fx_library(parse_fx_library(self._trail_library()))
        fx.set_weapon_effects({"ppc": ("PPC_Trail", None, None, None)})
        trail_name = fx._effect_name_for("ppc", "trail", "FALLBACK")  # noqa: SLF001
        assert trail_name == "PPC_Trail"
        assert fx._trail_params(trail_name) is not None  # noqa: SLF001

    def test_weapon_effects_missing_row_falls_back(self, screen: pygame.Surface) -> None:
        fx = FXDirector(seed=7)
        fx.set_weapon_effects({"lrm": (None, None, None, None)})  # NONE 列 → 全 None
        assert fx._effect_name_for("lrm", "trail", "WTYPE_MAP") == "WTYPE_MAP"  # noqa: SLF001
        assert fx._effect_name_for("unknown", "hit", "WTYPE_MAP") == "WTYPE_MAP"  # noqa: SLF001

    def test_trail_spawns_textured_particles(self, screen: pygame.Surface) -> None:
        fx = FXDirector(seed=7)
        fx.set_fx_library(parse_fx_library(self._trail_library()))
        fx._trail_params("PPC_Trail")  # noqa: SLF001 - 预热 memo
        fx.update(_FakeService([_FakeProjectile(WeaponType.ENERGY)]), 0.05)
        trails = [index for index in range(fx.pool.count) if fx.pool.kind[index] == "trail"]
        assert len(trails) == 1
        assert fx.pool.tex[trails[0]] == "FX_PPC"
        assert fx.pool.additive[trails[0]] is True

    def test_no_library_falls_back_procedural(self, screen: pygame.Surface) -> None:
        fx = FXDirector(seed=7)
        fx.update(_FakeService([_FakeProjectile(WeaponType.ENERGY)]), 0.05)
        trails = [index for index in range(fx.pool.count) if fx.pool.kind[index] == "trail"]
        assert len(trails) == 1
        assert fx.pool.tex[trails[0]] is None  # 程序化分色粒（存量口径）
        assert fx.pool.color[trails[0]] == (90, 220, 255)

    def test_trail_memo_stable(self, screen: pygame.Surface) -> None:
        fx = FXDirector(seed=7)
        fx.set_fx_library(parse_fx_library(self._trail_library()))
        first = fx._trail_params("PPC_Trail")  # noqa: SLF001
        second = fx._trail_params("PPC_Trail")  # noqa: SLF001
        assert first is second  # memo 同对象（帧热路径零重算）


@pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")
class TestRealPackTrailMapping:
    """真库拖尾映射取证（S1 实测钉测）。"""

    def test_three_wtype_trails_textured(self) -> None:
        pack = MC2AssetPack.load(_REAL_ROOT)
        fx = FXDirector(seed=7)
        fx.set_fx_library(pack.fx_library)
        for wtype, name in particles_mod.TRAIL_EFFECT_BY_WTYPE.items():
            params = fx._trail_params(name)  # noqa: SLF001
            assert params is not None, wtype
            tex, _life, size, _additive = params
            assert tex in {"FX02", "FX03"}  # 实测：ENERGY/BALLISTIC→闪光/光斑窗
            assert particles_mod.FX_SIZE_MIN_PX <= size <= particles_mod.FX_SIZE_MAX_PX
        assert fx._trail_params("PPC_Trail")[0] == "FX02"  # noqa: SLF001 - Head 闪光窗
        assert fx._trail_params("AC_10_Trail")[0] == "FX03"  # noqa: SLF001 - lozenge 窗
