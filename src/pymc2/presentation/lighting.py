"""W4 顶点光照：地形法线光照纯函数（零 pygame 依赖）。

设计（docs/W4_DESIGN_20261129.md §2）：
- 光照在世界空间计算，投影层不感知（isometric 观感校准留 M2 里程碑）。
- 亮度系数：8 邻域高差梯度与光照方向的点积加权和——向阳坡 > 1.0、背光坡 < 1.0、
  平地恒 1.0（flat 回归钉：全零梯度 → factor ≡ 1 → 渲染输出逐字节一致，FR-1.3）。
- 常量单处定义（NFR）：光照方向/强度禁止魔法数字散落；越界 tile 视为高程 0
  （与 ElevationGrid.elevation_at 平面延伸口径一致）。
"""

from __future__ import annotations

from pymc2.domain.elevation import ElevationGrid

# 光来自西北（世界坐标方向向量，M2 观感校准点，仅此一处可调）。
LIGHT_DIR = (-1.0, -1.0)
# 每级法线-光照对齐度的亮度增量（FR-1.2 亮度差 ≥10/255 的定标依据：两侧各 2 级高差
# 产生 ≥0.24 差值 ≈ 61/255）。钳制范围 [1-4×STEP, 1+4×STEP] 防极端地形过曝。
LIGHT_STRENGTH_PER_LEVEL = 0.12
_LIGHT_CLAMP = 4 * LIGHT_STRENGTH_PER_LEVEL


def tile_gradient(tile: tuple[int, int], grid: ElevationGrid) -> tuple[float, float]:
    """tile 高程梯度（中心差分，y 向下为正）：地图外按高程 0 平面延伸。"""
    tx, ty = tile
    gx = (grid.elevation_at((tx + 1, ty)) - grid.elevation_at((tx - 1, ty))) / 2.0
    gy = (grid.elevation_at((tx, ty + 1)) - grid.elevation_at((tx, ty - 1))) / 2.0
    return (gx, gy)


def tile_light_factor(grid: ElevationGrid, tile: tuple[int, int]) -> float:
    """tile 亮度系数：法线（≈(-gx,-gy,1)）与西北光方向的点积比例项。

    平地梯度 0 → 恒 1.0；朝西北上坡（gx<0 或 gy<0）> 1.0（向阳）；反之 < 1.0（背光）。
    """
    gx, gy = tile_gradient(tile, grid)
    lx, ly = LIGHT_DIR
    norm = (lx * lx + ly * ly) ** 0.5
    # 光照单位向量与 -梯度（法线水平分量）点积：坡面朝光 → 正值提亮。
    alignment = (lx / norm) * (-gx) + (ly / norm) * (-gy)
    factor = 1.0 + LIGHT_STRENGTH_PER_LEVEL * alignment
    return max(1.0 - _LIGHT_CLAMP, min(1.0 + _LIGHT_CLAMP, factor))


def tile_light_add(grid: ElevationGrid, tile: tuple[int, int]) -> int:
    """渲染直取值：factor → BLEND_RGB_ADD 每通道增量（0 居中，flat 恒 0）。"""
    return round((tile_light_factor(grid, tile) - 1.0) * 255.0 / 2.0)


__all__ = [
    "LIGHT_DIR",
    "LIGHT_STRENGTH_PER_LEVEL",
    "tile_gradient",
    "tile_light_factor",
    "tile_light_add",
]
