"""真 3D 场景渲染（T3 波，docs/TRUE3D_DESIGN_20261209.md §4）。

moderngl 场景层 + pygame-ce 窗口/输入/音频保留（设计 §3 技术选型）；经典 2.5D
renderer.py 零改动并存（回归锚定）。

- ``GLScene``：上下文获取（T3-0）——pygame OPENGL 窗口优先（真实视频驱动），失败
  回退 standalone（CI llvmpipe/EGL 软渲染），全败 → None（优雅降级，AudioBus 先例）；
- ``TerrainMesh``（T3-1）：顶点级连续高程网格（41×41 顶点 = 相邻 4 tile 平滑高程
  均值，与 2D ``_corner_elevation`` 同语义——2D/3D 观感对齐锚点）；坡面连续 =
  网格天然属性（设计 §1 目标）；``height_at`` 双线性采样（相机贴地/单位摆放消费）；
- 地形管线（T3-1）：官方纹理（biome grass 裁块 + cement 道路）+ Lambert 方向光
  （环境光 0.55 + 漫反射 0.45，首版从简——设计 §1 非目标）。

OpenGL 4.1 上限（macOS/Metal 转译）：仅用 4.1 内 API（设计 §7 风险对策）。
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np

from pymc2.domain.elevation import ElevationGrid
from pymc2.presentation.mech3d import WU_TO_PX, MechMesh3D

if TYPE_CHECKING:
    import moderngl as _moderngl
    import pygame

    from pymc2.presentation.camera3d import Camera3D

CLEAR_COLOR = (0.16, 0.25, 0.14, 1.0)  # 清屏底色（草绿基调，地形接管前占位）

# ---- A3 纹理超分（T6-2）：≤128px 源 ×4 smoothscale——4K 无马赛克（裁决留痕 §8 T6-2）----
_SUPERSAMPLE_MAX_SOURCE_PX = 128  # 源尺寸门控（官方 base/txm/overlay/水帧/贴花/sprite 全命中）
_SUPERSAMPLE_FACTOR = 4  # 64→256：4× 纹素密度（mipmap 三线性链不变）
_SUPERSAMPLE_MAX_UPLOAD_PX = 4096  # 上传上限（防极端放大——128×4=512 域内恒真，防御口径）

TERRAIN_TILE_PX = 32  # tile 世界边长（逻辑层 TILE_SIZE_PX 口径；避免 domain 导入链）
ELEVATION_STEP_PX = 16.0  # 1 高程级世界高（renderer.py 同常量，浮点口径）
# T5-8 官方标定（Data/Cameras/Cameras.fit 直源 + Camera.cpp:266-268/2965-2977）：
# 方向 = (cos(yaw+45°), sin(yaw+45°), sin(pitch°)) **不归一**（官方 dot 语义），
# yaw=-61.25 / pitch=22.5；亮度 = intensity×light(0xff) + ambient(0x1f)——
# getLightRed(intensity) 直源（intensity≤0 → 纯 ambient）。平地 = 0.122+0.357 ≈ 0.48。
TERRAIN_LIGHT_DIR = (0.9601, -0.2798, 0.3827)
TERRAIN_AMBIENT = 31.0 / 255.0
TERRAIN_DIFFUSE = 1.0
# R3 机甲环境光（观感调优，非官方直源——如实留痕）：机甲 flat 法线背光面在
# 地形环境光 0.12 下近全黑（MadcatRGB 深蓝底几乎不可见）；MC2 官方单位在
# Direct3D 场景光下通体可见（mc2_screenbusy_scene.jpg 目检）。0.45 = 背光面
# 可辨细节、向光面 1.45 峰值不过曝的折中；机甲批独立程序，不影响地形光照。
MECH_AMBIENT = 0.45
SHADOW_ALPHA = 63.0 / 255.0  # T5-6 物影 alpha（官方 argb 0x3f000000——tgl.cpp:3079）

_TERRAIN_VERTEX_SHADER = """
#version 330
in vec3 in_position;
in vec3 in_normal;
in vec2 in_uv;
in float in_shadow;
uniform mat4 u_mvp;
uniform mat4 u_model;
out vec2 v_uv;
out vec3 v_normal;
out float v_shadow;
out vec3 v_world;
void main() {
    v_uv = in_uv;
    v_normal = in_normal;
    v_shadow = in_shadow;
    // A1 世界位透传（地形 program = identity；机甲 program = model matrix）——
    // 深度图采样（light_view_proj 世界域）消费；decor/shadow FS 不读 v_world。
    v_world = (u_model * vec4(in_position, 1.0)).xyz;
    gl_Position = u_mvp * vec4(in_position, 1.0);
}
"""

_TERRAIN_FRAGMENT_SHADER = """
#version 330
in vec2 v_uv;
in vec3 v_normal;
in float v_shadow;
in vec3 v_world;
uniform sampler2D u_texture;
uniform vec3 u_light_dir;
uniform float u_ambient;
uniform float u_diffuse;
uniform float u_shadow_on;
uniform float u_shadow_texel;
uniform mat4 u_light_mvp;
uniform sampler2D u_shadow_map;
out vec4 frag_color;

// A1 深度图采样（3×3 PCF）：reference = NDC z → depth 0..1；bias 0.002
// = 深度域 6 世界 px（texel 2.4px × 45° 坡高误差 ~0.0007 depth——余量 8×）。
float shadow_sample(vec3 world) {
    vec4 lc = u_light_mvp * vec4(world, 1.0);
    vec3 proj = lc.xyz / lc.w;
    vec2 uv = proj.xy * 0.5 + 0.5;
    if (uv.x < 0.0 || uv.x > 1.0 || uv.y < 0.0 || uv.y > 1.0 || proj.z < -1.0 || proj.z > 1.0) {
        return 0.0;
    }
    float reference = proj.z * 0.5 + 0.5;
    float occluded = 0.0;
    for (int y = -1; y <= 1; ++y) {
        for (int x = -1; x <= 1; ++x) {
            float d = texture(u_shadow_map, uv + vec2(float(x), float(y)) * u_shadow_texel).r;
            occluded += (reference - 0.002 > d) ? 1.0 : 0.0;
        }
    }
    return occluded / 9.0;
}

void main() {
    vec3 normal = normalize(v_normal);
    float lambert = max(dot(normal, normalize(u_light_dir)), 0.0);
    // T5-2 官方阴影钳制（quad.cpp:788-792 直源）：shadow && intensity>0.2 → 0.2
    // A1 动态影子同口径融合：max(官方烘焙旗标, 深度图采样)——官方字节仍权威，
    // 动态丘陵影同钳制值叠加（无双重变暗——同一 clamp 域）。
    float shadow = clamp(v_shadow, 0.0, 1.0);
    if (u_shadow_on > 0.5) {
        shadow = max(shadow, shadow_sample(v_world));
    }
    lambert = mix(lambert, min(lambert, 0.2), shadow);
    vec4 tex = texture(u_texture, v_uv);
    // alpha 透传（T5-1c-2：txm 叠加 pass 消费；SOLID pass blend 关闭时无影响）
    frag_color = vec4(tex.rgb * (u_ambient + u_diffuse * lambert), tex.a);
}
"""

_DEPTH_VERTEX_SHADER = """
#version 330
in vec3 in_position;
uniform mat4 u_mvp;
out float v_depth;
void main() {
    gl_Position = u_mvp * vec4(in_position, 1.0);
    v_depth = gl_Position.z / gl_Position.w * 0.5 + 0.5;
}
"""

# 深度编码进 f4 颜色附件（gl_FragCoord.z 直出）——llvmpipe 深度纹理着色器
# 采样恒 0（写入正常、readback 伪通过，CI 实测留痕 2026-12-15）；颜色纹理
# 采样路径与普通纹理一致，双栈行为统一。背景 clear = 1.0（最远 = 无遮挡）。
_DEPTH_FRAGMENT_SHADER = """
#version 330
in float v_depth;
out vec4 frag_color;
void main() {
    frag_color = vec4(v_depth, 0.0, 0.0, 1.0);
}
"""

_DECOR_FRAGMENT_SHADER = """
#version 330
in vec2 v_uv;
uniform sampler2D u_texture;
uniform float u_ambient;
out vec4 frag_color;
void main() {
    vec4 tex = texture(u_texture, v_uv);
    // T5-3 alpha test 口径：alpha < 0.5 丢弃（树缘镂空——无混合排序问题，
    // 深度写入正确遮挡）；剩余像素原色直出（官方 sprite 预烘焙光照，u_ambient=1）。
    if (tex.a < 0.5) {
        discard;
    }
    frag_color = vec4(tex.rgb * u_ambient, tex.a);
}
"""

# W12 后处理链（A2：全屏 pass 开关化——缺省关，存量渲染逐字节恒等）。
# 全屏 quad 顶点（三 pass 共用——HUD NDC quad 同构造式，UV 顶行对齐 v=1）。
_POST_VERTEX_SHADER = """
#version 330
in vec2 in_position;
in vec2 in_uv;
out vec2 v_uv;
void main() {
    v_uv = in_uv;
    gl_Position = vec4(in_position, 0.0, 1.0);
}
"""

# pass1 亮部提取：luma 阈值 0.7（scene 亮源——弹丸 bolt/爆炸粒子/雪原高光）。
_POST_BRIGHT_SHADER = """
#version 330
in vec2 v_uv;
uniform sampler2D u_scene;
out vec4 frag_color;
void main() {
    vec3 c = texture(u_scene, v_uv).rgb;
    float luma = dot(c, vec3(0.299, 0.587, 0.114));
    frag_color = vec4(c * step(0.7, luma), 1.0);
}
"""

# pass2 高斯 9-tap（u_direction = (1/w, 0) 水平 / (0, 1/h) 垂直——单 program 双向复用）。
_POST_BLUR_SHADER = """
#version 330
in vec2 v_uv;
uniform sampler2D u_scene;
uniform vec2 u_direction;
out vec4 frag_color;
void main() {
    float weights[5] = float[](0.227027, 0.1945946, 0.1216216, 0.054054, 0.016216);
    vec3 acc = texture(u_scene, v_uv).rgb * weights[0];
    for (int i = 1; i < 5; i++) {
        vec2 off = u_direction * float(i);
        acc += texture(u_scene, v_uv + off).rgb * weights[i];
        acc += texture(u_scene, v_uv - off).rgb * weights[i];
    }
    frag_color = vec4(acc, 1.0);
}
"""

# pass3 合成：scene + bloom×strength → Reinhard 截断式 tone mapping（c/(1+c)——
# RGBA8 域内近似 HDR 压制高光断层；gamma 2.2 往返零改动 = 原色域近似直通）。
_POST_COMPOSITE_SHADER = """
#version 330
in vec2 v_uv;
uniform sampler2D u_scene;
uniform sampler2D u_bloom;
uniform float u_strength;
out vec4 frag_color;
void main() {
    vec3 c = texture(u_scene, v_uv).rgb + texture(u_bloom, v_uv).rgb * u_strength;
    c = c / (1.0 + c);
    frag_color = vec4(c, 1.0);
}
"""

_SHADOW_FRAGMENT_SHADER = """
#version 330
in vec2 v_uv;
uniform sampler2D u_texture;
uniform float u_shadow_alpha;
out vec4 frag_color;
void main() {
    // T5-6 物影：纯黑 × 剪影纹理 alpha（官方 argb 0x3f000000——tgl.cpp:3079
    // 黑 alpha 0x3f=63/255；影子网格 BITMAP 镂空剪影，实心白底 alpha=1 直通）。
    float a = texture(u_texture, v_uv).a * u_shadow_alpha;
    frag_color = vec4(0.0, 0.0, 0.0, a);
}
"""

_WATER_VERTEX_SHADER = """#version 330
in vec3 in_position;
in vec3 in_normal;
in vec2 in_uv;
in float in_alpha;
uniform mat4 u_mvp;
uniform float u_wave_z;
out vec2 v_uv;
out vec3 v_normal;
out float v_alpha;
void main() {
    v_uv = in_uv;
    v_normal = in_normal;
    v_alpha = in_alpha;
    gl_Position = u_mvp * vec4(in_position + vec3(0.0, 0.0, u_wave_z), 1.0);
}
"""

_WATER_FRAGMENT_SHADER = """
#version 330
in vec2 v_uv;
in vec3 v_normal;
in float v_alpha;
uniform sampler2D u_texture;
uniform vec3 u_light_dir;
uniform float u_ambient;
uniform float u_diffuse;
uniform float u_alpha;
out vec4 frag_color;
void main() {
    vec3 normal = normalize(v_normal);
    float lambert = max(dot(normal, normalize(u_light_dir)), 0.0);
    vec3 tex = texture(u_texture, v_uv).rgb;
    frag_color = vec4(tex * (u_ambient + u_diffuse * lambert), u_alpha * v_alpha);
}
"""

_DECAL_FRAGMENT_SHADER = """
#version 330
in vec2 v_uv;
in vec3 v_normal;
uniform sampler2D u_texture;
uniform vec3 u_light_dir;
uniform float u_ambient;
uniform float u_diffuse;
out vec4 frag_color;
void main() {
    vec3 normal = normalize(v_normal);
    float lambert = max(dot(normal, normalize(u_light_dir)), 0.0);
    vec4 tex = texture(u_texture, v_uv);
    frag_color = vec4(tex.rgb * (u_ambient + u_diffuse * lambert), tex.a);
}
"""

_FLAT_VERTEX_SHADER = """
#version 330
in vec3 in_position;
uniform mat4 u_mvp;
void main() {
    gl_Position = u_mvp * vec4(in_position, 1.0);
}
"""

_FLAT_FRAGMENT_SHADER = """
#version 330
uniform vec4 u_color;
out vec4 frag_color;
void main() {
    frag_color = u_color;
}
"""

_HUD_VERTEX_SHADER = """
#version 330
in vec2 in_position;
in vec2 in_uv;
out vec2 v_uv;
void main() {
    v_uv = in_uv;
    gl_Position = vec4(in_position, 0.0, 1.0);
}
"""

_HUD_FRAGMENT_SHADER = """
#version 330
in vec2 v_uv;
uniform sampler2D u_texture;
out vec4 frag_color;
void main() {
    frag_color = texture(u_texture, v_uv);
}
"""


def light_view_proj(
    world_min: tuple[float, float],
    world_max: tuple[float, float],
    max_z: float,
    light_dir: tuple[float, float, float],
    *,
    pad: float = 64.0,
    pad_z: float = 200.0,
) -> np.ndarray:
    """A1 方向光正交深度图矩阵（view×proj 合成；column-major 上传口径同 Camera3D）。

    **逐轴紧致光视锥**：场景 8 角投影到光系 right/up 轴分别取包络 + pad。
    首版两轴共用 XY 半对角——地面沿光系 up 轴被压缩 ~20×（v texel ≈ 20 世界
    px、平地深度梯度 0.0019/texel 吃穿 0.002 bias → 受光区 PCF 误判半影，
    实测留痕 2026-12-15）；紧致后 v texel ≈ 0.7px、梯度降 ~30×，bias 裕度
    充足且深度精度同步提升。
    eye = 中心沿 +L ×distance（**光侧**——深度沿光线递增：遮挡物浅、接收面
    深，shader ``reference > stored`` 判据直读）；near/far = 角点 z_view 域
    ± pad_z。"""
    light = np.asarray(light_dir, dtype=np.float64)
    light = light / float(np.linalg.norm(light))
    center = np.array(
        [
            (world_min[0] + world_max[0]) / 2.0,
            (world_min[1] + world_max[1]) / 2.0,
            max_z / 2.0,
        ],
        dtype=np.float64,
    )
    right = np.cross(light, np.array([0.0, 0.0, 1.0]))
    right = right / float(np.linalg.norm(right))
    up = np.cross(right, light)
    corners = np.array(
        [(x, y, z) for x in (world_min[0], world_max[0]) for y in (world_min[1], world_max[1]) for z in (0.0, max_z)],
        dtype=np.float64,
    )
    rel = corners - center
    u_half = float(np.max(np.abs(rel @ right))) + pad
    v_half = float(np.max(np.abs(rel @ up))) + pad
    distance = 1500.0
    eye = center + light * distance
    look = -light
    z_views = light @ (corners - eye).T  # 各角点 z_view = light·(p−eye)（负 = 眼前）
    near = float(-np.max(z_views)) - pad_z  # 最浅角点（靠光侧）
    far = float(-np.min(z_views)) + pad_z
    view = np.identity(4, dtype=np.float64)
    view[0, 0:3] = right
    view[1, 0:3] = up
    view[2, 0:3] = -look
    view[0, 3] = -float(right @ eye)
    view[1, 3] = -float(up @ eye)
    view[2, 3] = float(look @ eye)
    view[3, 3] = 1.0
    proj = np.zeros((4, 4), dtype=np.float64)
    proj[0, 0] = 1.0 / u_half
    proj[1, 1] = 1.0 / v_half
    proj[2, 2] = -2.0 / (far - near)
    proj[2, 3] = -(far + near) / (far - near)
    proj[3, 3] = 1.0
    return (proj @ view).astype(np.float32)


def _video_driver() -> str:
    """当前 SDL 视频驱动名（dummy = 无显示面环境，GL 窗口上下文不可用）。"""
    return os.environ.get("SDL_VIDEODRIVER", "")


class _ShadowPass:
    """A1 深度图 pass 资源（f4 颜色编码深度 FBO + 地形深度 VAO）。

    深度编码进 f4 颜色纹理（_DEPTH_FRAGMENT_SHADER gl_FragCoord 直出口径）——
    llvmpipe 深度纹理着色器采样恒 0（写入正常、readback 伪通过，CI 实测留痕
    2026-12-15）；颜色纹理采样路径与普通纹理一致，GL 4.1 Metal / mesa llvmpipe
    双栈行为统一。构造失败（驱动缺 f4 纹理）→ 上层置 None → u_shadow_on=0
    优雅降级（GLScene 降级先例）。深度图内容 = 地形高度场 only（机甲/装饰
    官方 blob 物影链保留——零双重变暗）。"""

    def __init__(self, ctx: _moderngl.Context, size: int = 1024) -> None:
        self.program = ctx.program(vertex_shader=_DEPTH_VERTEX_SHADER, fragment_shader=_DEPTH_FRAGMENT_SHADER)
        self.texture = ctx.texture((size, size), 1, dtype="f4")
        self.texture.filter = (0x2600, 0x2600)  # GL_NEAREST（f4 线性滤波可滤性栈间不保证）
        # 深度 renderbuffer 仅服务 pass 内最近片元裁决（陡坡 tile 光视投影重叠——
        # 无深度测试后写覆盖前写 = 影子错）；不可采样（零栈间分歧）。
        self.fbo = ctx.framebuffer(
            color_attachments=[self.texture], depth_attachment=ctx.depth_renderbuffer((size, size))
        )
        self.size = size
        self.texel = 1.0 / float(size)
        self.light_vp: np.ndarray | None = None
        self.grass_vao: _moderngl.VertexArray | None = None
        self.road_vao: _moderngl.VertexArray | None = None

    def release_vaos(self) -> None:
        """深度 VAO 释放（upload_terrain 重建口径——program/纹理/FBO 持久复用）。"""
        if self.grass_vao is not None:
            self.grass_vao.release()
            self.grass_vao = None
        if self.road_vao is not None:
            self.road_vao.release()
            self.road_vao = None


@dataclass
class _PostChain:
    """W12 后处理链（A2）：scene → 亮部提取 → 双向高斯模糊 → Reinhard 合成。

    bloom 双半分辨率 FBO（宽高各 ÷2）ping-pong；fullscreen quad VAO 三 pass
    共用（HUD NDC quad 同构造式）。缺省 None = 关（render_post 零操作）。"""

    bright_program: _moderngl.Program
    blur_program: _moderngl.Program
    composite_program: _moderngl.Program
    vao: _moderngl.VertexArray
    bloom_a: _moderngl.Framebuffer
    bloom_b: _moderngl.Framebuffer
    out_fbo: _moderngl.Framebuffer

    def release(self) -> None:
        self.bloom_a.release()
        self.bloom_b.release()
        self.out_fbo.release()


def _color_texture(fbo: _moderngl.Framebuffer) -> _moderngl.Texture:
    """post 链采样源取色附件（texture 附件构造——Renderbuffer 不可 use/采样，
    mypy union 收窄守卫）。"""
    import moderngl

    texture = fbo.color_attachments[0]
    assert isinstance(texture, moderngl.Texture)
    return texture


class GLScene:
    """moderngl 上下文持有者：T3-0 骨架（清屏 + 尺寸管理），后续阶段挂载管线。"""

    def __init__(self, ctx: _moderngl.Context, size: tuple[int, int], *, standalone: bool) -> None:
        self.ctx = ctx  # moderngl.Context（运行时局部导入；mypy 走 TYPE_CHECKING 类型）
        self.size = size
        self.standalone = standalone
        self._terrain: _TerrainBatch | None = None  # T3-1 地形批（upload_terrain 注入）
        self._mech: _MechBatch | None = None  # T3-2 机甲批（upload_mech 注入）
        self._water: _WaterBatch | None = None  # T3-3 水面批（upload_terrain 注入）
        self._decals: list[_DecalBatch] = []  # T3-3 贴花批（upload_decal 追加，环队裁剪）
        self._decor_batches: list[_DecorBatch] = []  # T5-3 静态对象批（upload_decorations 注入）
        self._shadow_batches: list[_DecorBatch] = []  # T5-6 物影批（upload_shadows 注入）
        self._mech_shadow_program: _moderngl.Program | None = (
            None  # T5-7 机甲影共享 program（render_mech_shadows 惰性建）
        )
        self._terrain_mesh: TerrainMesh | None = None  # 贴花贴地采样（upload_terrain 注入）
        self._decal_program: _moderngl.Program | None = None  # 贴花 program（惰性建）
        self._flat_program: _moderngl.Program | None = None  # billboard program（惰性建）
        self._hud: _HudBatch | None = None  # T3-4 HUD 正交叠加（upload_hud 注入）
        self._cursor: _CursorBatch | None = None  # T3-4 光标 sprite（upload_cursor 注入）
        self._shadow: _ShadowPass | None = None  # A1 深度图 pass（upload_terrain 惰性建）
        self._shadow_drawn = False  # A1 本帧深度图是否已绘制（render_frame 复位）
        self._terrain_shadow_sampling = True  # A1 地形 fragment 采样开关（upload_terrain 注入）
        # A3 纹理超分场景级开关（env PYMC2_TEXTURE_SUPERSAMPLE=0 回退对照）
        self.texture_supersample = os.environ.get("PYMC2_TEXTURE_SUPERSAMPLE", "1") != "0"
        # W6 昼夜光照参数（set_light_params 帧级注入；缺省官方标定恒等——存量零改动）：
        # ambient_scale 乘到各 batch u_ambient（夜暗/闪电白升）；light_dir 随太阳仰角
        # 演化（z=sin(altitude)——影子方向/lambert 联动；shadow map 光向保持静态留痕）。
        self._light_dir: tuple[float, float, float] = TERRAIN_LIGHT_DIR
        self._ambient_scale = 1.0
        ctx.viewport = (0, 0, size[0], size[1])
        # standalone（CI/无头）无 screen 默认帧缓冲 → 离屏 FBO 承载渲染与 readback；
        # 真实窗口路径直绘 screen（moderngl 5.13 无 Framebuffer.blit——API 实测留痕）。
        # W12：texture 附件（simple_framebuffer 的 Renderbuffer 附件不可采样——
        # post 链 composite pass 需采样 scene 色，实测留痕）。
        self._fbo = self._build_scene_fbo(size, 0)
        # W12 后处理链（A2，缺省关——存量渲染逐字节恒等）：set_postprocess 开启。
        self.postprocess_enabled = False
        self._post: _PostChain | None = None
        self._blur_vao: _moderngl.VertexArray | None = None
        self._composite_vao: _moderngl.VertexArray | None = None
        self._bloom_strength = 0.35
        self.msaa_samples = 0  # 0 = 关；4 = MSAA（scene FBO samples，创建失败回 0 留痕）

    def _build_scene_fbo(self, size: tuple[int, int], samples: int) -> _moderngl.Framebuffer:
        """scene 离屏 FBO（texture 色附件可采样 + 深度 renderbuffer）。

        samples>0 → MSAA texture（moderngl Texture samples 参数）；创建失败
        → samples=0 回退（软渲/旧驱动常态——功能零损失）。"""
        try:
            texture = self.ctx.texture(size, 4, samples=samples) if samples > 0 else self.ctx.texture(size, 4)
            texture.filter = (0x2601, 0x2601)  # GL_LINEAR/GL_LINEAR（post 采样平滑）
            depth = (
                self.ctx.depth_renderbuffer(size, samples=samples) if samples > 0 else self.ctx.depth_renderbuffer(size)
            )
            return self.ctx.framebuffer(color_attachments=[texture], depth_attachment=depth)
        except Exception:  # noqa: BLE001 - samples 不支持 → 关档回退
            self.msaa_samples = 0
            texture = self.ctx.texture(size, 4)
            texture.filter = (0x2601, 0x2601)
            return self.ctx.framebuffer(color_attachments=[texture], depth_attachment=self.ctx.depth_renderbuffer(size))

    def _build_post_fbo(self, size: tuple[int, int]) -> _moderngl.Framebuffer:
        """post 链中间/输出 FBO（texture 色附件，无深度——全屏 quad 不做深度测试）。

        simple_framebuffer 的 Renderbuffer 附件不可 use()/采样（实测留痕
        2026-12-27）——blur 循环与 composite 输入均需 texture 绑定。"""
        texture = self.ctx.texture(size, 4)
        texture.filter = (0x2601, 0x2601)
        return self.ctx.framebuffer(color_attachments=[texture])

    @classmethod
    def create(cls, size: tuple[int, int], *, surface: pygame.Surface | None = None) -> GLScene | None:
        """上下文获取：真实驱动 → pygame OPENGL 窗口上下文；dummy/失败 → standalone
        回退（CI 软渲染）；全败 → None（调用方回退经典 2.5D 渲染器，恒等）。"""
        import moderngl

        ctx: _moderngl.Context | None = None
        standalone = False
        if surface is not None and _video_driver() != "dummy":
            try:
                ctx = moderngl.create_context()  # 当前 SDL 窗口已带 OPENGL flag
            except Exception:  # noqa: BLE001 - 驱动/驱动栈缺失降级 standalone
                ctx = None
        if ctx is None:
            # CI/无头：软渲染 backend 链——无参默认（glx/CGL）→ EGL(mesa headless) →
            # OSMesa（纯软渲）；全败 → None（调用方回退经典 2.5D 渲染器，恒等）。
            # glcontext 实测：backend 需 str 名（无 "default"，None 也不容忍）→ 无参
            # create_standalone_context() 与具名 backend 分两条调用路径。
            try:
                ctx = moderngl.create_standalone_context()
                standalone = True
            except Exception:  # noqa: BLE001 - 默认 backend 不可用，继续具名链
                ctx = None
            for backend in ("egl", "osmesa"):
                if ctx is not None:
                    break
                try:
                    # moderngl stub 把 **extra 全标注为 dict（怪癖）；文档口径 backend=str
                    ctx = moderngl.create_context(standalone=True, backend=backend)  # type: ignore[arg-type]
                    standalone = True
                except Exception:  # noqa: BLE001 - 该 backend 不可用，尝试下一个
                    ctx = None
            if ctx is None:
                return None
        return cls(ctx, size, standalone=standalone)

    # ---------------------------------------------------------------- 纹理

    def create_texture_from_surface(self, surface: object, *, supersample: bool | None = None) -> _moderngl.Texture:
        """pygame Surface → GL 纹理（RGB、翻转 Y——GL 原点左下；REPEAT 支持平铺）。

        A3 纹理超分（T6-2）：≤128px 源（官方 base/txm tile/overlay/水帧/贴花/
        单位 sprite）×4 smoothscale 上传——4K 下 64px tile 无马赛克；资产零入库
        （运行时插值，不改 pak/txm 内容）、色调不变（smoothscale 无色彩偏移）。
        burnin 1536²/biome 1024² 整图跳过（本身高清）；HUD/光标走
        _create_sprite_texture 不经此处。``supersample`` 显式覆盖场景级开关
        （env ``PYMC2_TEXTURE_SUPERSAMPLE=0`` 回退对照）。图集 UV 不变式：UV
        归一化 + 64px 口径半纹素内缩——放大后实际半纹素 4× 更小、内缩裕度更大。"""
        import pygame

        assert isinstance(surface, pygame.Surface)
        rgba_surface = surface.convert_alpha()
        effective = self.texture_supersample if supersample is None else supersample
        if effective:
            width, height = rgba_surface.get_size()
            # 门控 = 自动判定护栏（默认不大图）；显式 supersample=True = 操作者
            # 覆盖（图集 64px 低清 tile 拼合语义确定——T6-2 e2e 实测留痕）。
            auto_ok = (
                max(width, height) <= _SUPERSAMPLE_MAX_SOURCE_PX
                and max(width, height) * _SUPERSAMPLE_FACTOR <= _SUPERSAMPLE_MAX_UPLOAD_PX
            )
            if auto_ok or supersample is True:
                rgba_surface = pygame.transform.smoothscale(
                    rgba_surface, (width * _SUPERSAMPLE_FACTOR, height * _SUPERSAMPLE_FACTOR)
                )
        rgba = pygame.image.tobytes(rgba_surface, "RGBA")
        np_rgba = np.frombuffer(rgba, dtype=np.uint8).reshape(rgba_surface.get_height(), rgba_surface.get_width(), 4)
        flipped = np.flipud(np_rgba).copy()  # GL 纹理原点左下
        texture = self.ctx.texture((rgba_surface.get_width(), rgba_surface.get_height()), 4, flipped.tobytes())
        texture.repeat_x = texture.repeat_y = True  # 地形平铺（T3-1 grass/cement 口径）
        # mipmap + 三线性：掠射角缩小采样无 mipmap → moiré 条带伪影（实测留痕）
        texture.build_mipmaps()
        texture.filter = (0x2703, 0x2703)  # GL_LINEAR_MIPMAP_LINEAR / GL_LINEAR_MIPMAP_LINEAR
        return texture

    # ---------------------------------------------------------------- 地形管线

    def upload_terrain(
        self,
        mesh: TerrainMesh,
        grass_surface: object,
        road_surface: object,
        *,
        water_surfaces: tuple[object, ...] = (),
        water_alpha: float = 0.7,
        water_plane_z: float = 0.0,
        water_alpha_depth_px: float = 0.0,
        water_alpha_levels: tuple[float, float, float] = (63.0 / 255.0, 175.0 / 255.0, 1.0),
        grass_continuous: bool = False,
        grass_uv_per_tile: float = 0.125,
        grass_uv_origin: tuple[float, float] = (0.0, 0.0),
        atlas_surface: object | None = None,
        uv_rects: tuple[np.ndarray | None, np.ndarray | None] | None = None,
        road_alpha: bool = False,
        terrain_shadow_sampling: bool = True,
    ) -> None:
        """地形纹理 + 网格 VAO 上传（T3-1：草地/道路双纹理分批 draw）。

        T3-3 水面：mesh.water_tiles 非空且 water_surfaces 提供水纹帧池 → 水面
        VAO（半透明 pass；quad.cpp:453-457 水面独立于地形纹理的 pass 口径）。
        水面平面高由 render_water(wave_z) 传入的 water_wave_z 计算值锚定。
        T4-5：water_plane_z/water_alpha_depth_px 供逐顶点三档渐变烘焙
        （alphaDepth≤0 退化全 1.0 = 旧全局口径恒等）。

        T5-1c-2 真链：atlas_surface 提供时**道路/overlay 子集**换用 txm 图集
        纹理（road_alpha=True → 渲染走 alpha 叠加 pass，透明区透出草地底图；
        quad.cpp:290 直源），uv_rects = (grass_rects, road_rects) per-tile UV
        （None = 该子集走默认/连续 UV）。
        T5-11：grass_uv_per_tile/origin = burnin 全图 UV 口径（每 tile
        1/tiles_per_side + crop 偏移——continuous 分支消费）。
        T6-1：terrain_shadow_sampling=False → 地形 fragment 关深度图采样
        （官方 pak 会话：burnin 已烘焙官方影语义，实时影叠加破坏 T5-11 观感
        ——实测大面积过暗留痕；程序化地形无烘焙 → 采样开启补位）。机甲侧
        采样独立（受影 = 官方「机甲采样地形光」语义等价，两会话均开）。"""
        grass = self.create_texture_from_surface(grass_surface)
        # 图集显式强制超分：atlas = 64px 低清 tile 预拼合（512px 级）——尺寸门控
        # 会把它误判为高清整图跳过（T6-2 e2e 实测留痕）；tile 低清语义确定。
        road = self.create_texture_from_surface(
            atlas_surface if atlas_surface is not None else road_surface,
            supersample=True if atlas_surface is not None else None,
        )
        program = self.ctx.program(vertex_shader=_TERRAIN_VERTEX_SHADER, fragment_shader=_TERRAIN_FRAGMENT_SHADER)
        grass_rects, road_rects = uv_rects if uv_rects is not None else (None, None)
        grass_vao, grass_pos_buf, grass_idx_buf = self._build_tile_vao(
            program,
            mesh,
            road=False,
            grass_continuous=grass_continuous,
            uv_per_tile=grass_uv_per_tile,
            uv_origin=grass_uv_origin,
            uv_rects=grass_rects,
        )
        # 0-tile 子集跳过建 VAO（GL Buffer 不允许空——实测留痕）。
        road_vao, road_pos_buf, road_idx_buf = (
            self._build_tile_vao(program, mesh, road=True, uv_rects=road_rects)
            if mesh.tile_count(road=True)
            else (None, None, None)
        )
        self._terrain = _TerrainBatch(
            program=program,
            grass_vao=grass_vao,
            road_vao=road_vao,
            grass_texture=grass,
            road_texture=road,
            grass_tile_count=mesh.tile_count(road=False),
            road_tile_count=mesh.tile_count(road=True),
            road_alpha=road_alpha,
        )
        self._terrain_mesh = mesh
        self._terrain_shadow_sampling = terrain_shadow_sampling
        self._refresh_shadow_pass(mesh, grass_pos_buf, grass_idx_buf, road_pos_buf, road_idx_buf)
        self._water = self._build_water_batch(
            mesh,
            water_surfaces,
            water_alpha,
            water_plane_z=water_plane_z,
            water_alpha_depth_px=water_alpha_depth_px,
            water_alpha_levels=water_alpha_levels,
        )

    def _refresh_shadow_pass(
        self,
        mesh: TerrainMesh,
        grass_pos_buf: _moderngl.Buffer,
        grass_idx_buf: _moderngl.Buffer,
        road_pos_buf: _moderngl.Buffer | None,
        road_idx_buf: _moderngl.Buffer | None,
    ) -> None:
        """A1 深度图 pass 惰性构建/刷新（upload_terrain 调用——重建时 VAO 换绑）。

        light_vp 逐次重算（mesh 尺寸/最高点变化——2.18 crater 重建同链）；深度
        VAO 只绑 in_position + 索引（light program 无其余 attribute）。构造
        失败 → _shadow=None（u_shadow_on=0 降级，永不抛错）。"""
        if self._shadow is None:
            try:
                self._shadow = _ShadowPass(self.ctx)
            except Exception:  # noqa: BLE001 - 驱动缺深度纹理降级（GLScene 降级先例）
                self._shadow = None
                return
        pass_ = self._shadow
        pass_.release_vaos()
        max_z = float(np.max(mesh.heights))
        pass_.light_vp = light_view_proj(
            (0.0, 0.0),
            (mesh.tiles * TERRAIN_TILE_PX, mesh.tiles * TERRAIN_TILE_PX),
            max_z,
            TERRAIN_LIGHT_DIR,
        )
        pass_.grass_vao = self.ctx.vertex_array(
            pass_.program, [(grass_pos_buf, "3f", "in_position")], index_buffer=grass_idx_buf
        )
        if road_pos_buf is not None and road_idx_buf is not None:
            pass_.road_vao = self.ctx.vertex_array(
                pass_.program, [(road_pos_buf, "3f", "in_position")], index_buffer=road_idx_buf
            )

    def _build_water_batch(
        self,
        mesh: TerrainMesh,
        water_surfaces: tuple[object, ...],
        water_alpha: float,
        *,
        water_plane_z: float = 0.0,
        water_alpha_depth_px: float = 0.0,
        water_alpha_levels: tuple[float, float, float] = (63.0 / 255.0, 175.0 / 255.0, 1.0),
    ) -> _WaterBatch | None:
        """水面批构造（0 tile / 0 帧池 → None，调用方回退无水面渲染）。

        逐顶点 alpha（T4-5 三档渐变）随批烘焙：plane/depth 为静态水面参数
        （quad.cpp 用 Terrain::waterElevation 静态值判档，非逐帧波面）。"""
        if mesh.water_tile_count() == 0 or not water_surfaces:
            return None
        import moderngl

        program = self.ctx.program(vertex_shader=_WATER_VERTEX_SHADER, fragment_shader=_WATER_FRAGMENT_SHADER)
        count = mesh.water_tile_count()
        positions = mesh.water_positions(plane_z=0.0)  # 平面高经 u_wave_z 统一注入
        normals = np.tile(np.array([[0.0, 0.0, 1.0]], dtype=np.float32), (count * 4, 1))
        alphas = mesh.water_alphas(water_plane_z, water_alpha_depth_px, *water_alpha_levels)
        vao = self.ctx.vertex_array(
            program,
            [
                (self.ctx.buffer(positions), "3f", "in_position"),
                (self.ctx.buffer(normals), "3f", "in_normal"),
                (self.ctx.buffer(mesh.water_uvs()), "2f", "in_uv"),
                (self.ctx.buffer(alphas), "1f", "in_alpha"),
            ],
            index_buffer=self.ctx.buffer(mesh.water_indices()),
        )
        textures = tuple(self.create_texture_from_surface(surface) for surface in water_surfaces)
        self.ctx.disable(moderngl.CULL_FACE)
        return _WaterBatch(program=program, vao=vao, textures=textures, tile_count=count, alpha=water_alpha)

    def render_water(self, camera: Camera3D, plane_z: float, wave_z: float, *, frame: int = 0) -> None:
        """水面绘制（T3-3：固定高平面 + 全局 frameCos 波动——quad.cpp:459/488 口径；
        帧池纹理循环 = 2D water_frame 同源观感）。plane_z/wave_z 由 water_wave_z 供。"""
        batch = self._water
        if batch is None:
            return
        import moderngl

        # 水面 = 半透明 pass（quad.cpp:753-756 MC2_DRAWALPHA）：深度测试开 + 不写
        # 深度（translucent 不占 z——后序机甲/贴花不被水面深度遮挡）。
        self.ctx.disable(moderngl.CULL_FACE)
        self.ctx.enable(moderngl.DEPTH_TEST)
        self.ctx.depth_mask = False  # type: ignore[attr-defined]  # moderngl stub 缺声明（运行时存在）
        self.ctx.enable(moderngl.BLEND)
        self.ctx.blend_func = moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA
        mvp = camera.proj_matrix() @ camera.view_matrix()
        u_mvp = batch.program["u_mvp"]
        assert isinstance(u_mvp, moderngl.Uniform)
        u_mvp.write(mvp.T.astype(np.float32).tobytes())
        for name, value in (
            ("u_wave_z", plane_z + wave_z),
            ("u_light_dir", self._light_dir),
            ("u_ambient", TERRAIN_AMBIENT * self._ambient_scale),
            ("u_diffuse", TERRAIN_DIFFUSE),
            ("u_alpha", batch.alpha),
        ):
            uniform = batch.program[name]
            assert isinstance(uniform, moderngl.Uniform)
            uniform.value = value
        batch.textures[frame % len(batch.textures)].use(0)
        batch.vao.render(self.ctx.TRIANGLES, vertices=batch.tile_count * 6)
        self.ctx.disable(moderngl.BLEND)

    def _build_tile_vao(
        self,
        program: _moderngl.Program,
        mesh: TerrainMesh,
        *,
        road: bool,
        grass_continuous: bool = False,
        uv_per_tile: float = 0.125,
        uv_origin: tuple[float, float] = (0.0, 0.0),
        uv_rects: np.ndarray | None = None,
    ) -> tuple[_moderngl.VertexArray, _moderngl.Buffer, _moderngl.Buffer]:
        """单纹理 tile 集 VAO（road=True 取道路 tile 子集；顶点数据网格级共享）。

        grass_continuous（T5-1b）：草地走整图连续 UV（uv_per_tile=0.125——每 8
        tile 重复一次大图；T5-11 burnin 全图 = 1/tiles_per_side + uv_origin
        crop 偏移）；道路保持每 tile 平铺（cement 单块纹理）；
        uv_rects（T5-1c-2 图集链）优先级最高。
        返回 (vao, position_buffer, index_buffer)——A1 深度图 VAO 复用同源
        Buffer（独立 light program 不能复用主 program VAO——moderngl VAO 绑
        program 口径）。"""
        positions = mesh.quad_positions(road=road)
        normals = mesh.quad_normals(road=road)
        uvs = mesh.quad_uvs(
            road=road,
            continuous=grass_continuous and not road,
            uv_per_tile=uv_per_tile,
            uv_origin=uv_origin,
            uv_rects=uv_rects,
        )
        # 本版 moderngl 的 _vertex_array 不自动包装 numpy 数组（实测 AttributeError.mglo）
        # → 顶点/索引统一显式建 Buffer。
        positions_buffer = self.ctx.buffer(positions)
        index_buffer = self.ctx.buffer(mesh.quad_indices(road=road))
        vao = self.ctx.vertex_array(
            program,
            [
                (positions_buffer, "3f", "in_position"),
                (self.ctx.buffer(normals), "3f", "in_normal"),
                (self.ctx.buffer(uvs), "2f", "in_uv"),
                (self.ctx.buffer(mesh.quad_shadows(road=road)), "1f", "in_shadow"),
            ],
            index_buffer=index_buffer,
        )
        return vao, positions_buffer, index_buffer

    # ---------------------------------------------------------------- 机甲管线

    def upload_mech(self, mesh: MechMesh3D, texture_surface: object) -> None:
        """机甲网格 + 贴图上传（T3-2：walk 相位组 = 逐相位 upload_mech_phases）。"""
        import moderngl

        texture = self.create_texture_from_surface(texture_surface)
        program = self.ctx.program(vertex_shader=_TERRAIN_VERTEX_SHADER, fragment_shader=_TERRAIN_FRAGMENT_SHADER)
        # 机甲无地形阴影旗标 → in_shadow 零 buffer（shader attribute 完整性）
        zeros = np.zeros(len(mesh.uvs), dtype=np.float32)
        vao = self.ctx.vertex_array(
            program,
            [
                (self.ctx.buffer(mesh.positions), "3f", "in_position"),
                (self.ctx.buffer(mesh.normals), "3f", "in_normal"),
                (self.ctx.buffer(mesh.uvs), "2f", "in_uv"),
                (self.ctx.buffer(zeros), "1f", "in_shadow"),
            ],
            index_buffer=self.ctx.buffer(mesh.indices),
        )
        self.ctx.disable(moderngl.CULL_FACE)  # 与 render_terrain 同状态管理
        self._mech = _MechBatch(program=program, vao=vao, texture=texture, face_count=mesh.face_count)

    def render_mech(
        self,
        camera: Camera3D,
        position: tuple[float, float],
        heading_deg: float,
        z: float = 0.0,
        pitch_deg: float = 0.0,
        roll_deg: float = 0.0,
    ) -> None:
        """机甲绘制（T3-2：实时任意角 yaw 旋转 model matrix——mech3d.cpp:2503
        ``EulerAngles(0, rotation, 0)`` 语义；position 贴地 z 由调用方 height_at 供）。

        heading 约定与 2D mesh_render 一致：0=面北，北→东顺时针（model rotZ(−heading)）。
        roll_deg（波4）：局部 Y 轴侧倾（Hit 左/右向受击姿态——官方 HitLeft/Right 语义）。"""
        batch = self._mech
        if batch is None:
            return
        import moderngl

        # 机甲 = 不透明 pass：深度测试开（地形遮挡沉入地下部分——原版 Fall 末相位
        # 「单帧贴地」观感语义，mech.h MECH_GESTURE_FALLEN_F）+ 写深度。
        self.ctx.disable(moderngl.CULL_FACE)
        self.ctx.enable(moderngl.DEPTH_TEST)
        self.ctx.depth_mask = True  # type: ignore[attr-defined]  # moderngl stub 缺声明（运行时存在）
        model = _mech_model_matrix(position, heading_deg, z, pitch_deg=pitch_deg, roll_deg=roll_deg)
        mvp = camera.proj_matrix() @ camera.view_matrix() @ model
        u_mvp = batch.program["u_mvp"]
        assert isinstance(u_mvp, moderngl.Uniform)
        u_mvp.write(mvp.T.astype(np.float32).tobytes())
        for name, value in (
            ("u_light_dir", self._light_dir),
            ("u_ambient", MECH_AMBIENT * self._ambient_scale),  # R3 机甲环境光 × 昼夜因子
            ("u_diffuse", TERRAIN_DIFFUSE),
        ):
            uniform = batch.program[name]
            assert isinstance(uniform, moderngl.Uniform)
            uniform.value = value
        self._apply_shadow_uniforms(batch.program, model)  # A1：机甲受丘陵影（世界位采样）
        batch.texture.use(0)
        batch.vao.render(self.ctx.TRIANGLES, vertices=batch.face_count * 3)

    # ---------------------------------------------------------------- 效果层（T3-3）

    def upload_decorations(self, batches: tuple) -> None:
        """静态对象批上传（T5-3：官方 ASE 交叉 quad + alpha 纹理，per 纹理合批）。

        协议 = decor3d.DecorationBatch（positions/normals/uvs/indices/texture）；
        重复调用整体重建（_ensure_decorations 惰性建一次口径）。"""
        import moderngl

        self.release_decorations()
        for batch in batches:
            texture = self.create_texture_from_surface(batch.texture)
            program = self.ctx.program(vertex_shader=_TERRAIN_VERTEX_SHADER, fragment_shader=_DECOR_FRAGMENT_SHADER)
            zeros = np.zeros(len(batch.uvs), dtype=np.float32)  # 无地形阴影旗标（attribute 完整性）
            vao = self.ctx.vertex_array(
                program,
                [
                    (self.ctx.buffer(batch.positions), "3f", "in_position"),
                    (self.ctx.buffer(batch.normals), "3f", "in_normal"),
                    (self.ctx.buffer(batch.uvs), "2f", "in_uv"),
                    (self.ctx.buffer(zeros), "1f", "in_shadow"),
                ],
                index_buffer=self.ctx.buffer(batch.indices),
            )
            self._decor_batches.append(
                _DecorBatch(program=program, vao=vao, texture=texture, face_count=int(len(batch.indices) // 3))
            )
        self.ctx.disable(moderngl.CULL_FACE)

    def release_decorations(self) -> None:
        """装饰批 GL 资源释放（重建/关闭口径）。"""
        for batch in self._decor_batches:
            batch.vao.release()
            batch.texture.release()
            batch.program.release()
        self._decor_batches.clear()

    def upload_shadows(self, batches: tuple) -> None:
        """物影批上传（T5-6：影子网格 + 剪影纹理，协议同 DecorationBatch shadow=True）。"""
        import moderngl

        self.release_shadows()
        for batch in batches:
            texture = self.create_texture_from_surface(batch.texture)
            program = self.ctx.program(vertex_shader=_TERRAIN_VERTEX_SHADER, fragment_shader=_SHADOW_FRAGMENT_SHADER)
            zeros = np.zeros(len(batch.uvs), dtype=np.float32)  # in_shadow attribute 完整性
            vao = self.ctx.vertex_array(
                program,
                [
                    (self.ctx.buffer(batch.positions), "3f", "in_position"),
                    (self.ctx.buffer(batch.normals), "3f", "in_normal"),
                    (self.ctx.buffer(batch.uvs), "2f", "in_uv"),
                    (self.ctx.buffer(zeros), "1f", "in_shadow"),
                ],
                index_buffer=self.ctx.buffer(batch.indices),
            )
            self._shadow_batches.append(
                _DecorBatch(program=program, vao=vao, texture=texture, face_count=int(len(batch.indices) // 3))
            )
        self.ctx.disable(moderngl.CULL_FACE)

    def release_shadows(self) -> None:
        """物影批 GL 资源释放（重建/关闭口径）。"""
        for batch in self._shadow_batches:
            batch.vao.release()
            batch.texture.release()
            batch.program.release()
        self._shadow_batches.clear()

    def render_decoration_shadows(self, camera: Camera3D) -> None:
        """物影绘制（T5-6：blend 黑 alpha 63/255——官方 tgl.cpp:3079 argb 0x3f000000；
        深度测试开（贴地地形遮挡）+ 深度写关（不参与遮挡——本体批随后覆盖）；
        u_mvp 一次写入，无光照（纯黑直绘）。"""
        import moderngl

        if not self._shadow_batches:
            return
        self.ctx.disable(moderngl.CULL_FACE)
        self.ctx.enable(moderngl.BLEND)
        self.ctx.enable(moderngl.DEPTH_TEST)
        self.ctx.depth_mask = False  # type: ignore[attr-defined]  # moderngl stub 缺声明（运行时存在）
        mvp = camera.proj_matrix() @ camera.view_matrix()
        payload = mvp.T.astype(np.float32).tobytes()
        for batch in self._shadow_batches:
            u_mvp = batch.program["u_mvp"]
            assert isinstance(u_mvp, moderngl.Uniform)
            u_mvp.write(payload)
            u_alpha = batch.program["u_shadow_alpha"]
            assert isinstance(u_alpha, moderngl.Uniform)
            u_alpha.value = SHADOW_ALPHA
            batch.texture.use(0)
            batch.vao.render(self.ctx.TRIANGLES, vertices=batch.face_count * 3)
        self.ctx.disable(moderngl.BLEND)
        self.ctx.depth_mask = True  # type: ignore[attr-defined]

    def render_mech_shadows(self, camera: Camera3D, batches: tuple) -> None:
        """机甲物影逐帧绘制（T5-7：官方 mechShape->RenderShadows(true)——mech3d.cpp:2848
        自身网格 Blinn 投射，同物影 argb 0x3f000000 口径）。

        动态路径：batches = decor3d._merge_shadow_instances 逐帧产出（机甲位姿/
        朝向随时变化——upload_mech 每帧上传同风格）；program 共享缓存，buffer/VAO/
        纹理逐帧建释（≤10 机甲量级，预算内）。"""
        import moderngl

        if not batches:
            return
        if self._mech_shadow_program is None:
            self._mech_shadow_program = self.ctx.program(
                vertex_shader=_TERRAIN_VERTEX_SHADER, fragment_shader=_SHADOW_FRAGMENT_SHADER
            )
        program = self._mech_shadow_program
        self.ctx.disable(moderngl.CULL_FACE)
        self.ctx.enable(moderngl.BLEND)
        self.ctx.enable(moderngl.DEPTH_TEST)
        self.ctx.depth_mask = False  # type: ignore[attr-defined]  # moderngl stub 缺声明（运行时存在）
        mvp = camera.proj_matrix() @ camera.view_matrix()
        payload = mvp.T.astype(np.float32).tobytes()
        for batch in batches:
            zeros = np.zeros(len(batch.uvs), dtype=np.float32)
            vao = self.ctx.vertex_array(
                program,
                [
                    (self.ctx.buffer(batch.positions), "3f", "in_position"),
                    (self.ctx.buffer(batch.normals), "3f", "in_normal"),
                    (self.ctx.buffer(batch.uvs), "2f", "in_uv"),
                    (self.ctx.buffer(zeros), "1f", "in_shadow"),
                ],
                index_buffer=self.ctx.buffer(batch.indices),
            )
            texture = self.create_texture_from_surface(batch.texture)
            u_mvp = program["u_mvp"]
            assert isinstance(u_mvp, moderngl.Uniform)
            u_mvp.write(payload)
            u_alpha = program["u_shadow_alpha"]
            assert isinstance(u_alpha, moderngl.Uniform)
            u_alpha.value = SHADOW_ALPHA
            texture.use(0)
            vao.render(self.ctx.TRIANGLES, vertices=int(len(batch.indices)))
            vao.release()
            texture.release()
        self.ctx.disable(moderngl.BLEND)
        self.ctx.depth_mask = True  # type: ignore[attr-defined]

    def render_decorations(self, camera: Camera3D) -> None:
        """静态对象绘制（T5-3：alpha test 无混合——深度写入正确遮挡，无排序需求）。"""
        import moderngl

        if not self._decor_batches:
            return
        self.ctx.disable(moderngl.CULL_FACE)
        self.ctx.enable(moderngl.DEPTH_TEST)
        self.ctx.depth_mask = True  # type: ignore[attr-defined]  # moderngl stub 缺声明（运行时存在）
        mvp = camera.proj_matrix() @ camera.view_matrix()
        payload = mvp.T.astype(np.float32).tobytes()
        for batch in self._decor_batches:
            u_mvp = batch.program["u_mvp"]
            assert isinstance(u_mvp, moderngl.Uniform)
            u_mvp.write(payload)
            u_ambient = batch.program["u_ambient"]
            assert isinstance(u_ambient, moderngl.Uniform)
            u_ambient.value = 1.0 * self._ambient_scale  # 原色直出（官方 sprite 预烘焙）× 昼夜因子
            batch.texture.use(0)
            batch.vao.render(self.ctx.TRIANGLES, vertices=batch.face_count * 3)

    def upload_decal(
        self,
        texture_surface: object,
        center: tuple[float, float],
        size_px: float,
        rotation_deg: float = 0.0,
    ) -> None:
        """地面贴花上传（crater.cpp:202-267 口径：4 角点各自 getTerrainElevation
        贴地弯折 + OppRotate 旋转；顶点布局同机甲按面展开——直接 6 顶点无索引）。"""
        mesh = self._terrain_mesh
        if mesh is None:
            return
        if self._decal_program is None:
            self._decal_program = self.ctx.program(
                vertex_shader=_TERRAIN_VERTEX_SHADER, fragment_shader=_DECAL_FRAGMENT_SHADER
            )
        program = self._decal_program
        half = size_px / 2.0
        angle = math.radians(rotation_deg)
        cos_a, sin_a = math.cos(angle), math.sin(angle)
        vertices: list[tuple[float, float, float, float, float]] = []
        for corner_u, corner_v in ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 0.0), (1.0, 1.0), (0.0, 1.0)):
            dx, dy = (-half if corner_u == 0.0 else half, -half if corner_v == 0.0 else half)
            rx = dx * cos_a - dy * sin_a
            ry = dx * sin_a + dy * cos_a
            wx, wy = center[0] + rx, center[1] + ry
            z = mesh.height_at(wx, wy) + 0.5  # +0.5px 防 z-fight（贴花浮于地表）
            vertices.append((wx, wy, z, corner_u, corner_v))
        data = np.asarray(vertices, dtype=np.float32)
        vao = self.ctx.vertex_array(
            program,
            [
                (self.ctx.buffer(np.ascontiguousarray(data[:, 0:3])), "3f", "in_position"),
                (self.ctx.buffer(np.tile(np.array([[0.0, 0.0, 1.0]], dtype=np.float32), (6, 1))), "3f", "in_normal"),
                (self.ctx.buffer(np.ascontiguousarray(data[:, 3:5])), "2f", "in_uv"),
                (self.ctx.buffer(np.zeros(6, dtype=np.float32)), "1f", "in_shadow"),  # 贴花无地形阴影旗标
            ],
        )
        texture = self.create_texture_from_surface(texture_surface)
        self._decals.append(_DecalBatch(program=program, vao=vao, texture=texture, vertex_count=6))
        max_decals = 64  # 环队容量（crater.cpp MAX_FOOTPRINTS=64 口径）
        if len(self._decals) > max_decals:
            stale = self._decals.pop(0)
            stale.vao.release()
            stale.texture.release()

    def render_decals(self, camera: Camera3D) -> None:
        """贴花绘制（alpha blend + Lambert；无贴花零操作）。

        深度测试开 + 不写深度（quad.cpp:290-299 MC2_ISCRATERS 属地形 alpha pass）；
        贴花顶点 height_at+0.5 抬升防 z-fight。"""
        import moderngl

        for batch in self._decals:
            self.ctx.disable(moderngl.CULL_FACE)
            self.ctx.enable(moderngl.DEPTH_TEST)
            self.ctx.depth_mask = False  # type: ignore[attr-defined]  # moderngl stub 缺声明（运行时存在）
            self.ctx.enable(moderngl.BLEND)
            self.ctx.blend_func = moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA
            mvp = camera.proj_matrix() @ camera.view_matrix()
            u_mvp = batch.program["u_mvp"]
            assert isinstance(u_mvp, moderngl.Uniform)
            u_mvp.write(mvp.T.astype(np.float32).tobytes())
            for name, value in (
                ("u_light_dir", self._light_dir),
                ("u_ambient", TERRAIN_AMBIENT * self._ambient_scale),
                ("u_diffuse", TERRAIN_DIFFUSE),
            ):
                uniform = batch.program[name]
                assert isinstance(uniform, moderngl.Uniform)
                uniform.value = value
            batch.texture.use(0)
            batch.vao.render(self.ctx.TRIANGLES, vertices=batch.vertex_count)
        if self._decals:
            self.ctx.disable(moderngl.BLEND)

    def render_billboard(
        self,
        camera: Camera3D,
        position: tuple[float, float, float],
        size_px: float,
        color: tuple[float, float, float, float] = (1.0, 1.0, 0.4, 1.0),
    ) -> None:
        """粒子 billboard 绘制（MC2_ISEFFECTS bucket 口径：相机面向 alpha 面片——
        CPU 相机 right/up 基构造 quad；弹丸 tracer 首版纯色）。
        position = 世界坐标（含贴地 z，调用方 height_at 供）。"""
        import moderngl

        if self._flat_program is None:
            self._flat_program = self.ctx.program(
                vertex_shader=_FLAT_VERTEX_SHADER, fragment_shader=_FLAT_FRAGMENT_SHADER
            )
        program = self._flat_program
        _look, up, right = camera.basis()  # 同包相机基（billboard 面向口径）
        half = size_px / 2.0
        px, py, pz = position
        corners = [
            (
                px - right[0] * half - up[0] * half,
                py - right[1] * half - up[1] * half,
                pz - right[2] * half - up[2] * half,
            ),
            (
                px + right[0] * half - up[0] * half,
                py + right[1] * half - up[1] * half,
                pz + right[2] * half - up[2] * half,
            ),
            (
                px + right[0] * half + up[0] * half,
                py + right[1] * half + up[1] * half,
                pz + right[2] * half + up[2] * half,
            ),
            (
                px - right[0] * half + up[0] * half,
                py - right[1] * half + up[1] * half,
                pz - right[2] * half + up[2] * half,
            ),
        ]
        data = np.asarray(
            [corners[0], corners[1], corners[2], corners[0], corners[2], corners[3]], dtype=np.float32
        )  # 两三角 0-1-2 / 0-2-3（6 顶点直绘，无索引）
        buffer = self.ctx.buffer(data)
        vao = self.ctx.vertex_array(program, [(buffer, "3f", "in_position")])
        # 特效 pass：深度测试开（山体遮挡）+ 不写深度（MC2_ISEFFECTS alpha 口径）。
        self.ctx.disable(moderngl.CULL_FACE)
        self.ctx.enable(moderngl.DEPTH_TEST)
        self.ctx.depth_mask = False  # type: ignore[attr-defined]  # moderngl stub 缺声明（运行时存在）
        self.ctx.enable(moderngl.BLEND)
        self.ctx.blend_func = moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA
        mvp = camera.proj_matrix() @ camera.view_matrix()
        u_mvp = program["u_mvp"]
        assert isinstance(u_mvp, moderngl.Uniform)
        u_mvp.write(mvp.T.astype(np.float32).tobytes())
        u_color = program["u_color"]
        assert isinstance(u_color, moderngl.Uniform)
        u_color.value = color
        vao.render(self.ctx.TRIANGLES, vertices=6)
        self.ctx.disable(moderngl.BLEND)
        vao.release()
        buffer.release()

    # ---------------------------------------------------------------- HUD/光标叠加（T3-4）

    def _create_sprite_texture(self, surface: object) -> _moderngl.Texture:
        """pygame Surface → CLAMP GL 纹理（RGBA 直源——HUD/光标 sprite 不平铺）。"""
        import pygame

        assert isinstance(surface, pygame.Surface)
        rgba = pygame.image.tobytes(surface.convert_alpha(), "RGBA")
        np_rgba = np.frombuffer(rgba, dtype=np.uint8).reshape(surface.get_height(), surface.get_width(), 4)
        flipped = np.flipud(np_rgba).copy()  # GL 纹理原点左下
        texture = self.ctx.texture((surface.get_width(), surface.get_height()), 4, flipped.tobytes())
        texture.repeat_x = texture.repeat_y = False  # CLAMP（sprite 语义）
        texture.filter = (0x2601, 0x2601)  # GL_LINEAR/GL_LINEAR
        return texture

    def upload_hud(self, hud_surface: object) -> None:
        """HUD 面板上传（屏幕空间全幅 2D 纹理——设计 §3 v1 全量上传口径）。

        NDC quad 直接 CPU 构造（全幅 (−1,−1)-(1,1)）；纹理 alpha 直通（blend）。"""

        program = self.ctx.program(vertex_shader=_HUD_VERTEX_SHADER, fragment_shader=_HUD_FRAGMENT_SHADER)
        # UV 轴向钉：纹理 flipud 上传 → v=1 = 表面顶行 = NDC y=+1（屏幕顶）——
        # quad UV 必须反向指派（首版直配 uv(0,0)@顶 = 垂直镜像，实测留痕）
        quad = np.asarray(
            [
                (-1.0, 1.0, 0.0, 1.0),
                (1.0, 1.0, 1.0, 1.0),
                (1.0, -1.0, 1.0, 0.0),
                (-1.0, 1.0, 0.0, 1.0),
                (1.0, -1.0, 1.0, 0.0),
                (-1.0, -1.0, 0.0, 0.0),
            ],
            dtype=np.float32,
        )
        vao = self.ctx.vertex_array(
            program,
            [
                (self.ctx.buffer(np.ascontiguousarray(quad[:, 0:2])), "2f", "in_position"),
                (self.ctx.buffer(np.ascontiguousarray(quad[:, 2:4])), "2f", "in_uv"),
            ],
        )
        texture = self._create_sprite_texture(hud_surface)
        self._hud = _HudBatch(program=program, vao=vao, texture=texture)

    def render_hud(self) -> None:
        """HUD 绘制（场景之后：blend + 全幅 quad；无 HUD 零操作）。"""
        batch = self._hud
        if batch is None:
            return
        import moderngl

        self.ctx.disable(moderngl.DEPTH_TEST | moderngl.CULL_FACE)
        self.ctx.enable(moderngl.BLEND)
        self.ctx.blend_func = moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA
        batch.texture.use(0)
        batch.vao.render(self.ctx.TRIANGLES, vertices=6)
        self.ctx.disable(moderngl.BLEND)

    def upload_cursor(self, cursor_surface: object, size: tuple[float, float], hotspot: tuple[float, float]) -> None:
        """光标 sprite 上传（cursors.fit 口径：Width/Height 尺寸 + HotSpot 热点）。"""

        program = self.ctx.program(vertex_shader=_HUD_VERTEX_SHADER, fragment_shader=_HUD_FRAGMENT_SHADER)
        texture = self._create_sprite_texture(cursor_surface)
        # NDC quad（UV 全幅）；位置 Buffer 逐帧经 render_cursor 重写（单 32px quad，
        # 软渲染可承受——避免逐帧重建 Buffer 对象）。
        positions = self.ctx.buffer(np.zeros((6, 2), dtype=np.float32))
        vao = self.ctx.vertex_array(
            program,
            [
                (positions, "2f", "in_position"),
                (
                    self.ctx.buffer(
                        np.asarray(
                            [(0.0, 1.0), (1.0, 1.0), (1.0, 0.0), (0.0, 1.0), (1.0, 0.0), (0.0, 0.0)], dtype=np.float32
                        )
                    ),
                    "2f",
                    "in_uv",
                ),
            ],
        )
        self._cursor = _CursorBatch(
            program=program, vao=vao, positions=positions, texture=texture, size=size, hotspot=hotspot
        )

    def render_cursor(self, screen_x: float, screen_y: float) -> None:
        """光标绘制（热点对齐：sprite 左上角 = 光标位 − hotspot；cursors.fit 口径）。"""
        batch = self._cursor
        if batch is None:
            return
        import moderngl

        width, height = self.size
        w_px, h_px = batch.size
        left = screen_x - batch.hotspot[0]
        top = screen_y - batch.hotspot[1]
        # NDC：屏幕 y 下向 → GL y 上向翻转
        x0 = left / width * 2.0 - 1.0
        x1 = (left + w_px) / width * 2.0 - 1.0
        y1 = 1.0 - top / height * 2.0  # 屏幕上边 → NDC 高 y
        y0 = 1.0 - (top + h_px) / height * 2.0
        quad = np.asarray([(x0, y1), (x1, y1), (x1, y0), (x0, y1), (x1, y0), (x0, y0)], dtype=np.float32)
        batch.positions.write(quad.tobytes())
        self.ctx.disable(moderngl.DEPTH_TEST | moderngl.CULL_FACE)
        self.ctx.enable(moderngl.BLEND)
        self.ctx.blend_func = moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA
        batch.texture.use(0)
        batch.vao.render(self.ctx.TRIANGLES, vertices=6)
        self.ctx.disable(moderngl.BLEND)

    def render_terrain(self, camera: Camera3D) -> None:
        """地形绘制（T3-1：mvp = proj×view；Lambert 方向光；未上传零操作）。"""
        batch = self._terrain
        if batch is None:
            return
        import moderngl

        # 显式状态：地形 = 深度写入 pass（后续机甲/贴花 z-buffer 遮蔽依赖——原版
        # quad.cpp 地形 pass 写深度；关剔除（部分 backend 驱动默认态不可假设——
        # POINTS 探针实证三角形全被剔除，本地 Metal 4.1 转译栈留痕）。
        self.ctx.disable(moderngl.CULL_FACE)
        self.ctx.enable(moderngl.DEPTH_TEST)
        self.ctx.depth_mask = True  # type: ignore[attr-defined]  # moderngl stub 缺声明（运行时存在）
        mvp = camera.proj_matrix() @ camera.view_matrix()
        # mypy：Program.__getitem__ 返回 Uniform 联合类型 → isinstance 收窄（stub 口径）
        u_mvp = batch.program["u_mvp"]
        assert isinstance(u_mvp, moderngl.Uniform)
        u_mvp.write(mvp.T.astype(np.float32).tobytes())  # column-major 上传口径
        for name, value in (
            ("u_light_dir", self._light_dir),
            ("u_ambient", TERRAIN_AMBIENT * self._ambient_scale),
            ("u_diffuse", TERRAIN_DIFFUSE),
        ):
            uniform = batch.program[name]
            assert isinstance(uniform, moderngl.Uniform)
            uniform.value = value
        self._apply_shadow_uniforms(
            batch.program, np.identity(4, dtype=np.float32), sampling=self._terrain_shadow_sampling
        )  # A1
        batch.grass_texture.use(0)
        batch.grass_vao.render(self.ctx.TRIANGLES, vertices=batch.grass_tile_count * 6)
        if batch.road_vao is not None:  # 0-tile 道路子集（无道路任务图）跳过
            if batch.road_alpha:
                # 真链 txm 叠加 pass（T5-1c-2）：alpha0 区透出草地底图；不写深度
                # （半透明 overlay 不占 z——与水面 pass 同口径，quad.cpp:290）。
                # 同深度草地已写 z → LEQUAL 允许共面叠加（默认 LESS 会整块剔除）。
                # 光照 = 原色直出（u_ambient=1/diffuse=0）：官方 terrain 明暗来自
                # pak prelight 顶点色（后波接）；沿用草地 1.8× 系数会把官方浅灰
                # 水泥砖 clamp 成白块（实测留痕）。
                self.ctx.depth_func = "<="  # type: ignore[assignment]  # moderngl str 口径
                self.ctx.depth_mask = False  # type: ignore[attr-defined]  # moderngl stub 缺声明
                self.ctx.enable(moderngl.BLEND)
                self.ctx.blend_func = moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA
                u_ambient = batch.program["u_ambient"]
                assert isinstance(u_ambient, moderngl.Uniform)
                u_ambient.value = 1.0 * self._ambient_scale
                u_diffuse = batch.program["u_diffuse"]
                assert isinstance(u_diffuse, moderngl.Uniform)
                u_diffuse.value = 0.0
            batch.road_texture.use(0)
            batch.road_vao.render(self.ctx.TRIANGLES, vertices=batch.road_tile_count * 6)
            if batch.road_alpha:
                self.ctx.disable(moderngl.BLEND)
                self.ctx.depth_mask = True  # type: ignore[attr-defined]  # moderngl stub 缺声明
                self.ctx.depth_func = "<"  # type: ignore[assignment]  # moderngl str 口径
                u_ambient = batch.program["u_ambient"]
                assert isinstance(u_ambient, moderngl.Uniform)
                u_ambient.value = TERRAIN_AMBIENT * self._ambient_scale
                u_diffuse = batch.program["u_diffuse"]
                assert isinstance(u_diffuse, moderngl.Uniform)
                u_diffuse.value = TERRAIN_DIFFUSE

    def set_light_params(self, light_dir: tuple[float, float, float], ambient_scale: float) -> None:
        """W6 帧级光照参数注入（renderer3d.render 从 systems 昼夜因数派生）。
        缺省（恒等调用不发生）= 官方标定——存量任务渲染逐字节一致。"""
        self._light_dir = light_dir
        self._ambient_scale = ambient_scale

    def render_frame(self) -> None:
        """T3-0 清屏帧（T3-1 起挂载相机/地形管线；耗时钉 <16ms/帧 @60fps 预算）。

        standalone（CI/无头）渲染入离屏 FBO（readback 同源）；真实窗口路径直绘
        screen（moderngl 5.13 无 Framebuffer.blit，实测留痕）。"""
        self._shadow_drawn = False  # A1 每帧复位——深度 pass 未跑时消费方关采样
        target = self._fbo if self.standalone else self.ctx.screen
        target.use()
        self.ctx.clear(*CLEAR_COLOR)

    def render_shadow_map(self) -> None:
        """A1 实时动态影深度 pass：地形高度场 → 方向光正交深度图。

        深度图内容 = 地形全部 tile（grass+road 两 VAO 全覆盖——路面 tile 同样
        遮挡）；机甲/装饰不入图（官方 blob 物影链保留，裁决留痕 §8 T6-1）。
        深度资源缺失/网格未上传 → 零操作（消费方 u_shadow_on=0 = 旧口径恒等）。
        2.18 地形破坏 → rebuild_terrain → upload_terrain 重建 → 深度图逐帧
        跟随当前高度场 = 影子实时更新。"""
        pass_ = self._shadow
        batch = self._terrain
        if pass_ is None or batch is None or pass_.light_vp is None or pass_.grass_vao is None:
            return
        import moderngl

        pass_.fbo.use()
        self.ctx.viewport = (0, 0, pass_.size, pass_.size)
        self.ctx.clear(1.0, 0.0, 0.0, 0.0, depth=1.0)  # 颜色 1.0 = 最远（无遮挡）
        self.ctx.disable(moderngl.CULL_FACE)
        self.ctx.enable(moderngl.DEPTH_TEST)
        self.ctx.depth_mask = True  # type: ignore[attr-defined]  # moderngl stub 缺声明（运行时存在）
        u_mvp = pass_.program["u_mvp"]
        assert isinstance(u_mvp, moderngl.Uniform)
        u_mvp.write(pass_.light_vp.T.astype(np.float32).tobytes())
        pass_.grass_vao.render(self.ctx.TRIANGLES, vertices=batch.grass_tile_count * 6)
        if pass_.road_vao is not None and batch.road_tile_count:
            pass_.road_vao.render(self.ctx.TRIANGLES, vertices=batch.road_tile_count * 6)
        target = self._fbo if self.standalone else self.ctx.screen
        target.use()
        self.ctx.viewport = (0, 0, *self.size)
        self._shadow_drawn = True

    def _apply_shadow_uniforms(self, program: _moderngl.Program, model: np.ndarray, *, sampling: bool = True) -> None:
        """A1 shadow 采样 uniforms 统一写入（terrain/mech program 共用）。

        u_model = 世界位矩阵（terrain=identity / mech=model matrix）；sampling
        开关分域（地形 = 官方 pak 会话关/程序化开；机甲恒开）；本帧深度图未
        绘制（_shadow_drawn=False）或资源缺失 → u_shadow_on=0（逐位旧口径）。
        texture unit 1 = 深度图（unit 0 = 各 pass 自身贴图）。"""
        import moderngl

        u_model = program["u_model"]
        assert isinstance(u_model, moderngl.Uniform)
        u_model.write(model.T.astype(np.float32).tobytes())
        pass_ = self._shadow
        u_shadow_on = program["u_shadow_on"]
        assert isinstance(u_shadow_on, moderngl.Uniform)
        if not sampling or pass_ is None or not self._shadow_drawn or pass_.light_vp is None:
            u_shadow_on.value = 0.0
            return
        assert pass_.light_vp is not None
        u_light_mvp = program["u_light_mvp"]
        assert isinstance(u_light_mvp, moderngl.Uniform)
        u_light_mvp.write(pass_.light_vp.T.astype(np.float32).tobytes())
        u_texel = program["u_shadow_texel"]
        assert isinstance(u_texel, moderngl.Uniform)
        u_texel.value = pass_.texel
        # 采样器显式绑 unit 1（uniform 缺省 0 = 主贴图——首版漏绑 → 全屏误判阴影，
        # 实测留痕：草地 r≈0.235 < reference 恒真）
        u_shadow_map = program["u_shadow_map"]
        assert isinstance(u_shadow_map, moderngl.Uniform)
        u_shadow_map.value = 1
        u_shadow_on.value = 1.0
        pass_.texture.use(1)

    def set_postprocess(self, enabled: bool, *, bloom_strength: float = 0.35, msaa_samples: int = 0) -> None:
        """W12 后处理开关（缺省关——存量渲染逐字节恒等）。

        enabled=True 惰性建 _PostChain（scene _fbo 复用 + bloom 双半分辨率 FBO
        + 合成输出 FBO）；False 释放。msaa_samples>0 → scene _fbo 以 samples=4
        重建（moderngl 内部自动 resolve；软渲/驱动不支持 → 创建失败回 samples=0
        留痕——功能零损失）。bloom_strength 合成叠加强度（0.35 缺省观感锚点）。"""
        self.postprocess_enabled = enabled
        if enabled and self._post is None:
            import numpy as np

            width, height = self.size
            half = (max(1, width // 2), max(1, height // 2))
            bright_program = self.ctx.program(vertex_shader=_POST_VERTEX_SHADER, fragment_shader=_POST_BRIGHT_SHADER)
            blur_program = self.ctx.program(vertex_shader=_POST_VERTEX_SHADER, fragment_shader=_POST_BLUR_SHADER)
            composite_program = self.ctx.program(
                vertex_shader=_POST_VERTEX_SHADER, fragment_shader=_POST_COMPOSITE_SHADER
            )
            quad = np.asarray(
                [
                    (-1.0, 1.0, 0.0, 1.0),
                    (1.0, 1.0, 1.0, 1.0),
                    (1.0, -1.0, 1.0, 0.0),
                    (-1.0, 1.0, 0.0, 1.0),
                    (1.0, -1.0, 1.0, 0.0),
                    (-1.0, -1.0, 0.0, 0.0),
                ],
                dtype=np.float32,
            )
            pos_buffer = self.ctx.buffer(np.ascontiguousarray(quad[:, 0:2]))
            uv_buffer = self.ctx.buffer(np.ascontiguousarray(quad[:, 2:4]))

            def _quad_vao(program: _moderngl.Program) -> _moderngl.VertexArray:
                # 同布局 VAO per program（moderngl VAO 绑定创建 program——三 shader
                # in_position/in_uv 布局一致，buffer 对象跨 VAO 复用）。
                return self.ctx.vertex_array(
                    program,
                    [
                        (pos_buffer, "2f", "in_position"),
                        (uv_buffer, "2f", "in_uv"),
                    ],
                )

            self._post = _PostChain(
                bright_program=bright_program,
                blur_program=blur_program,
                composite_program=composite_program,
                vao=_quad_vao(bright_program),
                bloom_a=self._build_post_fbo(half),
                bloom_b=self._build_post_fbo(half),
                out_fbo=self._build_post_fbo(self.size),
            )
            self._blur_vao = _quad_vao(blur_program)
            self._composite_vao = _quad_vao(composite_program)
        if not enabled and self._post is not None:
            self._post.release()
            self._post = None
        self._bloom_strength = bloom_strength
        self._apply_msaa(msaa_samples)

    def _apply_msaa(self, samples: int) -> None:
        """scene _fbo MSAA 重建（samples>0；创建失败 → 0 留痕——软渲不支持常态）。

        约束留痕：MSAA 与 post 链互斥（moderngl 5.13 无 Framebuffer.blit——
        ms 纹理无 resolve 路径，post 采样不可行；待 W14 wgpu/Metal 波裁决）。
        post 开启时 msaa 强制回 0。"""
        if samples == self.msaa_samples:
            return
        if samples > 0 and self.postprocess_enabled:
            self.msaa_samples = 0
            return
        try:
            new_fbo = self._build_scene_fbo(self.size, samples)
        except Exception:  # noqa: BLE001 - samples 不支持（OSMesa/旧驱动）→ 关留痕
            self.msaa_samples = 0
            return
        self._fbo.release()
        self._fbo = new_fbo
        self.msaa_samples = samples

    def render_post(self) -> None:
        """W12 后处理链执行（_fbo → bright → blur×2 → composite → out_fbo）。

        缺省关零操作（存量渲染逐字节恒等）。各 pass 深度/混合全关（全屏 quad
        语义——HUD render_hud 同款状态切换口径）。"""
        post = self._post
        if post is None or not self.postprocess_enabled:
            return
        import moderngl

        ctx = self.ctx
        ctx.disable(moderngl.DEPTH_TEST | moderngl.BLEND)
        ctx.viewport = (0, 0, *post.bloom_a.size)
        self._fbo.use()
        _color_texture(self._fbo).use(0)
        post.vao.render(ctx.TRIANGLES, vertices=6)  # bright → bloom_a
        for source, target, direction in (
            (post.bloom_a, post.bloom_b, (1.0 / post.bloom_a.size[0], 0.0)),
            (post.bloom_b, post.bloom_a, (0.0, 1.0 / post.bloom_a.size[1])),
        ):
            target.use()
            u_direction = post.blur_program["u_direction"]
            assert isinstance(u_direction, moderngl.Uniform)
            u_direction.value = direction
            _color_texture(source).use(0)
            ctx.viewport = (0, 0, *target.size)
            # blur pass 用 blur_program 的同布局 VAO（set_postprocess 建档）
            assert self._blur_vao is not None
            self._blur_vao.render(ctx.TRIANGLES, vertices=6)
        ctx.viewport = (0, 0, *self.size)
        post.out_fbo.use()
        u_bloom = post.composite_program["u_bloom"]
        assert isinstance(u_bloom, moderngl.Uniform)
        u_bloom.value = 1
        u_strength = post.composite_program["u_strength"]
        assert isinstance(u_strength, moderngl.Uniform)
        u_strength.value = self._bloom_strength
        _color_texture(self._fbo).use(0)
        _color_texture(post.bloom_a).use(1)
        assert self._composite_vao is not None
        self._composite_vao.render(ctx.TRIANGLES, vertices=6)
        ctx.viewport = (0, 0, self.size[0], self.size[1])

    def read_pixels(self, components: int = 3) -> bytes:
        """离屏 FBO readback（断言/截图消费；standalone 路径，T3-1 起像素钉沿用）。

        W12：后处理开启 → 读合成输出 FBO（out_fbo）；关 → 读 _fbo（恒等）。"""
        post = self._post
        if post is not None and self.postprocess_enabled:
            return post.out_fbo.read(components=components)
        return self._fbo.read(components=components)

    def resize(self, size: tuple[int, int]) -> None:
        self.size = size
        self.ctx.viewport = (0, 0, size[0], size[1])
        samples = self.msaa_samples
        self._fbo.release()
        self._fbo = self._build_scene_fbo(size, samples)
        if self._post is not None:
            self._post.release()
            self._post = None
            self.postprocess_enabled = False  # 尺寸变更 → 链重建（下帧 set_postprocess 再开）


class TerrainMesh:
    """顶点级连续高程网格（T3-1）：41×41 顶点高 + 40×40 tile quad（pos/normal/uv/index）。

    高程语义与 2D 渲染器对齐（观感锚点）：
    - tile 平滑高程 = 十字核 (4×中心 + 北南西东)/8（renderer._render_elevation 同式）；
    - 角点顶点高 = 相邻 4 tile 平滑高程均值（renderer._corner_elevation 同式），
      × ELEVATION_STEP_PX 换算世界高；坡面连续 = 相邻 tile 共享同一角点位置（网格天然属性）。
    """

    def __init__(
        self,
        heights: np.ndarray,
        road_tiles: frozenset[tuple[int, int]] | None,
        tiles: int,
        water_tiles: frozenset[tuple[int, int]] | None = None,
        base_covers_all: bool = False,
        shadow_tiles: frozenset[tuple[int, int]] | None = None,
    ) -> None:
        self.heights = heights  # (tiles+1, tiles+1) 角点顶点世界高（px）
        self.road_tiles = road_tiles if road_tiles is not None else frozenset()
        self.water_tiles = water_tiles if water_tiles is not None else frozenset()
        self.tiles = tiles
        # T5-1c-2：真链 overlay pass 时底图铺满全部 tile（road 子集不再从
        # grass pass 排除——txm alpha0 透明区透出草地而非清屏色）。
        self.base_covers_all = base_covers_all
        # T5-2：官方阴影 tile 集（(col, row) 约定同 road_tiles）——顶点光照
        # 钳制消费（quad.cpp:788 shadow && intensity>0.2 → 0.2）。
        self.shadow_tiles = shadow_tiles if shadow_tiles is not None else frozenset()

    @classmethod
    def from_elevation(
        cls,
        grid: ElevationGrid,
        tiles: int = 40,
        road_tiles: frozenset[tuple[int, int]] | None = None,
        water_tiles: frozenset[tuple[int, int]] | None = None,
    ) -> TerrainMesh:
        """逻辑 tile 级高程网格 → 顶点级渲染网格（平滑核 + 角点均值，观感对齐 2D）。"""
        levels = np.zeros((tiles, tiles), dtype=np.float32)
        for row in range(tiles):
            for col in range(tiles):
                levels[row, col] = grid.elevation_at((col, row))
        smoothed = np.zeros((tiles, tiles), dtype=np.float32)
        for row in range(tiles):
            for col in range(tiles):
                cross = 0.0
                for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0)):
                    x, y = col + dx, row + dy
                    if 0 <= x < tiles and 0 <= y < tiles:
                        cross += levels[y, x]
                smoothed[row, col] = (4.0 * levels[row, col] + cross) / 8.0
        corners = np.zeros((tiles + 1, tiles + 1), dtype=np.float32)
        for i in range(tiles + 1):
            for j in range(tiles + 1):
                total = 0.0
                for ty in (i - 1, i):
                    for tx in (j - 1, j):
                        if 0 <= tx < tiles and 0 <= ty < tiles:
                            total += smoothed[ty, tx]
                corners[i, j] = total / 4.0
        return cls(corners * ELEVATION_STEP_PX, road_tiles, tiles, water_tiles)

    @classmethod
    def from_world_heights(
        cls,
        vertices_wu: np.ndarray,
        road_tiles: frozenset[tuple[int, int]] | None = None,
        water_tiles: frozenset[tuple[int, int]] | None = None,
        base_covers_all: bool = False,
        shadow_tiles: frozenset[tuple[int, int]] | None = None,
    ) -> TerrainMesh:
        """连续 f32 世界高网格 → 渲染网格（**源码机制**：quad 顶点 z = elevation
        f32 直读，无量化/平滑——tgl/Terrain 顶点高程口径）。

        vertices_wu = (n+1, n+1) 顶点高世界单位（mission_pak PostcompVertex 直源，
        0..374 连续值域实测）→ ×WU_TO_PX(0.25) 像素世界。整级量化（from_elevation）
        是 2D 逻辑层决策，3D 渲染层不经过（观感 = 原版连续起伏）。"""
        heights = np.asarray(vertices_wu, dtype=np.float32) * WU_TO_PX
        tiles = int(heights.shape[0] - 1)
        return cls(heights, road_tiles, tiles, water_tiles, base_covers_all, shadow_tiles)

    def vertex_height(self, corner_x: int, corner_y: int) -> float:
        """角点顶点世界高（px）。"""
        return float(self.heights[corner_y, corner_x])

    def height_at(self, world_x: float, world_y: float) -> float:
        """任意世界点地形高（双线性插值；越界钳制）——相机贴地/单位摆放消费。"""
        gx = min(max(world_x / TERRAIN_TILE_PX, 0.0), float(self.tiles) - 1e-6)
        gy = min(max(world_y / TERRAIN_TILE_PX, 0.0), float(self.tiles) - 1e-6)
        j0, i0 = int(gx), int(gy)
        fx, fy = gx - j0, gy - i0
        h00 = float(self.heights[i0, j0])
        h10 = float(self.heights[i0, j0 + 1])
        h01 = float(self.heights[i0 + 1, j0])
        h11 = float(self.heights[i0 + 1, j0 + 1])
        return h00 * (1 - fx) * (1 - fy) + h10 * fx * (1 - fy) + h01 * (1 - fx) * fy + h11 * fx * fy

    def height_at_many(self, world_x: np.ndarray, world_y: np.ndarray) -> np.ndarray:
        """向量化批量地形高（height_at 同式——机甲影子逐帧投射消费，T5-7）。"""
        gx = np.clip(world_x / TERRAIN_TILE_PX, 0.0, float(self.tiles) - 1e-6)
        gy = np.clip(world_y / TERRAIN_TILE_PX, 0.0, float(self.tiles) - 1e-6)
        j0 = gx.astype(np.int64)
        i0 = gy.astype(np.int64)
        fx, fy = gx - j0, gy - i0
        h00 = self.heights[i0, j0]
        h10 = self.heights[i0, j0 + 1]
        h01 = self.heights[i0 + 1, j0]
        h11 = self.heights[i0 + 1, j0 + 1]
        return h00 * (1 - fx) * (1 - fy) + h10 * fx * (1 - fy) + h01 * (1 - fx) * fy + h11 * fx * fy

    def _tile_mask(self, road: bool) -> np.ndarray:
        """道路/草地 tile 布尔掩码（quad 子集划分；road_tiles 注入集）。

        base_covers_all（T5-1c-2）：grass 子集 = 全部 tile（overlay 透明区透
        草地底图；road 子集划分保持——overlay pass 只画 cement/overlay tile）。"""
        if not road and self.base_covers_all:
            return np.ones((self.tiles, self.tiles), dtype=bool)
        mask = np.zeros((self.tiles, self.tiles), dtype=bool)
        for row in range(self.tiles):
            for col in range(self.tiles):
                mask[row, col] = (col, row) in self.road_tiles
        return mask if road else ~mask

    def _quad_corners(
        self, road: bool
    ) -> tuple[np.ndarray, np.ndarray, tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]]:
        """tile 子集角点 (rows, cols, 角点高 4×)——位置/法线/UV 共用。"""
        mask = self._tile_mask(road)
        rows, cols = np.nonzero(mask)
        h00 = self.heights[rows, cols]
        h10 = self.heights[rows, cols + 1]
        h01 = self.heights[rows + 1, cols]
        h11 = self.heights[rows + 1, cols + 1]
        return rows, cols, (h00, h10, h01, h11)

    def quad_positions(self, *, road: bool) -> np.ndarray:
        """tile 子集顶点位（每 tile 4 角，x 东 y 北 z 高）。"""
        rows, cols, (h00, h10, h01, h11) = self._quad_corners(road)
        v00 = np.stack([cols * TERRAIN_TILE_PX, rows * TERRAIN_TILE_PX, h00], axis=-1)
        v10 = np.stack([(cols + 1) * TERRAIN_TILE_PX, rows * TERRAIN_TILE_PX, h10], axis=-1)
        v01 = np.stack([cols * TERRAIN_TILE_PX, (rows + 1) * TERRAIN_TILE_PX, h01], axis=-1)
        v11 = np.stack([(cols + 1) * TERRAIN_TILE_PX, (rows + 1) * TERRAIN_TILE_PX, h11], axis=-1)
        return np.concatenate([v00, v10, v01, v11], axis=0).astype(np.float32)

    def quad_normals(self, *, road: bool) -> np.ndarray:
        """顶点法线（高度场梯度 n = normalize((-dz/dx, -dz/dy, 1))，边缘单向差分）。"""
        heights = self.heights
        dzdx = np.zeros_like(heights)
        dzdy = np.zeros_like(heights)
        dzdx[:, 1:-1] = (heights[:, 2:] - heights[:, :-2]) / (2.0 * TERRAIN_TILE_PX)
        dzdy[1:-1, :] = (heights[2:, :] - heights[:-2, :]) / (2.0 * TERRAIN_TILE_PX)
        normals = np.stack([-dzdx, -dzdy, np.ones_like(heights)], axis=-1)
        lengths = np.linalg.norm(normals, axis=-1, keepdims=True)
        normals = (normals / lengths).astype(np.float32)
        rows, cols, _corners = self._quad_corners(road)
        n00 = normals[rows, cols]
        n10 = normals[rows, cols + 1]
        n01 = normals[rows + 1, cols]
        n11 = normals[rows + 1, cols + 1]
        return np.concatenate([n00, n10, n01, n11], axis=0).astype(np.float32)

    def quad_uvs(
        self,
        *,
        road: bool,
        continuous: bool = False,
        uv_per_tile: float = 0.125,
        uv_origin: tuple[float, float] = (0.0, 0.0),
        uv_rects: np.ndarray | None = None,
    ) -> np.ndarray:
        """tile UV：默认每 tile 0..1 平铺（旧口径恒等）；continuous=True → 全局
        连续 UV（T5-1b：相邻 tile 共享边界 UV + REPEAT 平铺——拼缝从 tiles² 量级
        降到大图重复次数量级，观感对齐原版大区块连续纹理；uv_per_tile = 每 tile
        占纹理的 UV 步长，0.125 = 每 8 tile 重复一次；T5-11 uv_origin = burnin
        全图 crop 偏移原点）；uv_rects = (count, 4) per-tile (u0,v0,u1,v1) 矩形
        （T5-1c-2 图集链，行序对齐 _quad_corners nonzero 序）。"""
        _rows, _cols, _corners = self._quad_corners(road)
        rows, cols = np.nonzero(self._tile_mask(road))
        if uv_rects is not None:
            rects = np.asarray(uv_rects, dtype=np.float32)
            if len(rects) != len(rows):
                raise ValueError(f"uv_rects {len(rects)} != tile count {len(rows)}")
            u0, v0, u1, v1 = (rects[:, i] for i in range(4))
        elif continuous:
            ox, oy = uv_origin
            u0 = cols.astype(np.float32) * uv_per_tile + np.float32(ox)
            v0 = rows.astype(np.float32) * uv_per_tile + np.float32(oy)
            step = np.float32(uv_per_tile)
            u1 = u0 + step
            v1 = v0 + step
        else:
            zero = np.zeros_like(rows, dtype=np.float32)
            one = np.ones_like(rows, dtype=np.float32)
            u0, v0, u1, v1 = zero, zero, one, one
        uv00 = np.stack([u0, v0], axis=-1)
        uv10 = np.stack([u1, v0], axis=-1)
        uv01 = np.stack([u0, v1], axis=-1)
        uv11 = np.stack([u1, v1], axis=-1)
        return np.concatenate([uv00, uv10, uv01, uv11], axis=0).astype(np.float32)

    def quad_shadows(self, *, road: bool) -> np.ndarray:
        """tile 阴影旗标 per-vertex（T5-2；quad.cpp:788 shadow 顶点光照钳制消费）。

        quad 主顶点（左上）shadow 旗标（mission_pak 直源）→ 子集序 4× 重复
        （对齐 quad_positions corner 主序布局）。"""
        rows, cols = np.nonzero(self._tile_mask(road))
        flags = np.array(
            [(int(col), int(row)) in self.shadow_tiles for row, col in zip(rows.tolist(), cols.tolist(), strict=True)],
            dtype=np.float32,
        )
        return np.repeat(flags, 4)  # 每 tile 4 corner 同旗标（v00/v10/v01/v11）

    def quad_indices(self, *, road: bool) -> np.ndarray:
        """tile quad 三角索引（00-10-11 / 00-11-01，逆时针朝 +z）。

        顶点布局 = corner 主序且**按子集分块**（quad_positions/normals/uvs 对
        road/grass 子集各自拼接 [v00|v10|v01|v11]，corner*count + tile，count =
        子集 tile 数）→ 索引步长必须用 count 而非 tiles²（历史 bug 留痕：tiles²
        步长 × 子集分块 = 索引越界错配，乱三角形铺屏成条带）。"""
        count = int(self._tile_mask(road).sum())
        t = np.arange(count, dtype=np.uint32)
        tri = np.stack([t, t + count, t + 3 * count, t, t + 3 * count, t + 2 * count], axis=-1)
        return tri.reshape(-1)

    def tile_count(self, road: bool) -> int:
        return int(self._tile_mask(road).sum())

    # ---------------------------------------------------------------- 水面子集

    def _water_mask(self) -> np.ndarray:
        """水域 tile 布尔掩码（water_tiles 注入集；quad.cpp:454-457 任一角 water&1
        触发水面 pass——mission_pak 已按任一角归并，此处直接查 tile 集）。"""
        mask = np.zeros((self.tiles, self.tiles), dtype=bool)
        for row in range(self.tiles):
            for col in range(self.tiles):
                mask[row, col] = (col, row) in self.water_tiles
        return mask

    def water_tile_count(self) -> int:
        return int(self._water_mask().sum())

    def water_positions(self, plane_z: float) -> np.ndarray:
        """水面 tile 顶点位（每 tile 4 角，x 东 y 北，z = 水面平面统一高——
        quad.cpp:459 水面为固定 waterElevation 平面 + 全局 frameCos 波动）。"""
        rows, cols = np.nonzero(self._water_mask())
        zero_z = np.full(rows.shape, plane_z, dtype=np.float32)
        v00 = np.stack([cols * TERRAIN_TILE_PX, rows * TERRAIN_TILE_PX, zero_z], axis=-1)
        v10 = np.stack([(cols + 1) * TERRAIN_TILE_PX, rows * TERRAIN_TILE_PX, zero_z], axis=-1)
        v01 = np.stack([cols * TERRAIN_TILE_PX, (rows + 1) * TERRAIN_TILE_PX, zero_z], axis=-1)
        v11 = np.stack([(cols + 1) * TERRAIN_TILE_PX, (rows + 1) * TERRAIN_TILE_PX, zero_z], axis=-1)
        return np.concatenate([v00, v10, v01, v11], axis=0).astype(np.float32)

    def water_uvs(self) -> np.ndarray:
        """水面 tile UV 0..1（水纹平铺口径，与 quad_uvs 同构）。"""
        rows, cols = np.nonzero(self._water_mask())
        count = len(rows)
        zero = np.zeros(count, dtype=np.float32)
        one = np.ones(count, dtype=np.float32)
        uv00 = np.stack([zero, zero], axis=-1)
        uv10 = np.stack([one, zero], axis=-1)
        uv01 = np.stack([zero, one], axis=-1)
        uv11 = np.stack([one, one], axis=-1)
        return np.concatenate([uv00, uv10, uv01, uv11], axis=0).astype(np.float32)

    def water_indices(self) -> np.ndarray:
        """水面 tile 三角索引（corner 主序分块布局，与 quad_indices 同构）。"""
        count = self.water_tile_count()
        t = np.arange(count, dtype=np.uint32)
        tri = np.stack([t, t + count, t + 3 * count, t, t + 3 * count, t + 2 * count], axis=-1)
        return tri.reshape(-1)

    def water_alphas(
        self,
        plane_z: float,
        alpha_depth_px: float,
        a_edge: float = 63.0 / 255.0,
        a_mid: float = 175.0 / 255.0,
        a_deep: float = 1.0,
    ) -> np.ndarray:
        """水面逐顶点 alpha（T4-5：quad.cpp:2069-2105 三档渐变直源）。

        水床角点高程 vs 静态水面：≥ plane−alphaDepth → alphaEdge（浅水透 0x3f）、
        ≤ plane−3×alphaDepth → alphaDeep（深水实 0xff）、余 alphaMiddle（0xaf）；
        深判定后执行（重叠域深覆盖浅，源码顺序一致）。alphaDepth≤0 → 全 1.0
        （退化为全局 u_alpha 口径——无 fit AlphaDepth 任务兼容）。"""
        count = self.water_tile_count()
        if count == 0 or alpha_depth_px <= 0.0:
            return np.ones(count * 4, dtype=np.float32)
        rows, cols = np.nonzero(self._water_mask())
        heights = self.heights
        edge = plane_z - alpha_depth_px
        deep = plane_z - 3.0 * alpha_depth_px

        def level(e: np.ndarray) -> np.ndarray:
            a = np.full(e.shape, a_mid, dtype=np.float32)
            a[e >= edge] = a_edge
            a[e <= deep] = a_deep
            return a

        parts = [
            level(heights[rows, cols]),
            level(heights[rows, cols + 1]),
            level(heights[rows + 1, cols]),
            level(heights[rows + 1, cols + 1]),
        ]
        return np.concatenate(parts).astype(np.float32)


class _TerrainBatch:
    """地形绘制批（GL 资源句柄 + tile 计数；upload_terrain 构造）。"""

    def __init__(
        self,
        *,
        program: _moderngl.Program,
        grass_vao: _moderngl.VertexArray,
        road_vao: _moderngl.VertexArray | None,
        grass_texture: _moderngl.Texture,
        road_texture: _moderngl.Texture,
        grass_tile_count: int,
        road_tile_count: int,
        road_alpha: bool = False,
    ) -> None:
        self.program = program
        self.grass_vao = grass_vao
        self.road_vao = road_vao
        self.grass_texture = grass_texture
        self.road_texture = road_texture
        self.grass_tile_count = grass_tile_count
        self.road_tile_count = road_tile_count
        # T5-1c-2：真链 txm 叠加 pass（alpha0 = 野外区透出底图——quad.cpp:290
        # MC2_DRAWALPHA 口径）；False = 旧道路单纹理 SOLID 平铺。
        self.road_alpha = road_alpha


class _MechBatch:
    """机甲绘制批（GL 资源句柄；upload_mech 构造——相位组每相位一批）。"""

    def __init__(
        self,
        *,
        program: _moderngl.Program,
        vao: _moderngl.VertexArray,
        texture: _moderngl.Texture,
        face_count: int,
    ) -> None:
        self.program = program
        self.vao = vao
        self.texture = texture
        self.face_count = face_count


class _WaterBatch:
    """水面绘制批（GL 资源句柄；upload_terrain 构造——quad.cpp 水面 pass 口径）。"""

    def __init__(
        self,
        *,
        program: _moderngl.Program,
        vao: _moderngl.VertexArray,
        textures: tuple[_moderngl.Texture, ...],
        tile_count: int,
        alpha: float,
    ) -> None:
        self.program = program
        self.vao = vao
        self.textures = textures
        self.tile_count = tile_count
        self.alpha = alpha


class _DecalBatch:
    """地面贴花批（GL 资源句柄；upload_decal 构造——crater.cpp 贴地弯折口径）。"""

    def __init__(
        self,
        *,
        program: _moderngl.Program,
        vao: _moderngl.VertexArray,
        texture: _moderngl.Texture,
        vertex_count: int,
    ) -> None:
        self.program = program
        self.vao = vao
        self.texture = texture
        self.vertex_count = vertex_count


class _DecorBatch:
    """静态对象批（GL 资源句柄；upload_decorations 构造——T5-3 官方 ASE 链）。"""

    def __init__(
        self,
        *,
        program: _moderngl.Program,
        vao: _moderngl.VertexArray,
        texture: _moderngl.Texture,
        face_count: int,
    ) -> None:
        self.program = program
        self.vao = vao
        self.texture = texture
        self.face_count = face_count


class _HudBatch:
    """HUD 正交叠加批（GL 资源句柄；upload_hud 构造——屏幕空间 2D 纹理，设计 §3）。"""

    def __init__(
        self,
        *,
        program: _moderngl.Program,
        vao: _moderngl.VertexArray,
        texture: _moderngl.Texture,
    ) -> None:
        self.program = program
        self.vao = vao
        self.texture = texture


class _CursorBatch:
    """光标 sprite 批（GL 资源句柄；upload_cursor 构造——cursors.fit 图集口径）。"""

    def __init__(
        self,
        *,
        program: _moderngl.Program,
        vao: _moderngl.VertexArray,
        positions: _moderngl.Buffer,
        texture: _moderngl.Texture,
        size: tuple[float, float],
        hotspot: tuple[float, float],
    ) -> None:
        self.program = program
        self.vao = vao
        self.positions = positions  # 顶点 Buffer（render_cursor 逐帧重写 NDC quad）
        self.texture = texture
        self.size = size  # sprite 屏幕尺寸（px；cursors.fit Width/Height）
        self.hotspot = hotspot  # 热点偏移（cursors.fit HotSpotX/Y）


def water_wave_z(elevation_wu: float, frequency: float, amplitude_wu: float, elapsed_s: float) -> tuple[float, float]:
    """水面高度 + 波动偏移（mapdata.cpp:703-708 源码机制）。

    frameAngle += frequency×dt（度）；frameCosAlpha = cos(frameAngle)、
    frameCos = frameCosAlpha × amplitude。返回 (plane_z_px, wave_z_px)：
    plane = elevation_wu × 0.25、wave = cos × amplitude_wu × 0.25。"""
    angle_deg = (frequency * elapsed_s) % 360.0
    plane_z = elevation_wu * WU_TO_PX
    wave_z = math.cos(math.radians(angle_deg)) * amplitude_wu * WU_TO_PX
    return plane_z, wave_z


def _mech_model_matrix(
    position: tuple[float, float], heading_deg: float, z: float = 0.0, pitch_deg: float = 0.0, roll_deg: float = 0.0
) -> np.ndarray:
    """机甲 model matrix：rotZ(−heading) × translate（列向量约定，numpy 行主序）。

    −heading：2D bucket 约定（mesh_render 北→东顺时针 = 绕 z 负角）；源码
    EulerAngles(0, rotation, 0) 语义等价（yaw 进渲染矩阵）。
    pitch_deg（F-D）：局部 X 轴俯仰（击倒翻滚/受击脉冲——波4 方向化：前向倒地
    正角/后向负角，Hit 前后向 recoil）。roll_deg（波4）：局部 Y 轴侧倾（Hit
    左右向受击姿态——官方 HitLeft/HitRight gesture 语义，mech.h:97-122）。"""
    angle = math.radians(-heading_deg)
    cos_a, sin_a = math.cos(angle), math.sin(angle)
    matrix = np.identity(4, dtype=np.float32)
    matrix[0, 0], matrix[0, 1] = cos_a, -sin_a
    matrix[1, 0], matrix[1, 1] = sin_a, cos_a
    if pitch_deg != 0.0:
        pitch = math.radians(pitch_deg)
        cos_p, sin_p = math.cos(pitch), math.sin(pitch)
        roll = np.identity(4, dtype=np.float32)
        roll[1, 1], roll[1, 2] = cos_p, -sin_p
        roll[2, 1], roll[2, 2] = sin_p, cos_p
        matrix = matrix @ roll
    if roll_deg != 0.0:
        side = math.radians(roll_deg)
        cos_s, sin_s = math.cos(side), math.sin(side)
        tilt = np.identity(4, dtype=np.float32)
        tilt[0, 0], tilt[0, 2] = cos_s, sin_s
        tilt[2, 0], tilt[2, 2] = -sin_s, cos_s
        matrix = matrix @ tilt
    matrix[0, 3], matrix[1, 3], matrix[2, 3] = position[0], position[1], z
    return matrix
