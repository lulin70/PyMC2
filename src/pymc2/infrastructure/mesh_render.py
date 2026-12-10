"""机甲网格 8 朝向软件光栅（P4 画面补齐）：正交投影俯视 + 固定倾角 + 平面着色。

输入 ase_parser 产出的世界坐标网格（AseScene），绕 z 轴按 16 桶朝向（22.5° 步进）旋转，
按面深度排序（画师算法）填色，输出 (机甲, 朝向) 预渲染 Surface——调用方缓存后零
运行时成本。参数勘测见 docs/P4_DESIGN_20261121.md §4：

- 坐标系：MAX z 轴向上，y+ 为机首（北）；pygame 世界 x 东 y 南，北 = 屏幕 −y。
  bucket k 朝向 = mesh 绕 z 轴旋转 −k·22.5°（俯视顺时针：北→东→南→西）。
- 投影：screen_x = x；screen_up = y·sinθ + z·cosθ（θ=CAMERA_PITCH_DEG，pygame y 向下
  取负）。深度 = y·cosθ − z·sinθ（视向 d=(0, cosθ, −sinθ)，大者远先画）。
- 着色：法线双面化后 shade = ambient + diffuse·max(0, n̂·L)；面色 = 面 UV 均值采样
  纹理单点（32px 尺度下面均 1-3px，观感≈贴图）或材质 diffuse，乘 shade。
- 抗缝隙：SUPERSAMPLE 倍超采样画布逐面填充 + 同色 1px 描边封缝 → smoothscale 回
  目标尺寸（对齐官方卡 128→32 的缩放管线）。
"""

from __future__ import annotations

import bisect
import math
import os

import pygame

from pymc2.infrastructure.ase_parser import AseAnimTrack, AseMeshNode, AseScene, AseTrackSample

# 2.34 UV 三角采样（M6）：面单点采样（基线）→ 三角 UV 重心插值（默认）。
# 对比开关 PYMC2_UV_MODE=single|barycentric（bake 期一次性成本，运行时零差异）。
UV_MODE_ENV = "PYMC2_UV_MODE"
UV_MODE_SINGLE = "single"
UV_MODE_BARYCENTRIC = "barycentric"
DEFAULT_UV_MODE = UV_MODE_BARYCENTRIC

# 朝向桶数（与 domain/entities/mech.py 的 HEADING_STEPS/heading_bucket 同口径：
# 0=北顺时针 22.5°/步，16 桶朝向 ↔ 16 张帧；跨层不 import，一致性由测试锁定。
# W9 2.21：8→16 单常量改动——W5 相位烘焙管线 stem 缓存口径不变，桶索引经
# nearest_heading_frame 重算）。
HEADING_STEPS = 16
CAMERA_PITCH_DEG = 45.0
_LIGHT_RAW = (-0.35, -0.45, 0.82)
_norm = math.sqrt(sum(c * c for c in _LIGHT_RAW))
LIGHT_DIRECTION = (_LIGHT_RAW[0] / _norm, _LIGHT_RAW[1] / _norm, _LIGHT_RAW[2] / _norm)
SHADE_AMBIENT = 0.35
SHADE_DIFFUSE = 0.75
SUPERSAMPLE = 4
_CANVAS_MARGIN_PX = 4

# 杂项网格排除（灯光体积 Spot_*/SL*、命中标记 Hit_*——非机体部件，勘测 §2 要点 3）。
EXCLUDED_NODE_PREFIXES = ("spot", "sl", "hit_")
_FALLBACK_FACE_COLOR = (160, 160, 160)

# 三角 UV 重心采样点（重心坐标权重，2.34）：3 顶点 + 3 边中点 + 重心，7 点均值
# 近似逐像素 UV 贴图（32px 收益有限的原版口径，见 gap §2 2.34）。
_BARYCENTRIC_WEIGHTS: tuple[tuple[float, float, float], ...] = (
    (1.0, 0.0, 0.0),
    (0.0, 1.0, 0.0),
    (0.0, 0.0, 1.0),
    (0.5, 0.5, 0.0),
    (0.5, 0.0, 0.5),
    (0.0, 0.5, 0.5),
    (1.0 / 3.0, 1.0 / 3.0, 1.0 / 3.0),
)


def uv_mode(env: str | None = None) -> str:
    """UV 采样模式（2.34）：env ``PYMC2_UV_MODE=single|barycentric``，缺省 barycentric；
    非法值回退缺省（bake 期读取一次，切换模式需新 bake 缓存）。"""
    value = (env if env is not None else os.environ.get(UV_MODE_ENV, DEFAULT_UV_MODE)).strip().lower()
    if value in (UV_MODE_SINGLE, UV_MODE_BARYCENTRIC):
        return value
    return DEFAULT_UV_MODE


# 程序化脚影：半透明椭圆（与选中框/血条程序化风格一致），渲染层 blit 在精灵之下。
SHADOW_COLOR = (12, 16, 20)
SHADOW_ALPHA = 90
SHADOW_HEIGHT_RATIO = 0.45


def _rotated_vertices(
    vertices: tuple[tuple[float, float, float], ...], angle_rad: float
) -> list[tuple[float, float, float]]:
    """顶点绕 z 轴旋转（标准逆时针角；bucket 传负角实现俯视顺时针桶序）。"""
    cos_a = math.cos(angle_rad)
    sin_a = math.sin(angle_rad)
    return [(x * cos_a - y * sin_a, x * sin_a + y * cos_a, z) for x, y, z in vertices]


def _screen_up(p: tuple[float, float, float], sin_pitch: float, cos_pitch: float) -> float:
    """世界点 → 投影平面高度（screen_x 恒等于 x，不另封装）。"""
    return p[1] * sin_pitch + p[2] * cos_pitch


def _shade_of(normal: tuple[float, float, float]) -> float:
    """平面着色系数：法线双面化（面向相机）后按固定光照方向漫反射。"""
    nx, ny, nz = normal
    length = math.sqrt(nx * nx + ny * ny + nz * nz)
    if length <= 1e-9:
        return SHADE_AMBIENT
    nx, ny, nz = nx / length, ny / length, nz / length
    # 视向到相机 v = (0, −cosθ, sinθ)：法线背离相机时翻转（官方文件面序双面容忍）。
    pitch_rad = math.radians(CAMERA_PITCH_DEG)
    dot_camera = -ny * math.cos(pitch_rad) + nz * math.sin(pitch_rad)
    if dot_camera <= 0.0:
        nx, ny, nz = -nx, -ny, -nz
    lambert = max(0.0, nx * LIGHT_DIRECTION[0] + ny * LIGHT_DIRECTION[1] + nz * LIGHT_DIRECTION[2])
    return min(1.0, SHADE_AMBIENT + SHADE_DIFFUSE * lambert)


def _sample_texture_uv(texture: pygame.Surface, u: float, v: float) -> tuple[int, int, int, int]:
    """UV → 纹理采样（v 翻转：MAX v=0 底部），返回 (r, g, b, a)。"""
    width, height = texture.get_size()
    px = min(width - 1, max(0, int(u * width)))
    py = min(height - 1, max(0, int((1.0 - v) * height)))
    sampled = texture.get_at((px, py))
    return (sampled.r, sampled.g, sampled.b, sampled.a)


def _face_color(
    uvs: tuple[tuple[float, float], ...],
    texture: pygame.Surface | None,
    diffuses: tuple[tuple[float, float, float], ...],
    mtlid: int,
    shade: float,
    mode: str = DEFAULT_UV_MODE,
) -> tuple[int, int, int]:
    """面色（2.34 双路径）：纹理按三角 UV 采样，透明像素/无纹理回退材质 diffuse；
    乘 shade 后逐通道 clamp。

    - single（基线）：面 UV 均值单点采样（存量路径逐字节一致）；
    - barycentric（默认，2.34）：三角 UV 重心插值——7 个重心采样点（3 顶点 +
      3 边中点 + 重心）均值，近似逐像素 UV 贴图（不透明样本均值；全透明回退
      材质 diffuse）。
    """
    base: tuple[int, int, int] | None = None
    if texture is not None and uvs:
        if mode == UV_MODE_BARYCENTRIC and len(uvs) == 3:
            samples = [
                _sample_texture_uv(
                    texture,
                    sum(w[i] * uvs[i][0] for i in range(3)),
                    sum(w[i] * uvs[i][1] for i in range(3)),
                )
                for w in _BARYCENTRIC_WEIGHTS
            ]
            opaque = [(s[0], s[1], s[2]) for s in samples if s[3] >= 128]
            if opaque:
                base = (
                    round(sum(s[0] for s in opaque) / len(opaque)),
                    round(sum(s[1] for s in opaque) / len(opaque)),
                    round(sum(s[2] for s in opaque) / len(opaque)),
                )
        else:
            u = sum(uv[0] for uv in uvs) / len(uvs)
            v = sum(uv[1] for uv in uvs) / len(uvs)
            r, g, b, a = _sample_texture_uv(texture, u, v)
            if a >= 128:
                base = (r, g, b)
    if base is None and diffuses:
        material = diffuses[mtlid] if 0 <= mtlid < len(diffuses) else diffuses[0]
        base = (int(material[0] * 255), int(material[1] * 255), int(material[2] * 255))
    if base is None:
        base = _FALLBACK_FACE_COLOR
    return (
        min(255, max(0, int(base[0] * shade))),
        min(255, max(0, int(base[1] * shade))),
        min(255, max(0, int(base[2] * shade))),
    )


def _face_uvs(node: AseMeshNode, face_index: int) -> tuple[tuple[float, float], ...]:
    """面索引 → 三个 tvert 的 UV 值（索引越界/缺 UV 清单返回空 → 回退面色）。"""
    if face_index >= len(node.face_uvs):
        return ()
    uvs: list[tuple[float, float]] = []
    for idx in node.face_uvs[face_index]:
        if 0 <= idx < len(node.uvs):
            uvs.append(node.uvs[idx])
    return tuple(uvs)


def _node_faces(
    node: AseMeshNode,
    rotated: list[tuple[float, float, float]],
    sin_pitch: float,
    cos_pitch: float,
    texture: pygame.Surface | None,
    diffuses: tuple[tuple[float, float, float], ...],
    uv_sampling: str = DEFAULT_UV_MODE,
) -> list[tuple[float, tuple[tuple[float, float], ...], tuple[int, int, int]]]:
    """单节点全部有效面 → (深度, 投影三点, 颜色) 条目（深度大者远）。"""
    entries: list[tuple[float, tuple[tuple[float, float], ...], tuple[int, int, int]]] = []
    projected = [(v[0], _screen_up(v, sin_pitch, cos_pitch)) for v in rotated]
    for face_index, face in enumerate(node.faces):
        if not (0 <= face.a < len(rotated) and 0 <= face.b < len(rotated) and 0 <= face.c < len(rotated)):
            continue
        a, b, c = rotated[face.a], rotated[face.b], rotated[face.c]
        ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
        normal = (uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx)
        shade = _shade_of(normal)
        depth = (a[1] + b[1] + c[1]) / 3.0 * cos_pitch - (a[2] + b[2] + c[2]) / 3.0 * sin_pitch
        color = _face_color(_face_uvs(node, face_index), texture, diffuses, face.mtlid, shade, uv_sampling)
        entries.append((depth, (projected[face.a], projected[face.b], projected[face.c]), color))
    return entries


def _canvas_transform(extents: tuple[float, float, float, float], canvas_px: int) -> tuple[float, float, float]:
    """全局投影 bbox → (scale, origin_cx, origin_cy) 单位坐标 → 画布像素仿射参数。

    内容 bbox 中心水平居中（blit center 对齐语义）；screen_up 取负后顶部贴 margin；
    各帧共用同一变换 → 帧间零漂移。"""
    min_x, max_x, min_up, max_up = extents
    content_w = max(max_x - min_x, 1e-6)
    content_h = max(max_up - min_up, 1e-6)
    scale = (canvas_px - 2 * _CANVAS_MARGIN_PX) / max(content_w, content_h)
    origin_cx = canvas_px / 2.0 - (min_x + max_x) / 2.0 * scale
    origin_cy = _CANVAS_MARGIN_PX + max_up * scale  # canvas_y = origin_cy − up·scale
    return scale, origin_cx, origin_cy


def render_heading_frames(
    scene: AseScene,
    texture: pygame.Surface | None,
    canvas_px: int,
    *,
    steps: int = HEADING_STEPS,
    uv_sampling: str | None = None,
) -> tuple[pygame.Surface, ...]:
    """AseScene → steps 张朝向帧 Surface（k=0 北起顺时针 bucket 序，共用画布零漂移）。

    管线：逐 bucket 旋转 → 投影 → 面深度排序（画师算法）→ 超采样画布填色（同色
    描边封缝）→ smoothscale 回目标尺寸。节点名命中 EXCLUDED_NODE_PREFIXES 的杂项
    网格（灯光/命中标记）不入光栅。
    uv_sampling（2.34）：UV 采样模式（None → env PYMC2_UV_MODE，缺省 barycentric；
    bake 期一次性成本，运行时零差异）。"""
    sampling = uv_mode() if uv_sampling is None else uv_mode(uv_sampling)
    pitch_rad = math.radians(CAMERA_PITCH_DEG)
    sin_pitch, cos_pitch = math.sin(pitch_rad), math.cos(pitch_rad)
    body_nodes = tuple(node for node in scene.nodes if not node.name.lower().startswith(EXCLUDED_NODE_PREFIXES))
    if not body_nodes:
        return ()
    step_angle = 2 * math.pi / steps
    step_faces: list[list[tuple[float, tuple[tuple[float, float], ...], tuple[int, int, int]]]] = []
    extents = (math.inf, -math.inf, math.inf, -math.inf)
    for step in range(steps):
        entries: list[tuple[float, tuple[tuple[float, float], ...], tuple[int, int, int]]] = []
        for node in body_nodes:
            rotated = _rotated_vertices(node.vertices, -step * step_angle)
            entries.extend(_node_faces(node, rotated, sin_pitch, cos_pitch, texture, scene.material_diffuses, sampling))
        for _, points, _ in entries:
            for px, up in points:
                extents = (
                    min(extents[0], px),
                    max(extents[1], px),
                    min(extents[2], up),
                    max(extents[3], up),
                )
        step_faces.append(entries)
    scale, origin_cx, origin_cy = _canvas_transform(extents, canvas_px)
    ss = SUPERSAMPLE
    frames: list[pygame.Surface] = []
    for entries in step_faces:
        canvas = pygame.Surface((canvas_px * ss, canvas_px * ss), pygame.SRCALPHA)
        for _depth, points, color in sorted(entries, key=lambda e: -e[0]):  # 远→近
            points_px = [((origin_cx + px * scale) * ss, (origin_cy - up * scale) * ss) for px, up in points]
            pygame.draw.polygon(canvas, color, points_px)
            pygame.draw.polygon(canvas, color, points_px, 1)  # 同色描边封相邻面缝隙
        if canvas.get_size() != (canvas_px, canvas_px):
            canvas = pygame.transform.smoothscale(canvas, (canvas_px, canvas_px))
        frames.append(canvas)
    return tuple(frames)


def nearest_heading_frame(frames: tuple[pygame.Surface, ...], heading: int) -> pygame.Surface | None:
    """朝向选帧（2.21）：精确桶命中直取；缺桶（帧集不全）取环形最近可用桶回退
    （无跳帧口径——DOD 相邻桶回退）。空帧集返回 None（调用方回退静态卡路径）。

    全量帧集（HEADING_STEPS 张，官方 .ase 预渲染常态）与 ``frames[heading % len]``
    逐字节等价；回退分支只覆盖部分帧集（旧缓存/异常烘焙）的防御路径。"""
    if not frames:
        return None
    index = heading % HEADING_STEPS
    if index < len(frames):
        return frames[index]
    for offset in range(1, HEADING_STEPS):
        left = (index - offset) % HEADING_STEPS
        right = (index + offset) % HEADING_STEPS
        if left < len(frames):
            return frames[left]
        if right < len(frames):
            return frames[right]
    return frames[0]


def mech_shadow_surface(size_px: int) -> pygame.Surface:
    """程序化半透明椭圆脚影（宽 = size_px，高 = 45%）：渲染层 blit 在精灵之下。"""
    height = max(1, int(size_px * SHADOW_HEIGHT_RATIO))
    surface = pygame.Surface((size_px, height), pygame.SRCALPHA)
    pygame.draw.ellipse(surface, (*SHADOW_COLOR, SHADOW_ALPHA), surface.get_rect())
    return surface


# ── W5 行走动画：轨迹采样 + 相位网格烘焙（纯函数，无 pygame 依赖）──────────────

WALK_PHASE_COUNT = 8  # 每步态周期烘焙相位数（需求 FR-2.3 ≥4；D1：2 的幂取模零除法）


def sample_track(track: AseAnimTrack, tick: int) -> AseTrackSample:
    """最近样本采样（二分查找）：首前取首、尾后取尾、等距取左。纯函数。

    预烘焙离散帧语义（设计 D2）：相位 tick 取最近样本，运行时零插值。"""
    samples = track.samples
    ticks = [s.tick for s in samples]
    index = bisect.bisect_left(ticks, tick)
    if index == 0:
        return samples[0]
    if index == len(samples):
        return samples[-1]
    before, after = samples[index - 1], samples[index]
    if tick - before.tick <= after.tick - tick:
        return before
    return after


def node_matrix(pos: tuple[float, ...], rot: tuple[float, ...]) -> tuple[tuple[float, ...], ...]:
    """平移 + 轴角（axis x,y,z + 弧度角，Rodrigues）→ 4×4 齐次变换矩阵。纯函数。

    零轴（退化）按恒等旋转处理（官方文件静止关节可能出 0 0 0 0 样本）。"""
    ax, ay, az, angle = rot[0], rot[1], rot[2], rot[3]
    length = math.sqrt(ax * ax + ay * ay + az * az)
    if length <= 1e-9:
        return ((1.0, 0.0, 0.0, pos[0]), (0.0, 1.0, 0.0, pos[1]), (0.0, 0.0, 1.0, pos[2]), (0.0, 0.0, 0.0, 1.0))
    ux, uy, uz = ax / length, ay / length, az / length
    cos_a, sin_a = math.cos(angle), math.sin(angle)
    t = 1.0 - cos_a
    return (
        (t * ux * ux + cos_a, t * ux * uy - sin_a * uz, t * ux * uz + sin_a * uy, pos[0]),
        (t * ux * uy + sin_a * uz, t * uy * uy + cos_a, t * uy * uz - sin_a * ux, pos[1]),
        (t * ux * uz - sin_a * uy, t * uy * uz + sin_a * ux, t * uz * uz + cos_a, pos[2]),
        (0.0, 0.0, 0.0, 1.0),
    )


def _rigid_inverse(m: tuple[tuple[float, ...], ...]) -> tuple[tuple[float, ...], ...]:
    """刚体变换逆（旋转正交 → 转置 + −Rᵀt；node_matrix 产出恒满足前提）。"""
    tx, ty, tz = m[0][3], m[1][3], m[2][3]
    return (
        (m[0][0], m[1][0], m[2][0], -(m[0][0] * tx + m[1][0] * ty + m[2][0] * tz)),
        (m[0][1], m[1][1], m[2][1], -(m[0][1] * tx + m[1][1] * ty + m[2][1] * tz)),
        (m[0][2], m[1][2], m[2][2], -(m[0][2] * tx + m[1][2] * ty + m[2][2] * tz)),
        (0.0, 0.0, 0.0, 1.0),
    )


def _mat_mul(a: tuple[tuple[float, ...], ...], b: tuple[tuple[float, ...], ...]) -> tuple[tuple[float, ...], ...]:
    """4×4 矩阵乘 a·b。"""
    return tuple(tuple(sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)) for i in range(4))


def _apply(m: tuple[tuple[float, ...], ...], v: tuple[float, float, float]) -> tuple[float, float, float]:
    """矩阵变换顶点（齐次 w=1，取 xyz）。"""
    return (
        m[0][0] * v[0] + m[0][1] * v[1] + m[0][2] * v[2] + m[0][3],
        m[1][0] * v[0] + m[1][1] * v[1] + m[1][2] * v[2] + m[1][3],
        m[2][0] * v[0] + m[2][1] * v[1] + m[2][2] * v[2] + m[2][3],
    )


def bake_walk_mesh_phases(
    scene: AseScene, phases: int = WALK_PHASE_COUNT
) -> tuple[tuple[AseMeshNode, ...], ...] | None:
    """AseScene → phases 组相位网格（层级骨架 delta，设计 D3）。

    ASE 语义（官方 MadcatWalk/FallForward 实测 + 标准导出口径）：*NODE_TM = 世界
    绑定矩阵；*TM_ANIMATION 轨迹样本 = 父相对空间；蒙皮网格经 *NODE_PARENT 挂接。

    - 逐节点世界矩阵 W(node,t) = W(parent,t) × L(node,t) 链式合成（memo 递归）；
      L(t)：pos/rot 轨迹齐备 → 样本矩阵；单轨迹 → 缺维用 rel0（= W_p(0)⁻¹·W_j(0)
      父相对绑定）对应分量补齐；无轨迹 → rel0（静态关节随父刚体运动）；
    - delta = W(node,t)·W(node,t₀)⁻¹（t₀ = 首 tick = 绑定姿态；根 TM_POS ≡ 首
      pos 样本实测留痕）→ 世界绑定顶点右乘 delta；
    - 历史 bug 留痕：同名配对 + re .search 左most 归属曾致全轨迹误归 joint_root
      → 恒等空转、walk/Fall 相位零位移（T3-5 终审轮修正）；
    - 合成 fixture（网格节点自带双轨迹、无父链）行为不变（delta = M(t)·M(t₀)⁻¹）；
    - 相位 tick = first + span·p/phases（p=0..phases-1），最近样本采样；
    - 输出复用 AseMeshNode（顶点替换，面/UV/节点名不变）。"""
    animation = scene.animation
    if animation is None or animation.last_tick <= animation.first_tick:
        return None
    tracks: dict[str, dict[str, AseAnimTrack]] = {}
    for track in animation.tracks:
        tracks.setdefault(track.node_name, {})[track.kind] = track
    static_tm = {j.name: j for j in scene.joints}
    parent_of = {j.name: j.parent for j in scene.joints}
    base = animation.first_tick
    base_world = {name: node_matrix(j.pos, j.rot) for name, j in static_tm.items()}
    # 父相对绑定矩阵 rel0（缺轨迹维度回退源；根关节 = 世界静态矩阵）。
    rel0 = {
        name: (
            _mat_mul(_rigid_inverse(base_world[j.parent]), base_world[name])
            if j.parent in static_tm
            else base_world[name]
        )
        for name, j in static_tm.items()
    }

    def _local(name: str, tick: int) -> tuple[tuple[float, ...], ...]:
        own = tracks.get(name) or {}
        pos_t, rot_t = own.get("pos"), own.get("rot")
        if pos_t is not None and rot_t is not None:
            return node_matrix(sample_track(pos_t, tick).value, sample_track(rot_t, tick).value)
        if rot_t is not None:  # 仅旋转：绑定平移（rel0 平移列）× 样本旋转
            return _mat_mul(
                _translation_m(_translation_of(rel0[name])),
                node_matrix((0.0, 0.0, 0.0), sample_track(rot_t, tick).value),
            )
        if pos_t is not None:  # 仅平移：样本平移 × 绑定旋转（rel0 去平移列）
            r0 = rel0[name]
            bottom = (0.0, 0.0, 0.0, 1.0)
            rot_only = tuple(tuple(v if ci < 3 else 0.0 for ci, v in enumerate(row)) for row in r0[:3]) + (bottom,)
            sample = sample_track(pos_t, tick).value
            pos3 = (sample[0], sample[1], sample[2])
            return _mat_mul(_translation_m(pos3), rot_only)
        return rel0[name]

    def _world(name: str, tick: int, memo: dict[str, tuple[tuple[float, ...], ...]]) -> tuple[tuple[float, ...], ...]:
        if name in memo:
            return memo[name]
        matrix = _local(name, tick)
        parent = parent_of.get(name, "")
        if parent in static_tm:
            matrix = _mat_mul(_world(parent, tick, memo), matrix)
        memo[name] = matrix
        return matrix

    base_memo: dict[str, tuple[tuple[float, ...], ...]] = {}
    phase_groups: list[tuple[AseMeshNode, ...]] = []
    span = animation.last_tick - base
    for phase in range(phases):
        tick = base + span * phase // phases
        memo: dict[str, tuple[tuple[float, ...], ...]] = {}
        nodes: list[AseMeshNode] = []
        for node in scene.nodes:
            if node.name not in static_tm:
                nodes.append(node)  # 无 TM 信息节点（合成兼容）：恒等（FR-6.5 静态件不动）
                continue
            w_tick = _world(node.name, tick, memo)
            w_base = _world(node.name, base, base_memo)
            delta = _mat_mul(w_tick, _rigid_inverse(w_base))
            vertices = tuple(_apply(delta, v) for v in node.vertices)
            nodes.append(AseMeshNode(node.name, vertices, node.faces, node.uvs, node.face_uvs))
        phase_groups.append(tuple(nodes))
    return tuple(phase_groups)


def _translation_of(matrix: tuple[tuple[float, ...], ...]) -> tuple[float, float, float]:
    """取矩阵平移列（bind rel0 平移分量）。"""
    return matrix[0][3], matrix[1][3], matrix[2][3]


def _translation_m(pos: tuple[float, float, float]) -> tuple[tuple[float, ...], ...]:
    """纯平移矩阵。"""
    return (
        (1.0, 0.0, 0.0, pos[0]),
        (0.0, 1.0, 0.0, pos[1]),
        (0.0, 0.0, 1.0, pos[2]),
        (0.0, 0.0, 0.0, 1.0),
    )
