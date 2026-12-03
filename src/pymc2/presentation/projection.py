"""W5R 透视投影：MC2 原版针孔相机等价数学（纯函数，零 pygame 依赖）。

演进（docs/W5R_DESIGN_20261201.md；M2 四轮校准 2026-12-02 改为按开源引擎复现）：
- 原版参照（alariq/mc2 开源引擎，mclib/camera.cpp）：横向 FOV 40°、pitch 30°
  （tilt 可调 10-88，默认 30）、alt = 沿视线距离（1200/800/560 三档，world units）、
  ELEVATION_BUFFER 125wu；全场景（地形 quad 三角形/机甲 3D shape/体素精灵）统一
  worldToClip 4×4 + 齐次除（Camera::projectZ）。
- pitch 固定 30°、yaw 0 时 lookAt 透视有解析形式（本模块实现，与矩阵严格等价）：
    depth(y)    = alt − (y − cam_y)·cos(pitch)      [南近北远]
    scale(y)    = focal / depth
    screen_x    = anchor_x + (x − cam_x)·scale
    screen_y    = anchor_y + (y − cam_y)·scale·sin(pitch) − z·scale·cos(pitch)
  （focal = (W/2)/tan(FOV/2)，横向 FOV 40°；z 竖直上移按 cos(pitch) 收缩——
    与旧模型差异：depth 系数 cos 非 sin，高程收缩 cos 非 1，focal 由 FOV 定。）
- 世界标定：1px = 4wu（tile 32px = 128wu）；alt/focal 均按 px 折算。
- 观感锚点（官方截图 800×600 双定标，M2 四轮）：tile 屏宽 ≈12.5% 屏宽
  （alt = 1407wu ≈ ZoomOut 上限档）+ 机甲屏高 ≈20% 屏高（MadCat 12m = 120wu =
  30px 世界高）→ 可视域 ≈8×10 tile、南北 scale 3.27-6.75。
- 投影仅渲染层：逻辑层世界坐标不变，本模块只被 presentation/renderer.py 消费。
- 常量单处定义（NFR）：FOV/pitch/alt/机甲世界高仅此一处可调（原版参数复现点）。
- 顶视（top）恒等存量公式：int(x - cam_x), int(y - cam_y)——top 模式全链路逐字节
  一致（W3 FR-4.2 回归钉延续），isometric 仅在 Renderer/拾取入口按模式分支。
- cam 语义（isometric）：cam_x/cam_y 为屏幕锚点（窗口中心）对应的世界坐标；
  renderer 侧由 top-left cam 换算（+半窗）。
"""

from __future__ import annotations

import math

PROJECTION_TOP = "top"
PROJECTION_ISO = "isometric"

# 原版相机参数（alariq/mc2 mclib/camera.cpp 复现；单位 px = 4wu）。
FOV_DEG = 40.0  # 原版横向 FOV（camera_fov，Camera::init）
PITCH_DEG = 30.0  # 原版默认 pitch（Camera::Camera 构造 projectionAngle = 30）
_COS_PITCH = math.cos(math.radians(PITCH_DEG))
_SIN_PITCH = math.sin(math.radians(PITCH_DEG))
# 原版 alt 档（AltitudeDefault 1200 / AltitudeTight 800 / AltitudeMinimum 560，
# camera.cpp；截图对照定档 = 官方截图 zoom（≈1407wu，ZoomOut 上限附近））。
ALTITUDE_DEFAULT_PX = 300.0  # 1200wu（ZoomNormal 档）
ALTITUDE_SCREEN_PX = 351.8  # 1407wu（官方截图对照档，M2 四轮定标）
ALTITUDE_ZOOMIN_PX = 140.0  # 560wu（ZoomIn 档，原版 AltitudeMinimum；W7 D2 三档缩放）
FOCAL_PX = 640.0 / math.tan(math.radians(FOV_DEG) / 2.0)  # 横向 FOV → 1758.8
DEPTH_MIN_PX = 40.0  # depth 下限（近缘钳制防 scale 爆炸；原版 NearPlane 语义）
# 地面纵向收缩 = sin(pitch)；竖直高程屏幕收缩 = cos(pitch)（针孔推导，非近似）。
GROUND_K = _SIN_PITCH
ELEV_K = _COS_PITCH
# 机甲世界高（M2 四轮定标：MadCat ≈12m = 120wu = 30px；官方近景 ≈20% 屏高锚点）。
MECH_WORLD_HEIGHT_PX = 30.0
# 屏幕锚点 = 窗口中心（renderer 窗口 1280×720；cam 世界点落在此处）。
ISO_ANCHOR_X = 640.0
ISO_ANCHOR_Y = 360.0

# 距离雾（M2 五轮 2026-12-02，原版 fog 语义复现）：远端淡入雾色——官方截图上部
# 远场发灰的纵深提示；起点 = 可视域中带以北（交战区零雾），北缘接近全雾。
FOG_COLOR = (172, 182, 190)
FOG_START_DEPTH_PX = 400.0
FOG_END_DEPTH_PX = 545.0
FOG_MAX_ALPHA = 0.78


def fog_alpha_at(depth: float) -> float:
    """距离雾不透明度：depth ∈ [START, END] 线性升到 MAX，近场恒 0。"""
    if depth <= FOG_START_DEPTH_PX:
        return 0.0
    t = (depth - FOG_START_DEPTH_PX) / (FOG_END_DEPTH_PX - FOG_START_DEPTH_PX)
    return min(1.0, t) * FOG_MAX_ALPHA


def depth_at(y: float, cam_y: float, altitude: float = ALTITUDE_SCREEN_PX) -> float:
    """世界行 y 相机的视线深度（南近北远；下限钳制防 scale 爆炸）。

    原版语义：alt 为沿视线到 lookAt 的距离，depth 对地面行按 cos(pitch) 线性变化。"""
    return max(DEPTH_MIN_PX, altitude - (y - cam_y) * _COS_PITCH)


def scale_at(y: float, cam_y: float, altitude: float = ALTITUDE_SCREEN_PX) -> float:
    """深度缩放比：FOCAL/depth——y 越靠南（近）越大（FR-1.2 单调性依据）。"""
    return FOCAL_PX / depth_at(y, cam_y, altitude)


def world_to_screen_iso(
    x: float,
    y: float,
    cam_x: float,
    cam_y: float,
    z: float = 0.0,
    altitude: float = ALTITUDE_SCREEN_PX,
) -> tuple[int, int]:
    """isometric 正变换（原版针孔等价）：z 为高程像素位移，按 cos(pitch) 收缩。"""
    s = scale_at(y, cam_y, altitude)
    return (
        int(ISO_ANCHOR_X + (x - cam_x) * s),
        int(ISO_ANCHOR_Y + (y - cam_y) * s * GROUND_K - z * s * ELEV_K),
    )


def screen_to_world_iso(
    sx: float,
    sy: float,
    cam_x: float,
    cam_y: float,
    altitude: float = ALTITUDE_SCREEN_PX,
) -> tuple[float, float]:
    """isometric 逆变换（z=0 地面）：透视解析解（一元线性化，与正变换互逆）。

    sy − anchor = y'·sin(pitch)·focal / (alt − y'·cos(pitch)) → 一元一次方程
    （y' = y − cam_y），精确解无迭代；x 由该行 scale 反解。"""
    dy = sy - ISO_ANCHOR_Y
    denom = dy * _COS_PITCH + _SIN_PITCH * FOCAL_PX
    if abs(denom) < 1e-9:
        return (cam_x, cam_y)
    y = cam_y + dy * altitude / denom
    depth = depth_at(y, cam_y, altitude)
    x = cam_x + (sx - ISO_ANCHOR_X) * depth / FOCAL_PX
    return (x, y)
