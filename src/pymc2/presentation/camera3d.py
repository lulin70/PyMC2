"""真 3D 相机（T3 波 T3-1，docs/TRUE3D_DESIGN_20261209.md §4）——MC2 Camera 语义复刻。

源码对照（MCLib/Camera.cpp 实证，设计 §2）：
- 位置语义：``setCameraOrigin``——相机在 lookAt 目标沿 (pitch=-projectionAngle,
  yaw=cameraRotation) 方向 range=cameraAltitude 处，lookVector 指向目标；
  本模块用等价 lookAt 构造（标准正交基 + 透视矩阵，语义一致、可断言）；
- 默认参数：projectionAngle=30（pitch）、水平 FOV 40°（calculateProjectionConstants
  的 ``tan(res.x/mag * fov * 0.7071)`` 与 projection.py M2 针孔推导同源）；
- 连续 yaw：``cameraRotation`` 任意角 ±180 归一（rotateLeft/Right 连续步长）；
- tilt：pitch 可调（tiltUp/Down）；zoom = cameraAltitude 语义（AltitudeMinimum 钳制）。

世界坐标（本模块约定，与逻辑层像素世界一致）：x 东、y 北、z 上（z=高程像素位移，
ELEVATION_STEP_PX 口径）；yaw 0 = 相机在南向北看（原版默认视角）。矩阵 column-major
（moderngl 上传口径），右手系，深度 -1..1。
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np
    import numpy.typing as npt

PITCH_DEG = 30.0  # 原版默认 pitch（Camera::init projectionAngle=30，与 projection.py 同源）
FOV_X_DEG = 40.0  # 原版水平 FOV（Camera.cpp:499 camera_fov=40.0 实证）
# ---- MC2 源码常量（Camera.cpp:108-122 逐行实证，2026-12-10 review 对齐）----
# 像素世界 = 世界单位 ×0.25（tile 128wu = 32px）→ 海拔常量同步换算（历史 bug 留痕：
# 首版直接沿用 wu 值当 px，视野 27 tile ≠ 原版 6.8 tile，观感缩 4 倍）。
WU_TO_PX = 0.25
MIN_PERSPECTIVE = 10.0  # Camera.cpp:108
MAX_PERSPECTIVE = 88.0  # Camera.cpp:110
NORM_PERSPECTIVE = 35.0  # Camera.cpp:113 #define NORM_PERSPECTIVE（tiltNormal 复位值）
ALTITUDE_MINIMUM = 140.0  # Camera.cpp:119 AltitudeMinimum=560wu ×0.25
ALTITUDE_MAX_LO = 375.0  # Camera.cpp:120 AltitudeMaximumLo=1500wu ×0.25（pitch=10 时上界）
ALTITUDE_MAX_HI = 400.0  # Camera.cpp:121 AltitudeMaximumHi=1600wu ×0.25（pitch=88 时上界）
ZOOM_RATE = 375.0  # ZoomIn/ZoomOut 线性步进 amount×1500wu ×0.25（Camera.cpp:2464/2492）
DEFAULT_ALTITUDE = 300.0  # Camera.h:352 cameraAltitude=1200wu ×0.25
YAW_MAX_DEG = 180.0  # cameraRotation ±180 归一（Camera.cpp setCameraRotation 口径）
# 裁剪面（Camera.cpp:131-132 NearPlaneDistance=-400/FarPlaneDistance=61555 世界单位；
# D3D 0..1 clip 负 near 口径 → GL 等效正 near；px 换算 ×0.25 = near 100 / far 15389）
NEAR_PX = 100.0
FAR_PX = 15389.0


def _normalize_angle(deg: float) -> float:
    """角度归一 ±180（原版 setCameraRotation 语义）。"""
    angle = deg % 360.0
    if angle > YAW_MAX_DEG:
        angle -= 360.0
    return angle


class Camera3D:
    """MC2 相机语义（lookAt 等价实现）：yaw/pitch/alt/FOV 全参数可调，矩阵管线。

    矩阵为 4×4 numpy（column-major 展平给 moderngl uniformMatrix4x4）。"""

    def __init__(
        self,
        size: tuple[int, int],
        *,
        pitch_deg: float = PITCH_DEG,
        fov_x_deg: float = FOV_X_DEG,
        altitude: float = DEFAULT_ALTITUDE,
    ) -> None:
        self.size = size
        self.target = (640.0, 640.0)  # lookAt 目标（世界像素坐标；原版 cameraShift 语义）
        # T5-10 lookAt 焦点高：0 = 旧口径（z=0 平面焦点——高程区地形面焦点上移，
        # 对象取景偏出画）。消费方（renderer3d）按焦点地形面高写入。
        self.target_z = 0.0
        self.yaw_deg = 0.0  # cameraRotation
        self.pitch_deg = pitch_deg
        self.fov_x_deg = fov_x_deg
        self.altitude = self._clamp_altitude(altitude)

    # ---------------------------------------------------------------- 姿态控制

    def _clamp_altitude(self, value: float) -> float:
        """海拔钳制 [AltitudeMinimum, testMax]（源码 ZoomIn/ZoomOut 同式）。

        testMax = AltitudeMaximumLo + (Hi-Lo)×anglePercent——pitch 越大（越俯视）
        允许拉得越高（Camera.cpp:2445 动态上界口径）。"""
        angle_percent = (self.pitch_deg - MIN_PERSPECTIVE) / (MAX_PERSPECTIVE - MIN_PERSPECTIVE)
        test_max = ALTITUDE_MAX_LO + (ALTITUDE_MAX_HI - ALTITUDE_MAX_LO) * angle_percent
        return max(ALTITUDE_MINIMUM, min(test_max, value))

    def rotate(self, delta_deg: float) -> None:
        """连续 yaw 旋转（Camera::rotateLeft/Right 语义：+=/-= amount，任意步长）。"""
        self.yaw_deg = _normalize_angle(self.yaw_deg + delta_deg)

    def rotate_normal(self) -> None:
        """旋转复位（Camera::rotateNormal：-170°，Camera.cpp:2673）。"""
        self.yaw_deg = -170.0

    def tilt(self, delta_deg: float) -> None:
        """pitch 调整（Camera::tiltUp/Down 合并口径；钳制 MIN..MAX_PERSPECTIVE）。

        源码方向约定：tiltUp -= amount（减 = 抬视点，钳 MIN_PERSPECTIVE）、
        tiltDown += amount（增 = 俯视，钳 MAX_PERSPECTIVE）——本方法 delta 正负
        自带方向，钳制范围一致。"""
        self.pitch_deg = max(MIN_PERSPECTIVE, min(MAX_PERSPECTIVE, self.pitch_deg + delta_deg))

    def tilt_normal(self) -> None:
        """pitch 复位（Camera::tiltNormal：NORM_PERSPECTIVE=35，Camera.cpp:2666）。"""
        self.pitch_deg = NORM_PERSPECTIVE

    def zoom_in(self, amount: float) -> None:
        """拉近 = cameraAltitude 线性减（Camera::ZoomIn：alt -= amount×1500，
        下界 AltitudeMinimum 钳制，Camera.cpp:2464-2467）。"""
        self.altitude = self._clamp_altitude(self.altitude - amount * ZOOM_RATE)

    def zoom_out(self, amount: float) -> None:
        """拉远 = cameraAltitude 线性增（Camera::ZoomOut：alt += amount×1500，
        上界 testMax 钳制，Camera.cpp:2492-2495）。"""
        self.altitude = self._clamp_altitude(self.altitude + amount * ZOOM_RATE)

    def scale_factor(self) -> float:
        """缩放因子（Camera.cpp:505/2447 同式）：1 − (alt−AltitudeMinimum)/testMax。

        ∈0..1——越拉越近 factor 越大；scroll/zoom 步长缩放消费（missiongui
        scrollFactor = scrollInc / scaleFactor）。"""
        angle_percent = (self.pitch_deg - MIN_PERSPECTIVE) / (MAX_PERSPECTIVE - MIN_PERSPECTIVE)
        test_max = ALTITUDE_MAX_LO + (ALTITUDE_MAX_HI - ALTITUDE_MAX_LO) * angle_percent
        return 1.0 - (self.altitude - ALTITUDE_MINIMUM) / test_max

    def _move(self, dir_x: float, dir_y: float, amount_px: float) -> None:
        """target 平移（Camera::moveUp/Down/Left/Right 语义：OppRotate 方向向量 ×
        amount × setPosition——目标点移动，姿态基不变）。"""
        self.target = (self.target[0] + dir_x * amount_px, self.target[1] + dir_y * amount_px)

    def _rotated_axis(self, dir_x: float, dir_y: float) -> tuple[float, float]:
        """方向向量绕 yaw 反向旋转（Camera.cpp:2814 OppRotate(direction, rotation)）。"""
        yaw = math.radians(-self.yaw_deg)
        cos_a, sin_a = math.cos(yaw), math.sin(yaw)
        return (dir_x * cos_a - dir_y * sin_a, dir_x * sin_a + dir_y * cos_a)

    def move_up(self, amount_px: float) -> None:
        """屏幕上方平移（Camera::moveUp 透视分支：direction = OppRotate(0,−1,0)）。"""
        dx, dy = self._rotated_axis(0.0, -1.0)
        self._move(dx, dy, amount_px)

    def move_down(self, amount_px: float) -> None:
        """屏幕下方平移（Camera::moveDown 透视分支：direction = OppRotate(0,1,0)）。"""
        dx, dy = self._rotated_axis(0.0, 1.0)
        self._move(dx, dy, amount_px)

    def move_left(self, amount_px: float) -> None:
        """屏幕左方平移（Camera::moveLeft **透视分支** direction=(1,0)——源码
        透视与正交分支方向向量相反，Camera.cpp:2753 实证）。"""
        dx, dy = self._rotated_axis(1.0, 0.0)
        self._move(dx, dy, amount_px)

    def move_right(self, amount_px: float) -> None:
        """屏幕右方平移（Camera::moveRight 透视分支 direction=(−1,0)，Camera.cpp:2781）。"""
        dx, dy = self._rotated_axis(-1.0, 0.0)
        self._move(dx, dy, amount_px)

    # ---------------------------------------------------------------- 姿态基

    def basis(self) -> tuple[tuple[float, float, float], ...]:
        """(look, up, right) 单位向量（public 口径——billboard 面向等外部消费）。"""
        return self._basis()

    def _basis(self) -> tuple[tuple[float, float, float], ...]:
        """(look, up, right) 单位向量：yaw/pitch 全参数旋转（正交基手工构造）。"""
        yaw = math.radians(self.yaw_deg)
        pitch = math.radians(self.pitch_deg)
        cos_y, sin_y = math.cos(yaw), math.sin(yaw)
        cos_p, sin_p = math.cos(pitch), math.sin(pitch)
        # yaw 0：look=(0, cos_p, -sin_p) 北向下倾；yaw 旋转绕 z（东 x、北 y）。
        # up = right × look（叉积保证正交：up·look = 0，-sin_y sin_p 写法不成立——
        # 实测 up·look = -2 sin_p cos_p，投影 y 偏出屏；lookAt 正交基留痕）。
        look = (sin_y * cos_p, cos_y * cos_p, -sin_p)
        up = (sin_y * sin_p, cos_y * sin_p, cos_p)
        right = (cos_y, -sin_y, 0.0)
        return look, up, right

    def position(self) -> tuple[float, float, float]:
        """相机世界位（目标沿 -look 方向 × altitude；原版 setCameraOrigin 语义）。"""
        look, _up, _right = self._basis()
        tx, ty = self.target
        return (tx - look[0] * self.altitude, ty - look[1] * self.altitude, self.target_z - look[2] * self.altitude)

    # ---------------------------------------------------------------- 矩阵

    def view_matrix(self) -> npt.NDArray[np.float32]:
        """世界 → 相机（标准 lookAt；基向量正交，无剪裁奇异）。"""
        look, up, right = self._basis()
        px, py, pz = self.position()
        # 视变换：行 1..3 为基向量点积（相机系），行 4 平移 = -基 · 相机位
        matrix = _identity()
        matrix[0, 0], matrix[0, 1], matrix[0, 2] = right
        matrix[1, 0], matrix[1, 1], matrix[1, 2] = up
        matrix[2, 0], matrix[2, 1], matrix[2, 2] = -look[0], -look[1], -look[2]
        matrix[0, 3] = -(right[0] * px + right[1] * py + right[2] * pz)
        matrix[1, 3] = -(up[0] * px + up[1] * py + up[2] * pz)
        matrix[2, 3] = look[0] * px + look[1] * py + look[2] * pz  # -(-look·pos)
        matrix[3, 3] = 1.0
        return matrix

    def proj_matrix(self) -> npt.NDArray[np.float32]:
        """透视投影：水平 FOV 锚定针孔模型（Camera.cpp:1899-1905 setOrthogonal
        同构：left = near×tan(hfov/2)，fovy 由画幅比派生）；裁剪面按源码
        NearPlane/FarPlane px 换算（NEAR_PX/FAR_PX）；深度 -1..1（GL 口径）。"""
        width, height = self.size
        near = NEAR_PX
        far = FAR_PX
        fx = (width / 2.0) / math.tan(math.radians(self.fov_x_deg) / 2.0)
        fovy = 2.0 * math.atan((height / 2.0) / fx)
        f = 1.0 / math.tan(fovy / 2.0)
        aspect = width / height
        matrix = _zeros()
        matrix[0, 0] = f / aspect
        matrix[1, 1] = f
        matrix[2, 2] = (far + near) / (near - far)
        matrix[2, 3] = 2.0 * far * near / (near - far)
        matrix[3, 2] = -1.0
        return matrix

    # ---------------------------------------------------------------- 投影

    def world_to_screen(self, point: tuple[float, float, float]) -> tuple[float, float]:
        """世界点 → 屏幕像素（y 下向；对齐 2D world_to_screen 口径供对照断言）。"""
        import numpy as np

        p = np.array([*point, 1.0], dtype=np.float32)
        clip = self.proj_matrix() @ self.view_matrix() @ p
        if clip[3] == 0.0:
            return (0.0, 0.0)
        ndc = clip[:3] / clip[3]
        width, height = self.size
        return (float((ndc[0] + 1.0) / 2.0 * width), float((1.0 - ndc[1]) / 2.0 * height))


def _identity() -> npt.NDArray[np.float32]:
    import numpy as np

    return np.identity(4, dtype=np.float32)


def _zeros() -> npt.NDArray[np.float32]:
    import numpy as np

    return np.zeros((4, 4), dtype=np.float32)
