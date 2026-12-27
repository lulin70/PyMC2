"""MC2 特效库直源解析（V4——mc2.fx / EffectLibrary.cpp::Load 流格式直源移植）。

格式考证（全部实证自官方源码 ~/.pymc2/mc2-assets/MCLib/GOSFX/，探针 904/904 到 EOF）：

- 文件 = EffectLibrary 流：'GFX#' 多字符常量（LE 字节即 ``#XFG``）+ gfx_version(int)
  + effect_count(int) + N 个 Effect::Specification（EffectLibrary.cpp:58-72）；
- 每 spec：class_id(int) + name(MString：len + chars + NUL) + event_count(int)
  + events(每 = time f32 + flags u32 + effectID u32 + LinearMatrix4D 12×f32
  ——AffineMatrix4D entries[12]，Effect.cpp:29-43) + lifeSpan(ConstantCurve 1×f32)
  + minSeed/maxSeed(SplineCurve 4×f32) + 'MLR#' + MLR 版本(int) + MLRState
  （6×u32 + renderState 低 14 位含纹理 id 时 MString + instance，MLRState.cpp:124-203）
- 类 id（FirstgosFXClassID=1312，Stuff.hpp 枚举步进实测）：Effect=1312、
  PointCloud=1314、SpinningCloud=1315、ShardCloud=1316、PertCloud=1317、
  CardCloud=1318、ShapeCloud=1319、EffectCloud=1320、Singleton=1321、Card=1322、
  Shape=1323、Tube=1324、DebrisCloud=1325、PointLight=1326；
- 曲线（Fcurve.cpp）：Constant=1×f32、Linear=2×f32、Spline=4×f32、
  Complex=u32 keycount + N×CurveKey(3×f32：time/slope/value)；SeededOf<C,S>=C+S+1×bool；
  曲线类型编译期已知，不在流内（各 spec hpp 字段声明定长）；
- 几何（MLRShape.cpp:281 / MLRPrimitiveBase.cpp:147-207 实证）：shape =
  'MLR#'+版本 + prim 数 + 每 prim（classID + coords 12B/项 + texCoords 8B/项
  + lengths 4B/项 + drawMode int + MLRState + index 2B/项[Indexed 系]
  + colors 4B/项[C 系] + normals 12B/项[L 系] + 二次 MLRState[DT/DeT 系]
  + 6×f32[DeT 系]）；
- DebrisCloud（DebrisCloud.cpp:16-42,181-231）：9 曲线 + centerOfForce Point3D
  + 'MLR#'+版本 + 件数 + 每（位置 Point3D + 包围球 4×f32 + shape 无版本前缀）。

纯解析（无 pygame 依赖）；损坏流抛 FxParseError（调用方降级程序化特效）。
消费面：粒子发射参数（寿命/数量/颜色/初速）直源——FXDirector 消费，
缺失整库 → 现状程序化特效逐字节不变。"""

from __future__ import annotations

import struct
from collections.abc import Callable
from dataclasses import dataclass

FX_SIGNATURE = b"#XFG"  # 'GFX#' 多字符常量 LE 字节
MLR_SIGNATURE = b"#RLM"  # 'MLR#' 多字符常量 LE 字节
GFX_VERSION_MIN = 9
_FIRST_GOSFX_CLASS_ID = 1312  # Stuff.hpp 枚举步进：0+64×6+256+32+16+256+16+16+16+256

# 曲线类型按 spec hpp 编译期声明定长（枚举→解析器函数表见下）。
_CLASS_NAMES: dict[int, str] = {
    1312: "Effect",
    1314: "PointCloud",
    1315: "SpinningCloud",
    1316: "ShardCloud",
    1317: "PertCloud",
    1318: "CardCloud",
    1319: "ShapeCloud",
    1320: "EffectCloud",
    1321: "Singleton",
    1322: "Card",
    1323: "Shape",
    1324: "Tube",
    1325: "DebrisCloud",
    1326: "PointLight",
}

# MLR primitive 分类（id=FirstMLRClassID 64 + 枚举序，MLR.hpp:24-84 实测）。
_MLR_INDEXED = frozenset({72, 86, *range(87, 103), *range(107, 112), 106})
_MLR_COLORS = frozenset({88, 91, 97, 101, 102, 108, 110})
_MLR_NORMALS = frozenset({89, 92, 98, 102, 109, 111})
_MLR_STATE2 = frozenset({90, 91, 92, 96, 97, 98, 100, 107, 108, 109, 110, 111})
_MLR_DET6 = frozenset({96, 97, 98, 100, 110, 111})
_MLR_TEXTURE_MASK = 0x3FFF  # Max_Number_Of_Texture_Bits=14（MLR.hpp:101）
_MLR_ALPHA_BIT = 14  # AlphaMode 位域起点（MLRState.hpp:73——TextureBits=14）


class FxParseError(Exception):
    """mc2.fx 结构性失败（签名/版本/字段越界——调用方降级程序化特效）。"""


@dataclass(frozen=True)
class FxSpec:
    """特效直源规格（粒子类取发射参数；复合 Effect 类经 event_effect_ids 引子特效）。

    A1：texture_name = spec 基类 MLRState 纹理名直源（正式解析器口径：
    Smoke→FX00/Fireball→FX01/Sparks→FX01/Dust→FX00——粒子渲染贴图，
    Data/TGL/128/FX*.tga）；card_height_mean = Card 类
    halfHeight 曲线均值（渲染尺寸标定）。"""

    class_id: int
    name: str
    life_span: float
    event_times: tuple[float, ...]
    event_effect_ids: tuple[int, ...]  # 每 event 引用的库内子特效索引（Effect.cpp:74-130）
    max_particle_count: int  # 粒子类：m_maxParticleCount；非粒子类 0
    pps_mean: float  # particlesPerSecond 曲线均值
    emitter_mean: float  # 发射器 XYZ 尺寸均值
    speed_mean: float  # startingSpeed 曲线均值
    color_rgba: tuple[float, float, float, float]  # RGBA 曲线均值（0-1）
    texture_name: str | None = None  # 基类 MLRState 纹理名（A1 直源）
    alpha_mode: int = 0  # MLRState AlphaMode 位域值（A1：1=加色/4=标准 alpha/0=替换）
    card_height_mean: float | None = None  # Card 类 halfHeight 均值（渲染尺寸标定）
    p_scale_mean: float | None = None  # Card/Spinning 类 pScale 均值（渲染尺寸因子）
    # W3 UV 动画直源（Card.cpp:388-416 官方 UV 语义）：
    uv_offset: tuple[float, float] | None = None  # U/V Offset 曲线均值（UV 窗口原点，0-1 域）
    uv_size: tuple[float, float] | None = None  # U/V Size 曲线均值（窗口尺寸；1/u = 网格列数派生，Card.cpp:247-251）
    uv_animated: bool = False  # m_animated（真 → index 曲线选网格帧）
    uv_index_mean: float | None = None  # index 曲线均值（动画总帧数校准）
    ring_life_mean: float | None = None  # Tube pLifeSpan 常量（冲击环粒子寿命直源）

    @property
    def class_name(self) -> str:
        return _CLASS_NAMES.get(self.class_id, f"class{self.class_id}")


@dataclass(frozen=True)
class FxLibrary:
    """解析结果双通道：by_name 首命中语义（EffectLibrary::Find 线性搜索直源）、
    by_index 全量保序（复合 Effect 的 event effectID 按库内位置引用）。"""

    by_name: dict[str, FxSpec]
    by_index: list[FxSpec]

    def get(self, name: str) -> FxSpec | None:
        return self.by_name.get(name)

    def children(self, spec: FxSpec) -> list[FxSpec]:
        """复合 Effect 的一级子特效（越界索引丢弃——官方运行时同宽容口径）。"""
        return [self.by_index[i] for i in spec.event_effect_ids if 0 <= i < len(self.by_index)]


class _Reader:
    """二进制游标（小端——x86 原版字节序）。"""

    def __init__(self, data: bytes) -> None:
        self.data = data
        self.pos = 0

    def u32(self) -> int:
        value = struct.unpack_from("<I", self.data, self.pos)[0]
        self.pos += 4
        return value

    def i32(self) -> int:
        value = struct.unpack_from("<i", self.data, self.pos)[0]
        self.pos += 4
        return value

    def f32(self) -> float:
        value = struct.unpack_from("<f", self.data, self.pos)[0]
        self.pos += 4
        return value

    def bytes_(self, count: int) -> None:
        if count < 0 or self.pos + count > len(self.data):
            raise FxParseError(f"流越界 @{self.pos} 需 {count}B")
        self.pos += count

    def string(self) -> str:
        length = self.u32()
        if length > 4096:
            raise FxParseError(f"字符串长度异常 {length} @{self.pos}")
        raw = self.data[self.pos : self.pos + length]
        self.pos += length + 1  # MString：len + chars + NUL（MString.cpp:461-468）
        if self.pos > len(self.data):
            raise FxParseError(f"字符串越界 @{self.pos}")
        return raw.decode("ascii", "replace")

    def bool_(self) -> bool:
        if self.pos >= len(self.data):
            raise FxParseError(f"流越界 @{self.pos}")
        value = self.data[self.pos]
        self.pos += 1
        return bool(value)


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def _curve_constant(r: _Reader) -> float:
    return r.f32()


def _curve_linear(r: _Reader) -> float:
    value = r.f32()
    slope = r.f32()
    return value + slope * 0.5


def _curve_spline(r: _Reader) -> float:
    value = r.f32()
    r.f32()  # slope
    r.f32()  # b
    r.f32()  # a
    return value  # 均值近似取 value


def _curve_complex(r: _Reader) -> float:
    count = r.u32()
    if count > 512:
        raise FxParseError(f"曲线键数异常 {count} @{r.pos}")
    values = []
    for _ in range(count):
        r.f32()  # time
        r.f32()  # slope
        values.append(r.f32())  # value
    return sum(values) / count if values else 0.0


def _seeded(r: _Reader, age_kind: Callable[[_Reader], float], seed_kind: Callable[[_Reader], float]) -> float:
    mean = age_kind(r)
    seed_kind(r)
    r.bool_()
    return mean


def _mlr_state(r: _Reader) -> tuple[str | None, int]:
    """MLRState：6×u32 + 纹理分支（renderState 低 14 位含纹理 id 时 MString+instance）。

    返回 (纹理名, alpha 混合模式)。alpha 模式 = renderState>>14 & 0x7
    （MLRState.hpp:73-75/115-121 位域直源：0=OneZero 替换、1=OneOne 加色、
    4=AlphaInvAlpha 标准 alpha——火系贴图黑底靠加色透出，烟尘走标准 alpha）。
    无纹理分支 → 纹理名 None——调用方按需消费。"""
    render_state = r.u32()
    for _ in range(5):
        r.u32()
    alpha_mode = (render_state >> _MLR_ALPHA_BIT) & 0x7
    if render_state & _MLR_TEXTURE_MASK:
        name = r.string()
        r.u32()
        return name, alpha_mode
    return None, alpha_mode


def _mlr_version(r: _Reader) -> int:
    if r.data[r.pos : r.pos + 4] != MLR_SIGNATURE:
        raise FxParseError(f"MLR 签名缺失 @{r.pos}")
    r.pos += 4
    return r.u32()


def _mlr_shape(r: _Reader, with_version: bool) -> int:
    if with_version:
        _mlr_version(r)
    count = r.u32()
    if count > 256:
        raise FxParseError(f"primitive 数异常 {count} @{r.pos}")
    for _ in range(count):
        cid = r.u32()
        for element in (12, 8, 4):  # coords 12B（实证）/tex 8B/lengths 4B
            items = r.u32()
            r.bytes_(items * element)
        r.u32()  # drawMode
        _mlr_state(r)
        if cid in _MLR_INDEXED:
            items = r.u32()
            r.bytes_(items * 2)
        if cid in _MLR_COLORS:
            items = r.u32()
            r.bytes_(items * 4)
        if cid in _MLR_NORMALS:
            items = r.u32()
            r.bytes_(items * 12)
        if cid in _MLR_STATE2:
            _mlr_state(r)
        if cid in _MLR_DET6:
            r.bytes_(24)
    return count


def _effect_base(r: _Reader) -> tuple[str, tuple[float, ...], tuple[int, ...], float, str | None, int]:
    """spec 基类字段：名称/事件表/寿命/基类 MLRState 纹理名与 alpha 混合模式（A1 直源）。"""
    name = r.string()
    event_count = r.u32()
    if event_count > 64:
        raise FxParseError(f"事件数异常 {event_count} @{r.pos}")
    times = []
    effect_ids = []
    for _ in range(event_count):
        times.append(r.f32())
        r.u32()  # flags
        effect_ids.append(r.u32())  # 库内子特效索引
        r.bytes_(48)  # LinearMatrix4D entries[12]
    life_span = _curve_constant(r)  # m_lifeSpan ConstantCurve
    _curve_spline(r)  # m_minimumChildSeed
    _curve_spline(r)  # m_maximumChildSeed
    _mlr_version(r)
    texture_name, alpha_mode = _mlr_state(r)
    return name, tuple(times), tuple(effect_ids), life_span, texture_name, alpha_mode


def _particle_fields(r: _Reader) -> dict:
    _curve_constant(r)  # startingPopulation
    pps = _curve_complex(r)  # particlesPerSecond
    emitter = [_curve_linear(r) for _ in range(3)]  # emitterSizeXYZ
    _curve_constant(r)  # minimumDeviation
    _curve_spline(r)  # maximumDeviation
    speed = _seeded(r, _curve_complex, _curve_complex)  # startingSpeed
    _seeded(r, _curve_complex, _curve_spline)  # pLifeSpan
    for _ in range(3):
        _seeded(r, _curve_constant, _curve_linear)  # pEtherVelocityXYZ
    for _ in range(3):
        _seeded(r, _curve_spline, _curve_linear)  # pAccelerationXYZ
    _seeded(r, _curve_complex, _curve_complex)  # pDrag
    rgba = [_seeded(r, _curve_complex, _curve_linear) for _ in range(4)]  # RGBA
    max_count = r.i32()  # maxParticleCount
    return {
        "max_particle_count": max_count,
        "pps_mean": pps,
        "emitter_mean": sum(abs(v) for v in emitter) / 3.0,
        "speed_mean": abs(speed),
        "color_rgba": tuple(_clamp01(v) for v in rgba),
    }


def _spinning_reader(r: _Reader) -> dict:
    fields = _particle_fields(r)
    _seeded(r, _curve_constant, _curve_linear)  # pSpin
    fields["p_scale_mean"] = abs(_seeded(r, _curve_complex, _curve_complex))  # pScale（A1 尺寸因子）
    for _ in range(4):
        r.bool_()  # randomStartingRotation/alignZUsingX/Y/alignYUsingVelocity
    return fields


def _singleton_fields(r: _Reader) -> dict:
    rgba = [_seeded(r, _curve_complex, _curve_linear) for _ in range(4)]  # RGBA
    _seeded(r, _curve_complex, _curve_complex)  # scale
    r.bool_()  # alignZUsingX
    r.bool_()  # alignZUsingY
    return {"color_rgba": tuple(_clamp01(v) for v in rgba)}


def _tube_fields(r: _Reader) -> dict:
    _curve_constant(r)  # profilesPerSecond
    tube_life = _curve_constant(r)  # pLifeSpan（W3 冲击环寿命直源）
    for _ in range(3):
        _curve_linear(r)  # emitterSizeXYZ
    _curve_constant(r)  # minimumDeviation
    _curve_complex(r)  # maximumDeviation
    _seeded(r, _curve_complex, _curve_spline)  # pDisplacement
    p_scale = _seeded(r, _curve_complex, _curve_spline)  # pScale（W3 环尺寸因子）
    rgba = [_seeded(r, _curve_complex, _curve_linear) for _ in range(4)]  # RGBA
    u_off = _seeded(r, _curve_complex, _curve_spline)  # pUOffset（W3）
    v_off = _seeded(r, _curve_complex, _curve_spline)  # pVOffset
    u_size = _seeded(r, _curve_spline, _curve_spline)  # pUSize
    v_size = _seeded(r, _curve_spline, _curve_spline)  # pVSize
    r.i32()  # maxProfileCount
    r.i32()  # profileType
    r.bool_()  # insideOut
    return {
        "color_rgba": tuple(_clamp01(v) for v in rgba),
        "p_scale_mean": abs(p_scale),
        "uv_offset": (u_off, v_off),
        "uv_size": (u_size, v_size),
        "ring_life_mean": tube_life,
    }


def _debris_fields(r: _Reader) -> dict:
    _curve_constant(r)  # minimumDeviation
    _curve_spline(r)  # maximumDeviation
    _seeded(r, _curve_complex, _curve_complex)  # startingSpeed
    _seeded(r, _curve_complex, _curve_spline)  # pLifeSpan
    _seeded(r, _curve_constant, _curve_linear)  # pEtherVelocityY
    _seeded(r, _curve_spline, _curve_linear)  # pAccelerationY
    _seeded(r, _curve_complex, _curve_complex)  # pDrag
    _seeded(r, _curve_complex, _curve_linear)  # pAlpha
    _seeded(r, _curve_constant, _curve_linear)  # pSpin
    r.bytes_(12)  # centerOfForce Point3D
    _mlr_version(r)  # 几何层版本前缀（件级 shape 无版本——DebrisCloud.cpp:181-231）
    piece_count = r.u32()
    if piece_count > 4096:
        raise FxParseError(f"碎片件数异常 {piece_count} @{r.pos}")
    for _ in range(piece_count):
        r.bytes_(12)  # 位置 Point3D
        r.bytes_(16)  # 包围球 center 3×f32 + radius f32
        _mlr_shape(r, with_version=False)
    return {}


def _pointlight_fields(r: _Reader) -> dict:
    rgba = [_curve_complex(r) for _ in range(4)]  # red/green/blue/intensity
    _curve_spline(r)  # innerRadius
    _curve_spline(r)  # outerRadius
    r.string()  # lightMap
    r.bool_()  # twoSided
    return {"color_rgba": tuple(_clamp01(v) for v in rgba)}


def _shard_fields(r: _Reader) -> dict:
    fields = _spinning_reader(r)
    _seeded(r, _curve_complex, _curve_spline)  # size
    _seeded(r, _curve_constant, _curve_spline)  # angularity
    return fields


def _pert_fields(r: _Reader) -> dict:
    fields = _spinning_reader(r)
    _seeded(r, _curve_complex, _curve_spline)  # size
    _seeded(r, _curve_constant, _curve_spline)  # perturbation
    rgba = [_seeded(r, _curve_complex, _curve_linear) for _ in range(4)]  # CenterRGBA
    fields["color_rgba"] = tuple(_clamp01(v) for v in rgba)
    r.u32()  # vertices
    return fields


def _cardcloud_fields(r: _Reader) -> dict:
    fields = _spinning_reader(r)
    fields["card_height_mean"] = abs(_seeded(r, _curve_complex, _curve_complex))  # halfHeight
    _seeded(r, _curve_complex, _curve_complex)  # aspectRatio
    fields["uv_index_mean"] = _seeded(r, _curve_complex, _curve_spline)  # pIndex（W3 动画选格）
    fields["uv_offset"] = (_curve_constant(r), _curve_constant(r))  # U/V Offset
    fields["uv_size"] = (_curve_constant(r), _curve_constant(r))  # U/V Size
    fields["uv_animated"] = r.bool_()
    return fields


def _shape_tail(fields: dict, r: _Reader) -> dict:
    _mlr_shape(r, with_version=True)
    r.f32()  # radius
    return fields


def _effect_cloud_tail(fields: dict, r: _Reader) -> dict:
    r.i32()  # particleEffectID
    return fields


def _card_tail(fields: dict, r: _Reader) -> dict:
    fields["card_height_mean"] = abs(_seeded(r, _curve_constant, _curve_complex))  # halfHeight
    _seeded(r, _curve_constant, _curve_complex)  # aspectRatio
    fields["uv_index_mean"] = _seeded(r, _curve_complex, _curve_spline)  # index（W3 动画选格）
    fields["uv_offset"] = (_curve_constant(r), _curve_constant(r))  # U/V Offset
    fields["uv_size"] = (_curve_constant(r), _curve_constant(r))  # U/V Size
    fields["uv_animated"] = r.bool_()
    return fields


_CLASS_READERS: dict[int, Callable[[_Reader], dict | None]] = {
    1312: lambda r: None,
    1314: _particle_fields,
    1315: _spinning_reader,
    1316: _shard_fields,
    1317: _pert_fields,
    1318: _cardcloud_fields,
    1319: lambda r: _shape_tail(_spinning_reader(r), r),
    1320: lambda r: _effect_cloud_tail(_spinning_reader(r), r),
    1321: _singleton_fields,
    1322: lambda r: _card_tail(_singleton_fields(r), r),
    1323: lambda r: _shape_tail(_singleton_fields(r), r),
    1324: _tube_fields,
    1325: _debris_fields,
    1326: _pointlight_fields,
}


def parse_fx_library(data: bytes) -> FxLibrary:
    """mc2.fx 字节流 → FxLibrary（全 N 特效流消费到 EOF 为成功口径）。

    抛 FxParseError（签名/版本/越界）——调用方降级程序化特效。"""
    if len(data) < 12 or data[0:4] != FX_SIGNATURE:
        raise FxParseError("GFX 签名缺失")
    reader = _Reader(data)
    reader.pos = 4
    version = reader.i32()
    if version < GFX_VERSION_MIN:
        raise FxParseError(f"gfx_version {version} 过旧")
    count = reader.i32()
    by_index: list[FxSpec] = []
    by_name: dict[str, FxSpec] = {}
    try:
        for _ in range(count):
            class_id = reader.u32()
            if class_id not in _CLASS_READERS:
                raise FxParseError(f"未知类 id {class_id} @{reader.pos}")
            name, times, effect_ids, life_span, texture_name, alpha_mode = _effect_base(reader)
            fields = _CLASS_READERS[class_id](reader) or {}
            spec = FxSpec(
                class_id=class_id,
                name=name,
                life_span=life_span,
                event_times=times,
                event_effect_ids=effect_ids,
                max_particle_count=int(fields.get("max_particle_count", 0)),
                pps_mean=float(fields.get("pps_mean", 0.0)),
                emitter_mean=float(fields.get("emitter_mean", 0.0)),
                speed_mean=float(fields.get("speed_mean", 0.0)),
                color_rgba=fields.get("color_rgba", (1.0, 1.0, 1.0, 1.0)),
                texture_name=texture_name,
                alpha_mode=alpha_mode,
                card_height_mean=fields.get("card_height_mean"),
                p_scale_mean=fields.get("p_scale_mean"),
                uv_offset=fields.get("uv_offset"),
                uv_size=fields.get("uv_size"),
                uv_animated=bool(fields.get("uv_animated", False)),
                uv_index_mean=fields.get("uv_index_mean"),
                ring_life_mean=fields.get("ring_life_mean"),
            )
            by_index.append(spec)
            if name not in by_name:
                by_name[name] = spec  # 官方 Find 线性搜索首命中（EffectLibrary.cpp:91-97）
    except struct.error as exc:
        raise FxParseError(f"流截断 @{reader.pos}: {exc}") from exc
    except IndexError as exc:
        raise FxParseError(f"流越界 @{reader.pos}") from exc
    if reader.pos != len(data):
        raise FxParseError(f"流未消费到 EOF：pos={reader.pos} len={len(data)}")
    return FxLibrary(by_name=by_name, by_index=by_index)
