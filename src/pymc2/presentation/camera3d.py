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
FOV_X_DEG = 40.0  # 原版水平 FOV（alariq/mc2 camera.cpp 口径，projection.py M2 先例）
ALTITUDE_MIN = 200.0  # 缩放下限（原版 AltitudeMinimum 语义的像素世界换算）
ALTITUDE_MAX = 2400.0
YAW_MAX_DEG = 180.0  # cameraRotation ±180 归一（Camera.cpp setCameraRotation 口径）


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
        altitude: float = 1200.0,
    ) -> None:
        self.size = size
        self.target = (640.0, 640.0)  # lookAt 目标（世界像素坐标；原版 cameraShift 语义）
        self.yaw_deg = 0.0  # cameraRotation
        self.pitch_deg = pitch_deg
        self.fov_x_deg = fov_x_deg
        self.altitude = max(ALTITUDE_MIN, min(ALTITUDE_MAX, altitude))

    # ---------------------------------------------------------------- 姿态控制

    def rotate(self, delta_deg: float) -> None:
        """连续 yaw 旋转（原版 rotateLeft/Right 语义，任意步长）。"""
        self.yaw_deg = _normalize_angle(self.yaw_deg + delta_deg)

    def tilt(self, delta_deg: float) -> None:
        """pitch 调整（原版 tiltUp/Down 语义；钳制 15..80 防翻转）。"""
        self.pitch_deg = max(15.0, min(80.0, self.pitch_deg + delta_deg))

    def zoom(self, factor: float) -> None:
        """缩放 = cameraAltitude 语义（factor<1 拉近；ALTITUDE 钳制）。"""
        self.altitude = max(ALTITUDE_MIN, min(ALTITUDE_MAX, self.altitude * factor))

    # ---------------------------------------------------------------- 姿态基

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
        return (tx - look[0] * self.altitude, ty - look[1] * self.altitude, -look[2] * self.altitude)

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
        """透视投影：水平 FOV 锚定（原版口径），竖直随画幅比派生；深度 -1..1。"""
        width, height = self.size
        near = 10.0
        far = 12000.0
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
