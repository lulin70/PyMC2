"""W5R 真透视投影：固定俯角针孔相机（纯函数，零 pygame 依赖）。

演进（docs/W5R_DESIGN_20261201.md，M2 用户验收否决仿射 MVP 后返工）：
- W3 仿射（y×cos30°）观感仍为俯视 → 改固定俯角透视：近大远小（scale 随深度单调），
  高程 z 投影随深度缩放，斜视角可辨。
- 投影仅渲染层：逻辑层（命中/LOS/移动/热量）世界坐标不变，本模块只被
  presentation/renderer.py 消费（依赖单向 main → renderer → projection）。
- 常量单处定义（NFR）：俯角/相机高度/焦距仅此一处可调（M2 观感校准点）。
- 顶视（top）恒等存量公式：int(x - cam_x), int(y - cam_y)——top 模式全链路逐字节
  一致（W3 FR-4.2 回归钉延续），isometric 仅在 Renderer/拾取入口按模式分支。
- cam 语义（isometric）：cam_x/cam_y 为**屏幕锚点**（ISO_ANCHOR，窗口中心）对应的
  世界坐标；renderer 侧由 top-left cam 换算（+半窗）。

针孔模型：
  depth(y)  = CAM_HEIGHT_PX + (cam_y − y) × sin(PITCH)   [南近北远：北 depth 大]
  scale(y)  = FOCAL_PX / depth(y)                        [近 > 1 > 远，单调]
  screen_x  = ANCHOR_X + (x − cam_x) × scale
  screen_y  = ANCHOR_Y + (y − cam_y) × scale × GROUND_K − z × scale
  （GROUND_K = sin(PITCH) 地面纵向收缩；z 以像素计、竖直上移与地形烘焙
    ELEVATION_STEP_PX 位移同约定，随 depth 缩放。）
"""

from __future__ import annotations

import math

PROJECTION_TOP = "top"
PROJECTION_ISO = "isometric"

# 相机常量（M2 观感校准点，仅此一处可调；W5R_DESIGN §1；2026-12-01 三轮校准：
# 对照官方截图实测——地面椭圆纵横比 ≈0.58 → 俯角 35°（GROUND_K≈0.574）；
# 机甲近景占屏高 17-18% → 焦距 1.6×相机高（锚点 scale 1.6，南缘 2.0 →
# 64px 机甲近景 128px ≈ 720p 屏高 17.8%，北缘 1.2 全程超覆不露底））。
PITCH_DEG = 35.0
_SIN_PITCH = math.sin(math.radians(PITCH_DEG))
CAM_HEIGHT_PX = 900.0
# 焦距 = 1.6×相机高（三轮校准，见上）。
FOCAL_PX = 1440.0
DEPTH_MIN_PX = 300.0  # depth 下限（防地图极端行 scale 爆炸）
# 地面纵向收缩系数（俯角把世界 y 压到屏幕的比率）。
GROUND_K = _SIN_PITCH
# 屏幕锚点 = 窗口中心（renderer 窗口 1280×720；cam 世界点落在此处）。
ISO_ANCHOR_X = 640.0
ISO_ANCHOR_Y = 360.0


def depth_at(y: float, cam_y: float) -> float:
    """世界行 y 相机的视线深度（南近北远；下限钳制防 scale 爆炸）。"""
    return max(DEPTH_MIN_PX, CAM_HEIGHT_PX + (cam_y - y) * _SIN_PITCH)


def scale_at(y: float, cam_y: float) -> float:
    """深度缩放比：FOCAL/depth——y 越靠南（近）越大（FR-1.2 单调性依据）。"""
    return FOCAL_PX / depth_at(y, cam_y)


def world_to_screen_iso(x: float, y: float, cam_x: float, cam_y: float, z: float = 0.0) -> tuple[int, int]:
    """isometric 正变换（W5R 透视）：z 为高程像素位移（竖直上移，随深度缩放）。"""
    s = scale_at(y, cam_y)
    return (
        int(ISO_ANCHOR_X + (x - cam_x) * s),
        int(ISO_ANCHOR_Y + (y - cam_y) * s * GROUND_K - z * s),
    )
