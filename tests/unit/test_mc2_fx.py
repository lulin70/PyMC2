"""V4/A1 mc2.fx 直源解析 + FXDirector 直源消费单测（合成 mini 库 roundtrip + 真库 skipif）。

流格式参照 mc2_fx.py docstring 考证（EffectLibrary.cpp::Load 直源同构）；
FXDirector 消费口径见 presentation/particles.py V4/A1 常量区。"""

from __future__ import annotations

import struct
from collections.abc import Iterator

import pygame
import pytest

from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.infrastructure.mc2_fx import FxParseError, parse_fx_library
from pymc2.presentation.particles import (
    EXPLOSION_COUNT,
    FX_BURST_COUNT_CAP,
    FX_LIFE_CAP_S,
    FX_SIZE_MAX_PX,
    FX_SIZE_MIN_PX,
    FX_SIZE_SCALE_PX,
    FX_SPEED_CAP_PX,
    FX_SPEED_SCALE_PX,
    MISS_DUST_COUNT,
    FXDirector,
)

_REAL_ROOT = default_pack_root()


def _ms(name: str) -> bytes:
    return struct.pack("<I", len(name)) + name.encode("ascii") + b"\0"


def _const(value: float) -> bytes:
    return struct.pack("<f", value)


def _linear(value: float, slope: float = 0.0) -> bytes:
    return struct.pack("<2f", value, slope)


def _spline(value: float = 0.0) -> bytes:
    return struct.pack("<4f", value, 0.0, 0.0, 0.0)


def _complex_curve(values: list[float]) -> bytes:
    keys = b"".join(struct.pack("<3f", float(i), 0.0, v) for i, v in enumerate(values))
    return struct.pack("<I", len(values)) + keys


def _seeded(age: bytes, seed: bytes) -> bytes:
    return age + seed + b"\1"


def _effect_base(
    name: str, events: list[tuple[float, int]], life: float, tex: str | None = None, alpha_mode: int = 4
) -> bytes:
    out = _ms(name) + struct.pack("<I", len(events))
    for time, effect_id in events:
        out += struct.pack("<fII", time, 0, effect_id) + b"\0" * 48  # LinearMatrix4D entries[12]
    render_state = (alpha_mode << 14) | (1 if tex else 0)  # AlphaBit=14 + 纹理位（MLRState.hpp:73-75）
    return (
        out
        + _const(life)
        + _spline()
        + _spline()
        + b"#RLM"
        + struct.pack("<i", 9)
        + struct.pack("<6I", render_state, 0, 0, 0, 0, 0)  # renderState + 5×u32
        + (_ms(tex) + struct.pack("<I", 0) if tex else b"")  # MString 纹理名 + instance u32
    )


def _particle_body(max_count: int, speed: float, rgba: tuple[float, float, float, float], pps: float = 5.0) -> bytes:
    """PointCloud/SpinningCloud 共用粒子字段（1314 基类口径——1326 光照类不含）。"""
    out = _const(0.0)  # startingPopulation
    out += _complex_curve([pps])  # particlesPerSecond
    out += _linear(10.0) * 3  # emitterSizeXYZ
    out += _const(0.0) + _spline()  # min/maxDeviation
    out += _seeded(_complex_curve([speed]), _complex_curve([0.0]))  # startingSpeed
    out += _seeded(_complex_curve([0.5]), _spline())  # pLifeSpan
    for _ in range(3):
        out += _seeded(_const(0.0), _linear(0.0))  # pEtherVelocityXYZ
    for _ in range(3):
        out += _seeded(_spline(), _linear(0.0))  # pAccelerationXYZ
    out += _seeded(_complex_curve([0.0]), _complex_curve([0.0]))  # pDrag
    for channel in rgba:
        out += _seeded(_complex_curve([channel]), _linear(0.0))  # RGBA
    return out + struct.pack("<i", max_count)


def _point_cloud(
    name: str, max_count: int, speed: float, rgba: tuple[float, float, float, float], life: float = 1.2
) -> bytes:
    return struct.pack("<I", 1314) + _effect_base(name, [], life) + _particle_body(max_count, speed, rgba)


def _spinning_tail(p_scale: float) -> bytes:
    """Spinning 类粒子字段之后：pSpin + pScale + 4 bool（mc2_fx._spinning_reader 同构）。"""
    return (
        _seeded(_const(0.0), _linear(0.0))  # pSpin
        + _seeded(_complex_curve([p_scale]), _complex_curve([0.0]))  # pScale
        + b"\0" * 4  # randomStartingRotation/alignZUsingX/Y/alignYUsingVelocity
    )


def _card_tail(p_scale: float, half_height: float) -> bytes:
    """CardCloud 追加：halfHeight + aspectRatio + pIndex + 4 常量曲线 + animated。"""
    return (
        _spinning_tail(p_scale)
        + _seeded(_complex_curve([half_height]), _complex_curve([0.0]))  # halfHeight
        + _seeded(_complex_curve([1.0]), _complex_curve([0.0]))  # aspectRatio
        + _seeded(_complex_curve([0.0]), _spline())  # pIndex
        + _const(0.0) * 4  # U/V Offset/Size
        + b"\0"  # animated
    )


def _spinning_cloud(
    name: str,
    max_count: int,
    speed: float,
    rgba: tuple[float, float, float, float],
    p_scale: float,
    tex: str | None,
    alpha_mode: int = 4,
) -> bytes:
    return (
        struct.pack("<I", 1315)
        + _effect_base(name, [], 1.2, tex=tex, alpha_mode=alpha_mode)
        + _particle_body(max_count, speed, rgba)
        + _spinning_tail(p_scale)
    )


def _card_cloud(
    name: str,
    max_count: int,
    speed: float,
    rgba: tuple[float, float, float, float],
    p_scale: float,
    half_height: float,
    tex: str | None,
    alpha_mode: int = 4,
) -> bytes:
    return (
        struct.pack("<I", 1318)
        + _effect_base(name, [], 1.2, tex=tex, alpha_mode=alpha_mode)
        + _particle_body(max_count, speed, rgba)
        + _card_tail(p_scale, half_height)
    )


def _composite(name: str, child_ids: list[int], life: float = 10.0) -> bytes:
    return struct.pack("<I", 1312) + _effect_base(name, [(0.0, child_id) for child_id in child_ids], life)


def _library(specs: list[bytes]) -> bytes:
    return b"#XFG" + struct.pack("<ii", 17, len(specs)) + b"".join(specs)


class TestParseFxLibrary:
    def test_synthetic_roundtrip_and_first_win(self) -> None:
        """合成库 roundtrip：by_index 全量保序（重名不跳）、by_name 首命中
        （EffectLibrary::Find 线性搜索语义）、children 按索引引子特效、EOF 精确。"""
        data = _library(
            [
                _composite("Bang", [1, 2]),
                _point_cloud("Bang", 30, 100.0, (1.0, 0.5, 0.25, 1.0)),  # 重名——首命中保此复合体
                _point_cloud("Boom", 12, 200.0, (0.0, 0.0, 1.0, 1.0)),
            ]
        )
        lib = parse_fx_library(data)
        assert len(lib.by_index) == 3
        assert lib.get("Bang") is lib.by_index[0]  # 首命中 = 复合 Effect
        assert lib.get("Boom").max_particle_count == 12
        children = lib.children(lib.get("Bang"))
        assert [child.name for child in children] == ["Bang", "Boom"]  # 索引引用
        assert children[0].max_particle_count == 30  # Bang 点云（重名子特效）
        assert children[0].speed_mean == pytest.approx(100.0)
        assert children[0].color_rgba == pytest.approx((1.0, 0.5, 0.25, 1.0))
        assert children[1].max_particle_count == 12

    def test_bad_signature_and_truncated(self) -> None:
        """签名缺失/流截断 → FxParseError（调用方降级口径）。"""
        with pytest.raises(FxParseError):
            parse_fx_library(b"NOPE" + b"\0" * 32)
        data = _library([_point_cloud("A", 10, 100.0, (1.0, 1.0, 1.0, 1.0))])
        with pytest.raises(FxParseError):
            parse_fx_library(data[: len(data) // 2])

    @pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")
    def test_real_library(self) -> None:
        """真库口径：904 spec 全解析、Fireball 首命中直源值、hit 复合体子特效在场。"""
        lib = parse_fx_library((_REAL_ROOT / "Data" / "Effects" / "mc2.fx").read_bytes())
        assert len(lib.by_index) == 904
        assert len(lib.by_name) < len(lib.by_index)  # 官方库含重名 spec
        fireball = lib.get("Fireball")
        assert fireball.life_span == pytest.approx(0.25)
        assert fireball.max_particle_count == 20
        generic = lib.get("Generic_Hit")
        assert generic.class_name == "Effect"
        child_names = {child.name for child in lib.children(generic)}
        assert {"Fireball", "Sparks", "Smoke"} <= child_names


class TestFXDirectorDirectSource:
    @pytest.fixture()
    def screen(self) -> Iterator[pygame.Surface]:
        pygame.init()
        try:
            yield pygame.display.set_mode((640, 480))
        finally:
            pygame.quit()

    @staticmethod
    def _mini_library() -> bytes:
        return _library(
            [
                _composite("Generic_Hit", [1, 2]),
                _point_cloud("Sparks", 10, 150.0, (1.0, 1.0, 1.0, 1.0)),  # 主视觉（speed 最高）
                _point_cloud("Smoke", 8, 50.0, (0.0, 0.0, 0.0, 1.0)),
                _composite("Ground_Hit_Small", [4]),
                _point_cloud("Dust", 20, 150.0, (0.2, 0.2, 0.2, 1.0)),
            ]
        )

    def _payload(self, will_hit: bool, wtype: str = "ENERGY") -> dict:
        return {
            "will_hit": will_hit,
            "impact_x": 100.0,
            "impact_y": 100.0,
            "damage": 5,
            "location": None,
            "wtype": wtype,
        }

    def test_hit_burst_direct_params(self, screen: pygame.Surface) -> None:
        """命中：直源聚合参数（计数合计、寿命最大、Sparks 主视觉初速×标定、颜色直源）。"""
        fx = FXDirector(seed=7)
        fx.set_fx_library(parse_fx_library(self._mini_library()))
        fx.on_event("impact", self._payload(True))
        assert fx.pool.count_kind("explosion") == 18  # Sparks 10 + Smoke 8
        assert fx.pool.color[0] == (255, 255, 255)  # 主视觉 Sparks RGBA 前 3 通道
        assert fx.pool.max_life[0] <= FX_LIFE_CAP_S
        for index in range(fx.pool.count):
            velocity = (fx.pool.vx[index] ** 2 + fx.pool.vy[index] ** 2) ** 0.5
            assert velocity <= 150.0 * FX_SPEED_SCALE_PX + 1e-6

    def test_miss_dust_direct_params(self, screen: pygame.Surface) -> None:
        """未命中：Ground_Hit_Small 直源（计数钳 MISS_DUST_COUNT、尘色直源、标记在场）。"""
        fx = FXDirector(seed=7)
        fx.set_fx_library(parse_fx_library(self._mini_library()))
        fx.on_event("impact", self._payload(False))
        assert fx.pool.count_kind("dust") == MISS_DUST_COUNT
        assert fx.pool.color[0] == (51, 51, 51)
        assert fx.pool.count_kind("fade_marker") == 1

    def test_missing_name_and_no_library_fallback(self, screen: pygame.Surface) -> None:
        """名字缺失/无库 → 现状程序化逐字节不变（24 粒回退口径）。"""
        fx = FXDirector(seed=7)
        fx.set_fx_library(parse_fx_library(self._mini_library()))
        fx.on_event("impact", self._payload(True, wtype="MISSILE"))  # mini 库无 Swarm_LRM_Hit
        assert fx.pool.count_kind("explosion") == EXPLOSION_COUNT
        assert fx.pool.color[0] is None  # 程序化基色通道
        fresh = FXDirector(seed=7)  # 独立对象（同池累加会混入前次发射）
        fresh.on_event("impact", self._payload(True))
        assert fresh.pool.count_kind("explosion") == EXPLOSION_COUNT

    def test_burst_count_cap(self, screen: pygame.Surface) -> None:
        """子特效计数合计超上限 → FX_BURST_COUNT_CAP 钳（512 池防挤兑口径）。"""
        fx = FXDirector(seed=7)
        fx.set_fx_library(
            parse_fx_library(
                _library(
                    [
                        _composite("Generic_Hit", [1, 2]),
                        _point_cloud("A", FX_BURST_COUNT_CAP, 100.0, (1.0, 0.0, 0.0, 1.0)),
                        _point_cloud("B", FX_BURST_COUNT_CAP, 50.0, (0.0, 0.0, 0.0, 1.0)),
                    ]
                )
            )
        )
        fx.on_event("impact", self._payload(True))
        assert fx.pool.count_kind("explosion") == FX_BURST_COUNT_CAP

    @pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")
    def test_real_pack_burst_params(self, screen: pygame.Surface) -> None:
        """真库 + 真映射：ENERGY→Generic_Hit 直源迸发（Sparks 90 px/s 标定互证）。"""
        pack = MC2AssetPack.load(_REAL_ROOT)
        fx = FXDirector(seed=7)
        fx.set_fx_library(pack.fx_library)
        fx.on_event("impact", self._payload(True))
        assert fx.pool.count_kind("explosion") == FX_BURST_COUNT_CAP  # Generic_Hit 合计 87 → 钳 48
        assert fx.pool.max_life[0] <= FX_LIFE_CAP_S
        for index in range(fx.pool.count):
            velocity = (fx.pool.vx[index] ** 2 + fx.pool.vy[index] ** 2) ** 0.5
            assert velocity <= FX_SPEED_CAP_PX + 1e-6


class TestFxTextureDirectSource:
    """A1 贴图粒子：texture_name/card_height/p_scale 直源 + 贴图渲染路径与回退口径。"""

    @pytest.fixture()
    def screen(self) -> Iterator[pygame.Surface]:
        pygame.init()
        try:
            yield pygame.display.set_mode((640, 480))
        finally:
            pygame.quit()

    @staticmethod
    def _texture_library() -> bytes:
        """合成纹理库：Shards 无纹理初速最高（200）+ Fireball（加色）/Smoke（alpha）
        贴图卡——alpha_mode 直源镜像真库口径（Fireball=1/Smoke=4）。"""
        return _library(
            [
                _composite("Generic_Hit", [1, 2, 3]),
                _point_cloud("Shards", 10, 200.0, (0.0, 0.0, 0.0, 1.0)),  # 无纹理黑碎片
                _card_cloud("Fireball", 8, 100.0, (1.0, 1.0, 1.0, 1.0), 6.0, 1.0, "FX01", alpha_mode=1),
                _card_cloud("Smoke", 8, 50.0, (1.0, 1.0, 1.0, 1.0), 10.0, 1.0, "FX00", alpha_mode=4),
            ]
        )

    @staticmethod
    def _payload(will_hit: bool, wtype: str = "ENERGY") -> dict:
        return {
            "will_hit": will_hit,
            "impact_x": 100.0,
            "impact_y": 100.0,
            "damage": 5,
            "location": None,
            "wtype": wtype,
        }

    def test_parse_texture_and_size_fields(self) -> None:
        """合成纹理库解析：texture_name/card_height_mean/p_scale_mean 三字段直源 roundtrip。"""
        lib = parse_fx_library(self._texture_library())
        fireball = lib.get("Fireball")
        assert fireball.texture_name == "FX01"
        assert fireball.alpha_mode == 1  # OneOne 加色（MLRState AlphaMode 位域直源）
        assert fireball.card_height_mean == pytest.approx(1.0)
        assert fireball.p_scale_mean == pytest.approx(6.0)
        smoke = lib.get("Smoke")
        assert smoke.texture_name == "FX00"
        assert smoke.alpha_mode == 4  # AlphaInvAlpha 标准 alpha
        shards = lib.get("Shards")
        assert shards.texture_name is None  # 无纹理分支（renderState 位 0）
        assert shards.alpha_mode == 4  # AlphaMode 位域独立于纹理位（renderState>>14）
        assert shards.card_height_mean is None
        assert shards.p_scale_mean is None

    def test_hit_texture_burst(self, screen: pygame.Surface) -> None:
        """贴图路径：lead 取带纹理子特效中初速最高者（Fireball 100 > Smoke 50），
        全池 tex=FX01、color=None、additive=True（OneOne 直源）、
        size = 2×halfHeight×pScale×0.6 = 7.2px。"""
        fx = FXDirector(seed=7)
        fx.set_fx_library(
            parse_fx_library(self._texture_library()),
            texture_source=lambda name: pygame.Surface((16, 16), pygame.SRCALPHA),
        )
        fx.on_event("impact", self._payload(True))
        assert fx.pool.count_kind("explosion") == 26  # Shards 10 + Fireball 8 + Smoke 8
        for index in range(fx.pool.count):
            assert fx.pool.tex[index] == "FX01"
            assert fx.pool.color[index] is None  # 贴图自带色
            assert fx.pool.additive[index] is True  # Fireball OneOneMode
            assert fx.pool.size[index] == pytest.approx(2 * 1.0 * 6.0 * FX_SIZE_SCALE_PX)

    def test_additive_bake_and_cache_key(self, screen: pygame.Surface) -> None:
        """加色烘焙：cache key texadd#FX01 独立于 tex#FX01；RGB 按 fade 预乘
        （OneOne blit 忽略 alpha——官方语义的 pygame 等价实现）。"""
        fx = FXDirector(seed=7)
        fx.set_fx_library(
            parse_fx_library(self._texture_library()),
            texture_source=lambda name: pygame.Surface((32, 32), pygame.SRCALPHA),
        )
        cache: dict = {}
        surface, half = fx._particle(("explosion", 12.0, 1.0, None, "FX01", True), cache)
        assert ("texadd#FX01", 12, 8) in cache  # fade=1.0 → alpha_q=8
        assert surface.get_size() == (13, 13)  # radius*2+1
        assert half == 6
        surface_dim, _ = fx._particle(("explosion", 12.0, 0.5, None, "FX01", True), cache)
        assert ("texadd#FX01", 12, 4) in cache  # fade=0.5 → alpha_q=4 独立档

    def test_texture_source_missing_color_fallback(self, screen: pygame.Surface) -> None:
        """无 texture_source：整体初速最高子特效（Shards 200）色通道回退——V4 口径不变。"""
        fx = FXDirector(seed=7)
        fx.set_fx_library(parse_fx_library(self._texture_library()))
        fx.on_event("impact", self._payload(True))
        for index in range(fx.pool.count):
            assert fx.pool.tex[index] is None
            assert fx.pool.color[index] == (0, 0, 0)  # Shards rgba 直源
            assert fx.pool.size[index] == pytest.approx(5.0)

    def test_no_textured_child_with_source(self, screen: pygame.Surface) -> None:
        """texture_source 在场但子特效全无纹理：色通道回退（贴图路径不误入）。"""
        fx = FXDirector(seed=7)
        fx.set_fx_library(
            parse_fx_library(
                _library(
                    [
                        _composite("Generic_Hit", [1]),
                        _point_cloud("Shards", 10, 200.0, (1.0, 0.0, 0.0, 1.0)),
                    ]
                )
            ),
            texture_source=lambda name: pygame.Surface((16, 16), pygame.SRCALPHA),
        )
        fx.on_event("impact", self._payload(True))
        assert fx.pool.count_kind("explosion") == 10
        for index in range(fx.pool.count):
            assert fx.pool.tex[index] is None
            assert fx.pool.color[index] == (255, 0, 0)
            assert fx.pool.size[index] == pytest.approx(5.0)

    @pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")
    def test_real_pack_texture_burst(self, screen: pygame.Surface) -> None:
        """真库 + 真贴图源：Generic_Hit 贴图粒子 tex∈{FX00,FX01}（Data/TGL/128 直源）、
        尺寸钳 FX_SIZE_MIN/MAX、color=None。"""
        pack = MC2AssetPack.load(_REAL_ROOT)
        fx = FXDirector(seed=7)
        fx.set_fx_library(pack.fx_library, lambda name: pack._sprites.get(name.lower()))
        fx.on_event("impact", self._payload(True))
        assert fx.pool.count_kind("explosion") == FX_BURST_COUNT_CAP
        assert fx.pool.tex[0] in {"FX00", "FX01"}
        assert fx.pool.color[0] is None
        assert fx.pool.additive[0] is True  # Sparks lead（FX01 OneOne 直源）
        for index in range(fx.pool.count):
            assert FX_SIZE_MIN_PX <= fx.pool.size[index] <= FX_SIZE_MAX_PX
