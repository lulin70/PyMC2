"""pygame-ce 渲染：程序化地形、机甲方块、血条与弹丸（M1）。

零外部资产：地形由 tile 坐标确定性哈希生成色块，机甲/血条/选中框均为几何绘制。
可选注入 MC2AssetPack（本地 MC2 资产，infrastructure 层加载）：
- 机甲命中精灵时按格子尺寸缩放 blit（血条/选中框/HUD 仍程序化）；
- Wave V1 地形合成：pack 含地面/覆盖资产时改铺 MC2 纹理（V11 起族池分类：草地=
  Forest 派生帧/旧缓存 detail 系列、道路底色=dirt 族泥径 + 2lanedirt 道路 overlay，
  接缝观感优先选帧），pack 无地面资产时地形保持原色块；
- 环境点缀：``plan_decorations`` 确定性撒点 + ``set_decorations`` 注入，非道路
  空 tile 撒树/房精灵，纯装饰不阻挡移动不参与命中（对齐让路协商语义）；
- Wave V2 机甲受损变体：``MECH_DAMAGED_HULL_RATIO`` 以下存活机甲改用 damaged 精灵
  （资产包变体派生，未命中回退基名精灵），无资产包路径渲染输出零改动；
- Wave V3 UI 面板：pack 含 ``buttonlayout1280.fit`` + MCUI 图集时，按官方布局
  （[Statics] 部件 dest + UV 取块）预合成底部面板，画布→屏幕偏移 ``panel_base_offset``
  （水平居中 + 底边锚定，对齐原版 HiresOffsets 语义）；动态信息按官方文本槽位对齐
  绘制程序化文字（RP/任务与托管/dropteam 选中机甲槽/键位提示），布局缺失或零部件
  零解析时完全回退现状 HUD（逐字节不变）。
- P1-A terrace：注入 ``elevation`` 网格（create_game 从 service.elevation 传入）且含丘陵时，
  地形改铺 terrace 版面（顶面上移 + 南侧深色崖壁，行序绘制自然遮挡），机甲/装饰/弹丸/
  移动标记/攻击高亮按所在 tile 高程同步上移，机甲 y 排序键改 (elevation, y)；HUD 状态行
  选中机甲追加 ``ELEV: n``。flat/未注入时渲染输出与现状逐字节一致。
未注入或未命中时保持原色块输出，渲染结果与未加载资产完全一致。
"""

from __future__ import annotations

import hashlib
import math
import random
from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING

import pygame

from pymc2.domain.elevation import ELEVATION_MAX, ElevationGrid
from pymc2.domain.entities.mech import (
    FALL_ROTATION_DEG,
    FALL_SINK_PX,
    HIT_PULSE_S,
    MAP_SIZE_PX,
    MAP_TILES,
    TILE_SIZE_PX,
    Faction,
    JumpPhase,
    Mech,
    WeaponType,
)
from pymc2.domain.entities.turret import Turret
from pymc2.domain.entities.unit import Unit
from pymc2.domain.entities.vehicle import VEHICLE_HEADING_STEPS, Vehicle
from pymc2.domain.scripting.objective import ObjectiveSet, ObjectiveStatus, ObjectiveType  # W1 HUD
from pymc2.domain.systems.ballistic import Projectile
from pymc2.domain.terrain_rules import ROAD_COL, ROAD_ROW, water_tiles_from_grid
from pymc2.infrastructure.mc2_assets import (
    ASE_FALL_FORWARD_SUFFIX,
    ASE_FALL_SUFFIX_BY_DIR,
    ASE_GETUP_SUFFIX_BY_DIR,
    ASE_HIT_SUFFIX_BY_DIR,
    ButtonLayout,
    MC2AssetPack,
    WeaponBoltColors,
    WeaponBoltParams,
)
from pymc2.infrastructure.mesh_render import WALK_PHASE_COUNT, mech_shadow_surface
from pymc2.infrastructure.mission_pak import MissionTerrain  # W1 任务 1：pak 纹理映射数据源
from pymc2.presentation.anim_clock import AnimationClock
from pymc2.presentation.lighting import tile_light_add
from pymc2.presentation.projection import (
    ALTITUDE_SCREEN_PX,
    ELEV_K,
    FOG_COLOR,
    GROUND_K,
    ISO_ANCHOR_X,
    ISO_ANCHOR_Y,
    MECH_WORLD_HEIGHT_PX,
    PROJECTION_ISO,
    PROJECTION_TOP,
    depth_at,
    fog_alpha_at,
    scale_at,
    screen_to_world_iso,
    world_to_screen_iso,
)
from pymc2.presentation.tactical_hud import (
    MINIMAP_SIZE_PX,
    bake_minimap,
    draw_info_window,
    draw_minimap_overlay,
    map_origin_with_panel,
)
from pymc2.services.battle_service import BattleService
from pymc2.services.campaign_state import C_BILLS
from pymc2.services.sensor_service import detect

if TYPE_CHECKING:
    from pymc2.presentation.particles import FXDirector

WINDOW_WIDTH_PX = 1280
WINDOW_HEIGHT_PX = 720

_GRASS_BASE = (58, 96, 44)
_GRASS_VARIATION = 12
_ROAD_COLOR = (72, 72, 76)
_ROAD_DASH_COLOR = (110, 110, 116)
# W9 统一：道路十字常量上提 terrain_rules（2.23 is_road_tile 单一来源），此处别名沿用。
_ROAD_ROW = ROAD_ROW
_ROAD_COL = ROAD_COL

# 2.12 水域动画（M1；W9 D1 返工）：4 帧循环 250ms；正弦相位波纹（帧间波峰波谷
# 亮度差 ≥30）+ 半透明叠加（alpha 分层）+ 深浅两档（邻陆=浅水）+ 岸线泡沫条。
WATER_FRAME_COUNT = 4
WATER_FRAME_INTERVAL_MS = 250
_WATER_DEEP_BASE = (26, 58, 110)  # 深水基色（4 邻全水域/图外）
_WATER_SHALLOW_BASE = (48, 92, 156)  # 浅水基色（贴岸 tile）
_WATER_ALPHA_DEEP = 200  # 半透明叠加率（水面下透出地形纹理）
_WATER_ALPHA_SHALLOW = 220
_WATER_RIPPLE_AMP = 22  # 波纹亮度振幅（峰谷 44，叠加后帧间差 ≥30——E2 阈值断言）
_WATER_WAVE_PERIOD_PX = 32  # 波纹空间周期（对角向，tile 整除 → 相邻 tile 缝合无缝）
_WATER_FOAM_COLOR = (222, 236, 244)  # 岸线泡沫浅色
_WATER_FOAM_ALPHA = 235
# 2.22 森林视觉（W9 目检返工缺陷 1）：程序化树丛 tile——2-3 个深绿圆冠 + 浅绿高光
# （半透明叠在地形上，用户可感知 ×0.8 掩护）；md5 tile 哈希确定性布局，程序化零资产。
_FOREST_CROWN_DARK = (30, 66, 32)
_FOREST_CROWN_LIGHT = (64, 122, 54)
_FOREST_HIGHLIGHT = (104, 168, 88)
_FOREST_ALPHA = 230
# 2.17 热量条动画（M1）：显示值 200ms 线性插值；shutdown 闪烁 2 帧 250ms（2Hz）。
HEAT_LERP_MS = 200
SHUTDOWN_BLINK_FRAMES = 2
SHUTDOWN_BLINK_INTERVAL_MS = 250
# 2.18 弹坑形态（W9 D5）：径向 3 档色阶（中心→边缘）按坑深缩放 + 坑缘描边压暗。
_CRATER_BODY_SHADE = (14, 8, 4)
_CRATER_RIM_SHADE = 26
# 2.20 Fall 接地尘土（W9 D4）：发射进度阈值与落点确定性偏移簇。
FALL_DUST_PROGRESS = 0.85
_FALL_DUST_OFFSETS = ((-6.0, -2.0), (6.0, -3.0), (-10.0, 1.0), (10.0, 2.0), (-3.0, 3.0), (4.0, 4.0))

_MECH_SIZE_PX = 24
# W5R 资产帧基准：机甲 TGA 帧统一缩到 64px 后由深度比 ratio 缩放
# （M2 四轮原版复现：屏幕高 = MECH_WORLD_HEIGHT_PX × 透视 scale，见 projection）。
MECH_SPRITE_PX = 64
# W5 行走动画相位时钟：1 秒步态周期（官方 4800 ticks @30FPS）÷ 相位数 → 125ms/相位。
WALK_PHASE_MS = 1000 // WALK_PHASE_COUNT
_HEALTH_BAR_WIDTH = 28
_HEALTH_BAR_HEIGHT = 4

# Wave V2 机甲受损变体：hull_ratio ≤ 阈值且存活 → 请求 MC2 资产受损精灵（damaged
# 变体 stem 派生，未命中回退基名精灵；无资产包时本常量不参与任何路径，渲染零改动）。
MECH_DAMAGED_HULL_RATIO = 0.5

# Wave V3 UI 面板：buttonlayout1280.fit 官方设计画布 1024×768（布局坐标的参照系）。
PANEL_FIT_CANVAS = (1024, 768)
# 面板槽位文本行距/边距（_font 16px 观感校准，dropteam palette 149px 高容纳 3 行）。
_PANEL_SLOT_PAD_X = 8
_PANEL_SLOT_PAD_Y = 6
_PANEL_LINE_STEP = 15
_DROPTEAM_SLOT_COUNT = 4  # 原版 4 dropteam：选中机甲最多占 4 个槽位

# P1-A terrace：tile 顶面每 1 级高程的屏幕上移量。
# V1.2 顶面分级提亮（BLEND_RGB_ADD，暗部抬升/亮部钳制）；M2 五轮：北缘亮脚线、
# 东/西缘暗条、深色崖壁纯色均退役（平滑坡面表达高度，逐 tile 边缘标记成噪声）。
ELEVATION_STEP_PX = 16
_TINT_PER_LEVEL = 16  # 顶面每级提亮增量（BLEND_RGB_ADD，暗部抬升/亮部钳制）
# W4 崖壁阴影（FR-2.2）：南壁按平滑高差 BLEND_SUB 加深（每级减量，封顶 110）
# ——M2 四轮校准：官方崖壁观感 = 地面纹理暗约 35%/级（160→115），旧 10/30 过浅废弃。
_CLIFF_SHADE_PER_LEVEL = 45
_CLIFF_SHADE_MAX = 110
# M2 五轮：isometric 行带渲染子带高度（tile 一半）——透视 y 映射平滑度 vs
# smoothscale 逐帧成本的折中（缓存一代内仍零逐帧缩放成本）。
_ISO_SUB_BAND_PX = 16
# W4 脚影方向偏移（FR-2.1）：与 LIGHT_DIR 反向（光西北来 → 影东南偏，观感校准点）。
SHADOW_OFFSET_PX = (6, 6)

# W7 键位提示（D9）：追加 M 静音与滚轮缩放（pygame 内置字体无 CJK，提示行 ASCII，
# 中文键位说明见 README；面板模式与回退 HUD 共用同一文案，I8 断言口径）。
_HINT_TEXT = "MOVE: ARROWS/WASD (HOLD=CONT) | FIRE: F | AUTO: Q | M: SOUND | WHEEL: ZOOM"


def panel_base_offset(screen_size: tuple[int, int]) -> tuple[int, int]:
    """buttonlayout1280.fit 画布坐标 → 屏幕坐标的全局偏移（Wave V3）。

    对齐原版 [HiresOffsets] 语义：水平居中（(w−1024)//2）+ 底边锚定（h−768）。
    1280×720 → (128, −48)：面板底边贴窗口底边。"""
    width, height = screen_size
    return ((width - PANEL_FIT_CANVAS[0]) // 2, height - PANEL_FIT_CANVAS[1])


def currency_slot_text(amount: int) -> str:
    """2.32 战役口径单点映射（U22 断言面）：RP 账本存储键不变，展示层统一
    ``C-Bills``（面板槽位/结算/简报三处同源常量 C_BILLS）。"""
    return f"{C_BILLS}: {amount}"


def _heading_direction(heading: int, steps: int) -> tuple[float, float]:
    """朝向桶 → 屏幕单位方向向量（0=北/−y 顺时针；俯视方位角 = heading·(360/steps)°）。"""
    angle = math.radians(heading * (360.0 / steps))
    return (math.sin(angle), -math.cos(angle))


def vehicle_body_polygon(half: int, heading: int) -> list[tuple[float, float]]:
    """2.30 载具车体 8 向方位标识（程序化梯形，纯函数）：车头窄、车尾宽的俯视梯形，
    按 heading（0=北顺时针 45°/步）旋转到屏幕坐标（0=−y 北）。8 向均匀可辨。"""
    long_side = half * 1.0
    nose_w = half * 0.5  # 车头收窄 → 方向可辨
    rear_w = half * 0.9
    local = (
        (-nose_w, -long_side),
        (nose_w, -long_side),
        (rear_w, long_side),
        (-rear_w, long_side),
    )
    angle = math.radians((heading % VEHICLE_HEADING_STEPS) * (360.0 / VEHICLE_HEADING_STEPS))
    cos_a, sin_a = math.cos(angle), math.sin(angle)
    return [(px * cos_a - py * sin_a, px * sin_a + py * cos_a) for px, py in local]


def turret_barrel_end(half: int, heading: int) -> tuple[float, float]:
    """2.30 炮塔条端点（纯函数）：条长 = half×1.2，按 heading（0=北顺时针 22.5°/步，
    机甲 16 桶同口径）指向——独立于车体/基座方位。"""
    dx, dy = _heading_direction(heading, 16)
    return (dx * half * 1.2, dy * half * 1.2)


# Wave V1 地形合成：2lanedirt 序列帧语义（按边缘连通性勘测）——0000=竖直直道
# （上下连通）、0001=水平直道（左右连通）、0002-0005=四向弯道（本图无弯道段，
# 经 resolve_ground("road", seed) 暴露备用）。接缝观感优先：直道段铺对应直帧，
# 十字交点叠两直帧保四向连通。
_ROAD_FRAME_VERTICAL = 0
_ROAD_FRAME_HORIZONTAL = 1

# 环境点缀（纯装饰，不阻挡移动不参与命中）：确定性 seed 撒点，摧毁变体 V2 再接。
Decoration = tuple[int, int, str]  # (tile_x, tile_y, kind)
_DECORATION_COUNT = 120  # M2 六轮：视口内密度对齐官方场景（五轮 60 复检仍偏稀）
_DECORATION_CLUSTERS = 24  # 簇心数（树丛/岩石簇分布）
_DECORATION_CLUSTER_SIZE = 5  # 每簇成员数
_DECORATION_SEED = 20261119
_DECORATION_KINDS: tuple[str, ...] = ("tree", "jungle_tree", "jungle_tree_b", "dead_tree", "greenhouse")
_DECORATION_SIZE_PX = TILE_SIZE_PX

_FACTION_COLORS: dict[Faction, tuple[int, int, int]] = {
    Faction.PLAYER: (70, 130, 230),
    Faction.ENEMY: (210, 70, 60),
}
_MECH_BORDER_COLOR = (20, 24, 28)
_WRECK_COLOR = (60, 60, 66)  # 摧毁残骸（CT/HEAD 全毁爆炸留痕）
_SELECTION_COLOR = (250, 210, 60)
_MOVE_MARKER_COLOR = (250, 150, 40)
# T-B D1 目的地光标参数（程序化近似基准）：角框基准半边 10px / 臂长 5px / 箭头半高
# 4px（世界 20px ≈ 2/3 tile 足迹）；iso 深度缩放下限 3px（远端不消失）。
_MOVE_MARKER_BASE_PX = 20
_MOVE_MARKER_ARM_PX = 5
_MOVE_MARKER_HEAD_PX = 4
_MOVE_MARKER_MIN_HALF_PX = 3
_MOVE_MARKER_MIN_ARM_PX = 2
# T-C4 官方光标帧基准：cursors.fit Cursor0 格 32×32（帧内美术 ≈ 角框 20px 同语义
# 跨度）；iso 深度缩放同源 _unit_depth_scale（units/装饰先例），缺失回退角框。
_MOVE_CURSOR_FRAME_PX = 32
_ATTACK_MARK_COLOR = (255, 96, 64)
_PROJECTILE_COLOR = (255, 230, 120)
# P2 武器三分类弹丸分色（BALLISTIC 保持存量色；ENERGY 青色圆点；MISSILE 橙色方形弹体）。
# A2 官方 WeaponBolt 观感直源口径（weaponbolt.h:53-84 语义，RGB 程序化——A2 裁决留痕）。
_ENERGY_PROJECTILE_COLOR = (90, 220, 255)
_MISSILE_PROJECTILE_COLOR = (255, 150, 60)
_MISSILE_FLAME_COLOR = (255, 200, 110)  # 导弹尾焰（Missile_flare 程序化近似）
_BOLT_TAIL_COLOR = (200, 150, 60)  # 弹体后段暗色（backRGB 前亮后暗语义）
_BEAM_SEGMENTS = 6  # beam 折线段数（wiggle 采样密度）
_BEAM_WIGGLE_PX = 2.5  # 中点横摆幅度（beamWiggle 语义）
_BEAM_FADE_LENGTH_PX = 480.0  # 光束基准长度（相位推进基准）
_ENERGY_BEAM_GLOW_COLOR = (70, 130, 220)  # beam 外层宽束
_ENERGY_BEAM_CORE_COLOR = (225, 245, 255)  # beam 内芯亮线
_LABEL_COLOR = (230, 230, 230)


def _clamp8(value: int) -> int:
    return max(0, min(255, value))


def _grass_color(tile_x: int, tile_y: int) -> tuple[int, int, int]:
    """确定性草色：按 tile 哈希微扰动明度（纹理地形缺资产时的逐格回退色）。"""
    digest = hashlib.md5(f"{tile_x}:{tile_y}".encode()).digest()
    delta = digest[0] % (2 * _GRASS_VARIATION + 1) - _GRASS_VARIATION
    r, g, b = _GRASS_BASE
    return (_clamp8(r + delta), _clamp8(g + delta), _clamp8(b + delta))


def _tile_color(tile_x: int, tile_y: int) -> tuple[int, int, int]:
    """确定性地形色块：道路平直，草地按 tile 哈希微扰动明度。"""
    if tile_y == _ROAD_ROW or tile_x == _ROAD_COL:
        return _ROAD_COLOR
    return _grass_color(tile_x, tile_y)


def _road_frame_indices(tile_x: int, tile_y: int) -> tuple[int, ...]:
    """道路 tile → 2lanedirt 帧号（tile 坐标确定性，接缝观感优先）：直道段用对应
    直帧，十字交点叠两直帧成四向连通。"""
    on_row = tile_y == _ROAD_ROW
    on_col = tile_x == _ROAD_COL
    if on_row and on_col:
        return (_ROAD_FRAME_HORIZONTAL, _ROAD_FRAME_VERTICAL)
    if on_row:
        return (_ROAD_FRAME_HORIZONTAL,)
    return (_ROAD_FRAME_VERTICAL,)


def plan_decorations(
    occupied_tiles: set[tuple[int, int]] | None = None,
    count: int = _DECORATION_COUNT,
    seed: int = _DECORATION_SEED,
) -> tuple[Decoration, ...]:
    """确定性簇状撒点（M2 五轮）：12 簇心 × 5 成员高斯散布（对齐官方场景的树丛/
    岩石簇观感），落点过滤非道路/已占用/越界/去重，不足补均匀抽样（同 seed 同结果）。

    纯装饰语义：返回 (tile_x, tile_y, kind) 供渲染层 blit——不进战斗逻辑、不阻挡
    移动、不参与命中（机甲可自由穿过，对齐让路协商语义）；kind 按序循环取用。
    """
    rng = random.Random(seed)
    occupied = occupied_tiles or set()
    candidates = [
        (x, y)
        for y in range(MAP_TILES)
        for x in range(MAP_TILES)
        if y != _ROAD_ROW and x != _ROAD_COL and (x, y) not in occupied
    ]
    if not candidates:
        return ()
    allowed = set(candidates)
    picked: list[tuple[int, int]] = []
    seen: set[tuple[int, int]] = set()

    def try_add(tile: tuple[int, int]) -> None:
        if tile in allowed and tile not in seen:
            picked.append(tile)
            seen.add(tile)

    for center_x, center_y in rng.sample(candidates, min(_DECORATION_CLUSTERS, len(candidates))):
        while len(picked) < count and len(picked) % _DECORATION_CLUSTER_SIZE != 0:
            break  # 簇内未满也不跨簇补点（保簇状轮廓）
        for _ in range(_DECORATION_CLUSTER_SIZE):
            dx = round(rng.gauss(0.0, 1.2))
            dy = round(rng.gauss(0.0, 1.2))
            try_add((center_x + dx, center_y + dy))
        if len(picked) >= count:
            break
    if len(picked) < count:
        for tile in rng.sample(
            [c for c in candidates if c not in seen], min(count - len(picked), len(candidates) - len(seen))
        ):
            try_add(tile)
    return tuple((x, y, _DECORATION_KINDS[i % len(_DECORATION_KINDS)]) for i, (x, y) in enumerate(picked[:count]))


def _build_terrain_surface() -> pygame.Surface:
    """预渲染整张 40x40 tile 程序化地形（1280x1280），每帧按相机偏移 blit。"""
    surface = pygame.Surface((MAP_SIZE_PX, MAP_SIZE_PX))
    for tile_y in range(MAP_TILES):
        for tile_x in range(MAP_TILES):
            rect = pygame.Rect(tile_x * TILE_SIZE_PX, tile_y * TILE_SIZE_PX, TILE_SIZE_PX, TILE_SIZE_PX)
            surface.fill(_tile_color(tile_x, tile_y), rect)
    for tile_x in range(0, MAP_TILES, 2):
        surface.fill(
            _ROAD_DASH_COLOR,
            pygame.Rect(tile_x * TILE_SIZE_PX + 8, _ROAD_ROW * TILE_SIZE_PX + 14, 16, 4),
        )
    for tile_y in range(0, MAP_TILES, 2):
        surface.fill(
            _ROAD_DASH_COLOR,
            pygame.Rect(_ROAD_COL * TILE_SIZE_PX + 14, tile_y * TILE_SIZE_PX + 8, 4, 16),
        )
    return surface


def _apply_region_tint(surface: pygame.Surface, patch_px: int) -> None:
    """低频明暗区块（M2 对照官方截图校准 2026-12-01）：每 patch_px（缺省 4 tile）
    一块确定性 ±8% 亮度扰动，双线性放大成平滑渐变后 BLEND_MULT 叠加——打破逐 tile
    纹理重复观感（官方地形为大区块连续明暗，非均匀平铺）。一次性烘焙成本。"""
    count = surface.get_width() // patch_px + 1
    small = pygame.Surface((count, count))
    for j in range(count):
        for i in range(count):
            digest = hashlib.md5(f"tint:{i}:{j}".encode()).digest()[0]
            value = 255 - (digest % 35)  # BLEND_MULT 中性 = 255；扰动 0..-13% 亮度（三轮校准加强）
            small.set_at((i, j), (value, value, value))
    patch = pygame.transform.smoothscale(small, surface.get_size())
    surface.blit(patch, (0, 0), special_flags=pygame.BLEND_MULT)


# M2 四轮（原版复现）：连续 colormap 色相校准增益——Forest.jpg 均值 [63,61,29]
# 对齐官方 ref_5 地面均值 [116,105,72] 的 per-channel 增益（一次性烘焙 LUT；
# 六轮复检实测我们 [99,89,65] → 全通道 ×1.17 再校准）。
_BIOME_GAIN = (2.12, 2.03, 2.83)


def _apply_biome_gain(surface: pygame.Surface) -> pygame.Surface:
    """连续 colormap 亮度/色相校准（PIL per-channel LUT，一次性烘焙成本）。"""
    from PIL import Image

    width, height = surface.get_size()
    raw = pygame.image.tobytes(surface, "RGB")
    image = Image.frombytes("RGB", (width, height), raw)
    lut: list[int] = []
    for gain in _BIOME_GAIN:
        lut.extend(min(255, round(i * gain)) for i in range(256))
    calibrated = image.point(lut)
    return pygame.image.frombuffer(calibrated.tobytes(), (width, height), "RGB")


# M2 六轮（原版复现，terrtxm2.cpp resetDetailTexture）：detail 纹理 = colormap 本身，
# 按世界坐标平铺 DetailTextureTilingFactor（mc2_01.fit = 30）次 alpha 叠加在拉伸层上
# ——高频颗粒感来源；缺此层整图被行带放大十几倍成大块糊斑（六轮截图复检定案）。
# 拉伸层另降为低频渐变（128² 往返）：高对比内容（树影）经行带 3-7× 放大成水平条纹，
# 压成平滑大区块色渐变后由 detail 层提供全部高频质感（观感对齐 ref_5 细颗粒）。
_DETAIL_TILING_FACTOR = 30.0
_DETAIL_ALPHA = 200  # 平铺层叠加率（0..255），拉伸层仅余 ~22% 低频色渐变
_STRETCH_BLUR_PX = 128  # 拉伸层低频化目标边长
# 颗粒逐通道向均值收缩（官方 ref_5 std [28,18,10] 定标：全对比下 R 0.82 / G 0.25 /
# B 0.18——六轮实测反推）。
_DETAIL_CONTRAST = (0.82, 0.25, 0.18)
_DECORATION_MAX_PX = 64  # 装饰放大封顶（TGL 源为多对象拼合图集，过度放大穿帮）


def _apply_detail_tiles(surface: pygame.Surface) -> None:
    """colormap 30× 平铺 detail 层（一次性烘焙成本）：整面缩到 step² 后逐格 alpha
    blit 回全图（世界坐标对齐原版 UV = 世界偏移 × factor/mapside）。源图非无缝
    → 奇数行列镜像翻转（边缘连续，消平铺接缝的块状感）。"""
    width, height = surface.get_size()
    step = max(1, round(width / _DETAIL_TILING_FACTOR))
    chunk = pygame.transform.smoothscale(surface, (step, step))
    chunk = _shrink_contrast(chunk, _DETAIL_CONTRAST)
    chunk.set_alpha(_DETAIL_ALPHA)
    flip_x = pygame.transform.flip(chunk, True, False)
    flip_y = pygame.transform.flip(chunk, False, True)
    flip_xy = pygame.transform.flip(chunk, True, True)
    for iy, y in enumerate(range(0, height, step)):
        for ix, x in enumerate(range(0, width, step)):
            tile = chunk if not iy % 2 else flip_y
            if ix % 2:
                tile = flip_xy if iy % 2 else flip_x
            surface.blit(tile, (x, y))


def _shrink_contrast(surface: pygame.Surface, factors: tuple[float, float, float]) -> pygame.Surface:
    """RGB 逐通道向自身均值收缩 factors（0=恒均值，1=不变；PIL LUT，烘焙期一次性）。"""
    from PIL import Image, ImageStat

    width, height = surface.get_size()
    raw = pygame.image.tobytes(surface, "RGB")
    image = Image.frombytes("RGB", (width, height), raw)
    means = [round(v) for v in ImageStat.Stat(image).mean]
    luts: list[int] = []
    for channel in range(3):
        factor = factors[channel]
        mean = means[channel]
        luts.extend(max(0, min(255, round(mean + (i - mean) * factor))) for i in range(256))
    out = image.point(luts)
    return pygame.image.frombuffer(out.tobytes(), (width, height), "RGB")


def _apply_low_frequency_gradient(surface: pygame.Surface) -> None:
    """拉伸层低频化（一次性烘焙成本）：缩到 _STRETCH_BLUR_PX² 再放大回原尺寸，
    保留大区块色相渐变、去除会被行带放大的高频内容（水平条纹来源）。"""
    width, height = surface.get_size()
    small = pygame.transform.smoothscale(surface, (_STRETCH_BLUR_PX, _STRETCH_BLUR_PX))
    surface.blit(pygame.transform.smoothscale(small, (width, height)), (0, 0))


def _fill_road_dashes(
    surface: pygame.Surface, tile_x: int, tile_y: int, origin: tuple[int, int] = (0, 0), ss: int = 1
) -> None:
    """程序化道路虚线（逐 tile 版，rect 均落在本 tile 内）：与 _build_terrain_surface
    的整幅虚线逐像素等价（行虚线 tile_x 偶数、列虚线 tile_y 偶数）。

    ss>1（M2 2× 烘焙）：虚线画在 1× 临时 tile 上整块放大贴制（保比例与柔化一致）。"""
    if ss == 1:
        if tile_y == _ROAD_ROW and tile_x % 2 == 0:
            surface.fill(
                _ROAD_DASH_COLOR,
                pygame.Rect(tile_x * TILE_SIZE_PX + 8, _ROAD_ROW * TILE_SIZE_PX + 14, 16, 4),
            )
        if tile_x == _ROAD_COL and tile_y % 2 == 0:
            surface.fill(
                _ROAD_DASH_COLOR,
                pygame.Rect(_ROAD_COL * TILE_SIZE_PX + 14, tile_y * TILE_SIZE_PX + 8, 4, 16),
            )
        return
    temp = pygame.Surface((TILE_SIZE_PX, TILE_SIZE_PX))
    _fill_road_dashes(temp, tile_x, tile_y)
    surface.blit(pygame.transform.smoothscale(temp, (TILE_SIZE_PX * ss, TILE_SIZE_PX * ss)), origin)


class Renderer:
    """把 BattleService 状态绘制到屏幕（相机平移，无缩放）。"""

    def __init__(
        self,
        screen: pygame.Surface,
        asset_pack: MC2AssetPack | None = None,
        elevation: ElevationGrid | None = None,
        mission_terrain: MissionTerrain | None = None,  # W1 任务 1：pak 纹理映射数据源
        objectives: ObjectiveSet | None = None,  # W1 任务 2：HUD 目标面板数据源
        projection: str = PROJECTION_TOP,  # W3 斜投影 MVP：top（存量缺省）/isometric
    ) -> None:
        self.screen = screen
        self._assets = asset_pack
        # P1-A 高程单一数据源（create_game 从 service.elevation 注入）；None = flat 语义。
        self._elevation = elevation
        # W7：平坦快路径标志（is_flat 网格 → _render_elevation 恒 0，FX/高程热路径免逐格求和）。
        self._render_flat = elevation is None or elevation.is_flat()
        # M2 六轮：顶点插值提亮图（terrace 烘焙时构建；flat/未注入恒 None）。
        self._vertex_tint: pygame.Surface | None = None
        # W3 斜投影：top 恒等存量（逐字节回归钉）；isometric 走 W5R 透视分支（仅渲染层，
        # 逻辑层世界坐标不变——设计 §1 依赖方向）。
        self._iso = projection == PROJECTION_ISO
        # W5R 行带条带缓存（一代：cam_y 32px 量化跨档清空，防每帧 40 次 smoothscale）。
        # W7：量化键扩为 (cam_y 档, alt 档)——缩放档切换同代失效（D3 防往返错档）。
        self._strip_cache: dict[tuple[int, int], pygame.Surface] = {}
        self._strip_cam_quant: tuple[int, int] = (-1, -1)
        # W7 缩放档 altitude（D2/D3：isometric 专属三档；top 恒 ALTITUDE_SCREEN_PX
        # 无效果——FR-4.1 回归钉）。缺省 = 存量现档，默认渲染输出逐字节不变。
        self._altitude = ALTITUDE_SCREEN_PX
        # W7 粒子层（D6 默认零耦合：None → render 输出与存量逐字节一致）。
        self._particle_layer: FXDirector | None = None
        # W7 最近一帧 render 的相机 top-left（粒子层世界→屏幕换算输入；render 前恒原点）。
        self._last_cam: tuple[float, float] = (0.0, 0.0)
        # W1 任务 1：pak 纹理映射（mission_terrain.terrain.tiles 提供 texture_id + terrain_type）
        self._mission_terrain = mission_terrain
        # 2.12 水域 tile 集合（pak water 旗标 / terrain_type / 高度 0+色带回退统一判定；
        # 无 pak → 空集 → 渲染零改动）。
        self._water_tiles = (
            water_tiles_from_grid(mission_terrain.terrain) if mission_terrain is not None else frozenset()
        )
        self._water_frames: tuple[pygame.Surface, ...] | None = None
        # W9 D1：程序化水 tile 缓存（帧, 深浅档）/ 资产帧半透明副本缓存 / 泡沫条缓存。
        self._water_tile_cache: dict[tuple[int, int], pygame.Surface] = {}
        self._water_alpha_cache: dict[tuple[int, int], pygame.Surface] = {}
        self._foam_cache: dict[int, pygame.Surface] = {}
        # W9 E2：iso 透视缩放水贴片缓存（来源档, tier/边向, 缩放边长）——与地形行带
        # 同源 scale_at；top 不消费（零改动）。
        self._water_iso_cache: dict[tuple[object, ...], pygame.Surface] = {}
        # 2.22 森林 tile 集合（W9 目检返工缺陷 1：判定源 = BattleService.forest_tiles
        # 注入集合，terrain_rules 同源；set_forest_tiles 注入口，空集 → 渲染零改动）。
        self._forest_tiles: frozenset[tuple[int, int]] = frozenset()
        # 程序化树丛 tile 缓存（tile 坐标键，同 tile 恒同形）/ iso 透视缩放副本缓存
        # （与 _water_iso_cache 同款；top 不消费）。
        self._forest_tile_cache: dict[tuple[int, int], pygame.Surface] = {}
        self._forest_iso_cache: dict[tuple[object, ...], pygame.Surface] = {}
        # W9 D4：fall 接地尘土发射留痕（每机甲每次倒地一发）。
        self._fall_dust_done: set[str] = set()
        # W9 D5：崖壁纵向渐变遮罩缓存 (shade, band_h) / 弹坑 SUB 遮罩缓存。
        self._cliff_gradient_cache: dict[tuple[int, int], pygame.Surface] = {}
        self._crater_overlay_cache: dict[tuple[int, int, tuple[int, ...]], pygame.Surface] = {}
        # W1 任务 2：HUD 目标面板（objectives 提供三分类目标状态）
        self._objectives = objectives
        # 2.17 热量条显示值（unit id → lerp 平滑值，AnimationClock 驱动）。
        self._heat_display: dict[str, float] = {}
        # M1 渲染层唯一时间时钟（main.run_frame 经 advance_animation 注入 dt；
        # 测试确定性注入）。
        self._clock = AnimationClock()
        # W6 战术地图底图（D2）：随地形烘焙，_apply_terrain_surface 内重建。
        self._minimap_base: pygame.Surface | None = None
        # 2.28 传感器雷达（M6）：感知过滤半径（None = 关闭，minimap 输出与存量逐字节
        # 一致；组合根 main 会话启用 DEFAULT_SENSOR_RADIUS_TILES）。
        self.sensor_radius_tiles: float | None = None
        # 2.20 Fall 倒地动画（M5）：注入式激活（批 A 道路/批 B 雷达先例沿用）——
        # 默认关（False = 击毁即残骸，W7/M3/V2 destroy 残骸像素回归钉零扰动）；
        # 组合根 main 会话启用。实体 Fall 状态机常开，本开关只控制渲染消费。
        self.fall_enabled: bool = False
        self._apply_terrain_surface(*self._build_terrain())
        self._decorations: tuple[Decoration, ...] = ()
        self._font: pygame.font.Font | None = None
        self._font_bold: pygame.font.Font | None = None
        try:
            pygame.font.init()
            self._font = pygame.font.Font(None, 16)
            self._font_bold = pygame.font.Font(None, 20)  # W1 HUD 面板标题字体
            self._font_bold.set_bold(True)
        except Exception:  # noqa: BLE001 - 无字体环境下降级为无标签
            self._font = None
            self._font_bold = None
        # W8 全 UI 换装：官方 .d3f 字形优先（agency fb——官方观感；中文串整条回退
        # 系统字体 = gos_DBCS 运行时语义）。资产缺档/解析失败 → 系统字体恒等
        # （存量零改动）。
        if self._assets is not None:
            for slot, size in ((self._font, 16), (self._font_bold, 20)):
                official = self._assets.official_font(size)
                if official is not None and slot is not None:
                    from pymc2.infrastructure.d3f_font import OfficialFontAdapter

                    adapter = OfficialFontAdapter(official, size)  # type: ignore[arg-type]
                    if slot.get_bold():  # bold 状态随基类构造重置——换装后恢复
                        adapter.set_bold(True)
                    if slot is self._font:
                        self._font = adapter
                    else:
                        self._font_bold = adapter
        # Wave V3 UI 面板：布局/部件在 __init__ 一次性预合成（布局坐标随资产固定，
        # 不随帧变化）；panel_offset 随窗口尺寸计算（1280×720 → (128, −48)）。
        self._layout = self._assets.button_layout if self._assets is not None else None
        self._panel = self._build_panel_surface()
        self._panel_offset = panel_base_offset(self.screen.get_size())

    def draw_settlement_overlay(self, title: str, lines: Sequence[str]) -> None:
        """任务结算遮罩层：半透明黑底 + 居中标题/摘要行（窗口内结算呈现）。

        字体环境缺失时静默降级为纯遮罩（无文字），不阻塞结算流程。
        """
        veil = pygame.Surface(self.screen.get_size(), pygame.SRCALPHA)
        veil.fill((0, 0, 0, 180))
        self.screen.blit(veil, (0, 0))
        if self._font is None:
            return
        width, height = self.screen.get_size()
        title_surf = self._font.render(title, True, (255, 210, 90))
        self.screen.blit(title_surf, title_surf.get_rect(midtop=(width // 2, height // 3)))
        y = height // 3 + title_surf.get_height() + 12
        for line in lines:
            line_surf = self._font.render(line, True, (230, 230, 230))
            self.screen.blit(line_surf, line_surf.get_rect(midtop=(width // 2, y)))
            y += line_surf.get_height() + 6

    def _build_terrain(self) -> tuple[pygame.Surface, int]:
        """pack 含地面/覆盖资产 → MC2 纹理地形；否则程序化色块（逐字节不变）。

        P1-A：高程网格含丘陵时改铺 terrace 版面并返回版面 y 偏移（flat/未注入 →
        原路径零改动，偏移 0）。"""
        assets = self._assets
        if assets is not None and assets.has_ground_assets:
            surface = self._build_textured_terrain_surface(assets)
        else:
            surface = _build_terrain_surface()
        if self._elevation is None or self._elevation.is_flat():
            return surface, 0
        return self._terraced_terrain_surface(surface), ELEVATION_MAX * ELEVATION_STEP_PX

    def _terraced_terrain_surface(self, base: pygame.Surface) -> pygame.Surface:
        """terrace 版面（P1-A；V1.2 可读性增强）：底图下移 ELEVATION_MAX*STEP 预留顶部
        抬升空间，逐 tile 自北向南（行序）覆盖绘制——顶面 = 原tile 纹理区上移 e*STEP
        并按级提亮（高处更亮，BLEND_RGB_ADD），北邻更低补亮脚线、东/西邻更低补侧缘
        暗条（纯 Y 投影零宽侧面的近似），南邻更低补深色崖壁（高度 = 高差×STEP，两端
        精确衔接）；地图边缘越界视为 0 → 边缘崖壁/脚线照画。行序使高层顶面正确压住
        北邻低层底边。"""
        assert self._elevation is not None
        grid = self._elevation
        offset = ELEVATION_MAX * ELEVATION_STEP_PX
        surface = pygame.Surface((MAP_SIZE_PX, MAP_SIZE_PX + offset))
        surface.blit(base, (0, offset))
        tint_map = self._build_vertex_tint_map()
        self._vertex_tint = tint_map  # 测试同源取样（顶点插值提亮的期望值基准）
        for tile_y in range(MAP_TILES):
            for tile_x in range(MAP_TILES):
                # M2 五轮：渲染级平滑高程（顶点插值语义）——分数级 shift/高差/提亮，
                # 单丘成缓坡；提亮 = round(PER_LEVEL×re) 逐 tile 连续（无档位台阶）。
                e = self._render_elevation((tile_x, tile_y))
                top_rect = pygame.Rect(tile_x * TILE_SIZE_PX, tile_y * TILE_SIZE_PX, TILE_SIZE_PX, TILE_SIZE_PX)
                if e <= 0:
                    # M2 六轮：平地 tile 若临丘（角点提亮 >0）也叠渐变提亮（不重画面，
                    # 无位移）——丘缘渐变跨 tile 连续，无接缝。
                    if self._tile_max_corner_elevation(tile_x, tile_y) > 0:
                        grad = tint_map.subsurface((top_rect.x, top_rect.y, TILE_SIZE_PX, TILE_SIZE_PX))
                        surface.blit(grad, top_rect.topleft, special_flags=pygame.BLEND_RGB_ADD)
                    continue
                shift = e * ELEVATION_STEP_PX
                # 同逻辑层内南邻平滑值更低 → 本面下缘补拉伸条带（连续坡面，消硬接缝）；
                # 逻辑崖壁（南邻逻辑更低）走崖壁分支，不在此补。
                south_same_level = grid.elevation_at((tile_x, tile_y + 1)) >= grid.elevation_at((tile_x, tile_y))
                re_south = self._render_elevation((tile_x, tile_y + 1))
                face_h = TILE_SIZE_PX + (max(0, round((e - re_south) * ELEVATION_STEP_PX)) if south_same_level else 0)
                face = base.subsurface((top_rect.x, top_rect.y, TILE_SIZE_PX, TILE_SIZE_PX))
                if face_h != TILE_SIZE_PX:
                    face = pygame.transform.scale(face, (TILE_SIZE_PX, face_h))
                face_y = round(top_rect.y - shift + offset)
                surface.blit(face, (top_rect.x, face_y))
                # 亮度合成（M2 六轮）：顶点插值渐变 = 高程提亮 + W4 方向光（两者并入
                # _build_vertex_tint_map，逐 tile 均匀 fill 退役）；崖壁压暗保持逐 tile。
                e_log = grid.elevation_at((tile_x, tile_y))
                grad = tint_map.subsurface((top_rect.x, top_rect.y, TILE_SIZE_PX, TILE_SIZE_PX))
                if face_h != TILE_SIZE_PX:
                    grad = pygame.transform.scale(grad, (TILE_SIZE_PX, face_h))
                surface.blit(grad, (top_rect.x, face_y), special_flags=pygame.BLEND_RGB_ADD)
                # M2 五轮（官方观感对齐）：脚线/侧缘暗条退役——平滑坡面已表达高度，
                # 逐 tile 边缘标记在丘陵密布图上呈棋盘噪声；崖壁仅保留显著落差
                # （平滑高差 ≥ 半 tile），阴影量随平滑高差（缓坡浅、陡坡深）。
                if grid.elevation_at((tile_x, tile_y + 1)) < e_log:
                    e_south = self._render_elevation((tile_x, tile_y + 1))
                    band_h = round((e - e_south) * ELEVATION_STEP_PX)
                    if band_h < 8:
                        continue  # 平滑高差 < 半 tile：缓坡不画崖壁（官方观感）
                    band_rect = pygame.Rect(
                        tile_x * TILE_SIZE_PX,
                        round(tile_y * TILE_SIZE_PX + TILE_SIZE_PX - shift + offset),
                        TILE_SIZE_PX,
                        band_h,
                    )
                    # M2 四轮（原版复现）：崖壁 = 本 tile 顶面纹理拉伸 + 压暗
                    # （原版真 3D 斜面纹理连续、光照暗一档；旧纯色黑块观感退役）。
                    cliff = pygame.transform.scale(base.subsurface(top_rect), band_rect.size)
                    surface.blit(cliff, band_rect.topleft)
                    cliff_add = round(_TINT_PER_LEVEL * e)
                    if cliff_add > 0:
                        surface.fill(
                            (cliff_add, cliff_add, cliff_add),
                            band_rect,
                            special_flags=pygame.BLEND_RGB_ADD,
                        )
                    shade = min(_CLIFF_SHADE_MAX, round(_CLIFF_SHADE_PER_LEVEL * (e - e_south)))
                    # W9 D5：崖壁压暗改纵向渐变（上/中段全量阴影、下段线性过渡回
                    # 崖壁纹理色）——消近黑矩形硬底边；条带中部像素仍为全量阴影
                    # （P1-A 崖壁像素钉采样口径不变）。
                    surface.blit(
                        self._cliff_gradient_surface(shade, band_h),
                        band_rect.topleft,
                        special_flags=pygame.BLEND_RGB_SUB,
                    )
        # W9 D5：弹坑形态覆盖（径向 3 档色阶 + 坑缘描边；无 crater 留痕零改动）。
        self._apply_crater_overlays(surface, offset)
        return surface

    def _cliff_gradient_surface(self, shade: int, band_h: int) -> pygame.Surface:
        """崖壁纵向渐变 SUB 遮罩（W9 D5，缓存键 (shade, band_h)）：行 0..band_h//2
        全量 shade（含条带中部——P1-A 像素钉采样行），其下线性减弱到底行趋 0
        （渐变回崖壁纹理色）。band_h 恒偶（平滑高差 ×16）。"""
        key = (shade, band_h)
        cached = self._cliff_gradient_cache.get(key)
        if cached is not None:
            return cached
        surface = pygame.Surface((TILE_SIZE_PX, band_h))
        half = band_h // 2
        for row in range(band_h):
            value = shade if row <= half else round(shade * (1.0 - (row - half) / (band_h - half)))
            surface.fill((value, value, value), pygame.Rect(0, row, TILE_SIZE_PX, 1))
        self._cliff_gradient_cache[key] = surface
        return surface

    def _apply_crater_overlays(self, surface: pygame.Surface, offset: int) -> None:
        """弹坑形态覆盖（W9 D5）：MutableElevationGrid.crater 留痕 tile 上叠径向
        渐变压暗（中心深 → 边缘 3 档色阶过渡到地形色，强度按坑深缩放）+ 贴陆
        坑缘 2px 深色描边。offset = 版面顶部预留（bake 期显式传入——首次构造时
        实例属性 _terrain_y_offset 尚未落位）。只读 ElevationGrid 无留痕 → 零
        改动；flat 网格 crater 钳 0 无降级 → 空留痕零改动。"""
        grid = self._elevation
        crater_tiles = getattr(grid, "crater_tiles", None)
        if not crater_tiles or grid is None:
            return
        centers = getattr(grid, "crater_centers", ())
        blit = surface.blit
        for tile_x, tile_y in sorted(crater_tiles):
            tile = (tile_x, tile_y)
            shift = round(self._render_elevation(tile) * ELEVATION_STEP_PX)
            top = pygame.Rect(
                tile_x * TILE_SIZE_PX,
                round(tile_y * TILE_SIZE_PX - shift + offset),
                TILE_SIZE_PX,
                TILE_SIZE_PX,
            )
            own = grid.elevation_at(tile)
            depth = max(1, min(3, max(grid.elevation_at(n) for n in self._cross_neighbors(tile)) - own))
            band = 0
            if centers:
                t = min(math.hypot(tile_x - cx, tile_y - cy) / (radius + 0.5) for cx, cy, radius in centers)
                band = min(2, int(t * 3))
            rim = self._crater_rim_edges(tile, crater_tiles)
            blit(self._crater_overlay_surface(band, depth, rim), top.topleft, special_flags=pygame.BLEND_RGB_SUB)
            # T-C3 官方烧灼纹理叠加（Scorch RGBA alpha 烟熏，渐变压暗之上互补——官方
            # 痕迹 + 坑深几何双层语义）；seed 由 tile 坐标确定性派生（禁随机源先例）。
            # 无资产/未命中零 blit → 输出与存量恒等（回退口径）。
            if self._assets is not None:
                overlay = self._assets.crater_overlay((tile_x * 2654435761 ^ tile_y * 40503) & 0x7FFFFFFF, TILE_SIZE_PX)
                if overlay is not None:
                    blit(overlay, top.topleft)

    @staticmethod
    def _cross_neighbors(tile: tuple[int, int]) -> tuple[tuple[int, int], ...]:
        """tile 十字四邻（越界坐标原样返回，elevation_at 越界视为 0）。"""
        tile_x, tile_y = tile
        return ((tile_x, tile_y - 1), (tile_x, tile_y + 1), (tile_x - 1, tile_y), (tile_x + 1, tile_y))

    @staticmethod
    def _crater_rim_edges(tile: tuple[int, int], crater_tiles: frozenset[tuple[int, int]]) -> tuple[int, ...]:
        """弹坑 tile 贴陆（图内非弹坑 tile）的边向（0=N/1=E/2=S/3=W；图外不算陆）。"""
        tile_x, tile_y = tile
        edges = []
        for x, y, edge in (
            (tile_x, tile_y - 1, 0),
            (tile_x + 1, tile_y, 1),
            (tile_x, tile_y + 1, 2),
            (tile_x - 1, tile_y, 3),
        ):
            if 0 <= x < MAP_TILES and 0 <= y < MAP_TILES and (x, y) not in crater_tiles:
                edges.append(edge)
        return tuple(edges)

    def _crater_overlay_surface(self, band: int, depth: int, rim_edges: tuple[int, ...]) -> pygame.Surface:
        """弹坑 SUB 遮罩（W9 D5，缓存键 (档位, 坑深, 缘向)）：3 档径向色阶压暗 +
        坑缘 2px 描边（弹坑内逐 tile 距离分档已由 band 编码，本面按档位给强度）。"""
        key = (band, depth, rim_edges)
        cached = self._crater_overlay_cache.get(key)
        if cached is not None:
            return cached
        shade = min(60, _CRATER_BODY_SHADE[band] * depth)
        surface = pygame.Surface((TILE_SIZE_PX, TILE_SIZE_PX))
        surface.fill((shade, shade, shade))
        rim_shade = min(90, _CRATER_RIM_SHADE * depth)
        for edge in rim_edges:
            if edge in (0, 2):  # 北/南缘：水平描边条
                rect = pygame.Rect(0, 0 if edge == 0 else TILE_SIZE_PX - 2, TILE_SIZE_PX, 2)
            else:  # 东/西缘：竖直描边条
                rect = pygame.Rect(0 if edge == 3 else TILE_SIZE_PX - 2, 0, 2, TILE_SIZE_PX)
            surface.fill((rim_shade, rim_shade, rim_shade), rect)
        self._crater_overlay_cache[key] = surface
        return surface

    def _build_textured_terrain_surface(self, assets: MC2AssetPack) -> pygame.Surface:
        """MC2 纹理地形（Wave V1）：M2 四轮改原版 terrainTextures2 连续 colormap 语义——
        grass 族生物群系整图（Random_Maps JPG）整幅连续铺贴（tile 间无缝，破拼贴感），
        道路 tile 叠 2lanedirt overlay；整图未命中回退 V11 逐 tile 族池链（旧缓存兼容）。
        单 tile 解析失败逐格回退程序化色块/虚线（部分资产包优雅降级）。

        2× 超采样烘焙（M2 三轮）：纹理 smoothscale 贴制 2560² 面板，整面缩回 1× 柔化。"""
        ss = 2  # 超采样倍率（一次性烘焙成本，行带渲染逐帧缩放前先柔化）
        panel_px = MAP_SIZE_PX * ss
        sheet = assets.biome_sheet("grass")
        if sheet is not None:
            surface = _apply_biome_gain(pygame.transform.smoothscale(sheet, (panel_px, panel_px)))
            _apply_low_frequency_gradient(surface)  # M2 六轮：拉伸层低频化（去行带条纹）
            _apply_detail_tiles(surface)  # M2 六轮：detail 平铺层（高频颗粒，去大块糊斑）
            for tile_y in range(MAP_TILES):
                for tile_x in range(MAP_TILES):
                    if tile_y == _ROAD_ROW or tile_x == _ROAD_COL:
                        rect = pygame.Rect(
                            tile_x * TILE_SIZE_PX * ss, tile_y * TILE_SIZE_PX * ss, TILE_SIZE_PX * ss, TILE_SIZE_PX * ss
                        )
                        self._fill_road_tile(
                            surface, assets, rect, tile_x, tile_y, tile_x + tile_y, ss, paint_base=False
                        )
        else:
            surface = pygame.Surface((panel_px, panel_px))
            for tile_y in range(MAP_TILES):
                for tile_x in range(MAP_TILES):
                    rect = pygame.Rect(
                        tile_x * TILE_SIZE_PX * ss, tile_y * TILE_SIZE_PX * ss, TILE_SIZE_PX * ss, TILE_SIZE_PX * ss
                    )
                    digest = hashlib.md5(f"{tile_x}:{tile_y}".encode()).digest()
                    if tile_y == _ROAD_ROW or tile_x == _ROAD_COL:
                        self._fill_road_tile(surface, assets, rect, tile_x, tile_y, digest[1], ss)
                    else:
                        self._fill_grass_tile(surface, assets, rect, tile_x, tile_y, digest[1], ss)
        _apply_region_tint(surface, 4 * TILE_SIZE_PX * ss)  # 低频明暗区块（官方大区块明暗语义）
        return pygame.transform.smoothscale(surface, (MAP_SIZE_PX, MAP_SIZE_PX))

    def _fill_grass_tile(
        self,
        surface: pygame.Surface,
        assets: MC2AssetPack,
        rect: pygame.Rect,
        tile_x: int,
        tile_y: int,
        seed: int,
        ss: int = 1,
    ) -> None:
        """草地 tile：W1 任务 1 pak 纹理优先 → V11 族池 grass 纹理回退。

        路径：
            1. pak terrain.tiles[row][col].texture_id → assets.ground_tile_by_index()
            2. texture_id=None / pak 未注入 → V11 草地族池（Forest 派生帧）
            3. grass 池空 → dirt 池回退
            4. dirt 池空 → 程序化哈希草色
        """
        # W1 任务 1：pak 纹理查表优先（需要将 (tile_x, tile_y) → (row, col) MC2 坐标系）
        px = TILE_SIZE_PX * ss  # M2 校准：ss=2 时纹理 2× 贴制（烘焙末整面缩回柔化）
        texture = None
        if self._mission_terrain is not None:
            # tile_y = row（北→南行增），tile_x = col（西→东列增）
            terrain = self._mission_terrain.terrain
            if tile_y < len(terrain.tiles) and tile_x < len(terrain.tiles[tile_y]):
                tile_data = terrain.tiles[tile_y][tile_x]
                if tile_data.texture_id is not None and assets.knows_texture(tile_data.texture_id):
                    # pak texture_id → TGA 查表（索引命中才启用，W1 §1.4.1 门控；
                    # 未命中回退 JPG 池——Day-1 实测 textureData 为打包 RGBA 颜色，
                    # 索引假设证伪，盲目查表会全图命中 undefined.tga 品红占位）
                    # ground_tile_by_index 已处理缩放（返回 64×64 px），按 px 取用
                    indexed_texture = assets.ground_tile_by_index(
                        tile_data.texture_id,
                        tile_data.terrain_type or 0,
                        fallback_kind="grass",
                    )
                    if indexed_texture is not None:
                        if indexed_texture.get_size() != (px, px):
                            texture = pygame.transform.scale(indexed_texture, (px, px))
                        else:
                            texture = indexed_texture

        # 回退路径：V11 JPG 池草地纹理（Forest 派生帧，旧缓存回退 detail 系列）
        if texture is None:
            texture = assets.scaled_ground_tile("grass", seed, px)
        if texture is None:
            texture = assets.scaled_ground_tile("dirt", seed, px)
        if texture is not None:
            # M2 三轮校准：按 tile 哈希镜像翻转（4 变体）——纯色贴图重复排列的
            # 拼贴感破除（官方地形为大区块连续纹理，无逐 tile 重复观感）。
            variant = seed % 4
            if variant in (1, 3):
                texture = pygame.transform.flip(texture, True, False)
            if variant in (2, 3):
                texture = pygame.transform.flip(texture, False, True)
            surface.blit(texture, rect.topleft)
        else:
            surface.fill(_grass_color(tile_x, tile_y), rect)

    def _fill_road_tile(
        self,
        surface: pygame.Surface,
        assets: MC2AssetPack,
        rect: pygame.Rect,
        tile_x: int,
        tile_y: int,
        seed: int,
        ss: int = 1,
        paint_base: bool = True,
    ) -> None:
        """道路 tile：W1 任务 1 pak 纹理优先底色 → V11 dirt 族泥径回退 + 2lanedirt overlay。

        M2 四轮：连续 colormap 模式（paint_base=False）跳过底色——道路 overlay 直接
        叠在整幅连续纹理上（原版 overlay 语义）；paint_base=True 保逐 tile 回退链。

        路径：
            1. pak texture_id → assets.ground_tile_by_index(fallback_kind="dirt")
            2. texture_id=None / pak 未注入 → V11 dirt 族底色（Desert 派生帧）
            3. dirt 池空 → grass 池回退 → 程序化草色
            4. overlay：2lanedirt 序列（tile 坐标确定性选帧）→ 程序化虚线
        """
        # W1 任务 1：pak 纹理查表优先（底色）
        px = TILE_SIZE_PX * ss
        base = None
        if paint_base and self._mission_terrain is not None:
            terrain = self._mission_terrain.terrain
            if tile_y < len(terrain.tiles) and tile_x < len(terrain.tiles[tile_y]):
                tile_data = terrain.tiles[tile_y][tile_x]
                if tile_data.texture_id is not None and assets.knows_texture(tile_data.texture_id):
                    # 索引命中才查表（W1 §1.4.1 门控，同 _fill_grass_tile）
                    indexed_texture = assets.ground_tile_by_index(
                        tile_data.texture_id,
                        tile_data.terrain_type or 0,
                        fallback_kind="dirt",  # 道路用 dirt 族回退
                    )
                    if indexed_texture is not None:
                        if indexed_texture.get_size() != (px, px):
                            base = pygame.transform.scale(indexed_texture, (px, px))
                        else:
                            base = indexed_texture

        # 回退路径：V11 dirt 族泥径底色（连续 colormap 模式跳过底色，只叠 overlay）
        if paint_base:
            if base is None:
                base = assets.scaled_ground_tile("dirt", seed, px)
            if base is None:
                base = assets.scaled_ground_tile("grass", seed, px)
            if base is not None:
                surface.blit(base, rect.topleft)
            else:
                surface.fill(_grass_color(tile_x, tile_y), rect)

        # overlay：2lanedirt 道路覆盖（tile 坐标确定性选帧）
        overlaid = False
        for frame_index in _road_frame_indices(tile_x, tile_y):
            overlay = assets.scaled_ground_tile("road", frame_index, px)
            if overlay is not None:
                overlaid = True
                surface.blit(overlay, rect.topleft)
        if not overlaid:
            surface.fill(_ROAD_COLOR, rect)
            _fill_road_dashes(surface, tile_x, tile_y, rect.topleft, ss)

    def set_decorations(self, decorations: tuple[Decoration, ...]) -> None:
        """注入环境点缀（create_game 按确定性 seed 撒点后传入；渲染层纯 blit 不影响玩法）。"""
        self._decorations = decorations

    @property
    def minimap_base(self) -> pygame.Surface | None:
        """W6 战术地图底图只读快照（2.33 简报缩略复用 bake_minimap 的数据源）。"""
        return self._minimap_base

    @property
    def is_isometric(self) -> bool:
        """W3：当前投影是否 isometric（main.update_camera 相机钳制分支用）。"""
        return self._iso

    @property
    def altitude(self) -> float:
        """W7 当前缩放档 altitude（契约表；isometric 三档 140/300/351.8px，
        top 恒 ALTITUDE_SCREEN_PX 无效果——FR-4.1）。"""
        return self._altitude

    def set_altitude(self, altitude: float) -> None:
        """W7 缩放档切换（D3）：条带缓存清空 + 量化键复位（切档即失效重烘焙）。"""
        if altitude == self._altitude:
            return
        self._altitude = altitude
        self._strip_cam_quant = (-1, -1)
        self._strip_cache.clear()
        self._water_iso_cache.clear()  # W9 E2：缩放边长随档变化 → 水贴片缓存失效
        self._forest_iso_cache.clear()  # W9 目检返工：树丛贴片缓存同款失效

    def set_particle_layer(self, layer: FXDirector | None) -> None:
        """W7 特效层注入（D6）：None（默认）→ 渲染输出与存量逐字节一致。"""
        self._particle_layer = layer

    def advance_animation(self, dt_ms: float) -> None:
        """M1 渲染层唯一时钟推进（main.run_frame 传入帧 dt；测试确定性注入）。

        暂停（2.16）时不调用 → 水域/热量/闪烁动画与战局同步冻结。
        """
        self._clock.advance(dt_ms)

    @property
    def clock(self) -> AnimationClock:
        """M1 时钟（测试/调试观察用；推进一律走 advance_animation 单点）。"""
        return self._clock

    def water_frame_index(self) -> int:
        """2.12 水域当前帧号（frame_loop(4, 250)；测试断言帧切换计时用）。"""
        return self._clock.frame_loop(WATER_FRAME_COUNT, WATER_FRAME_INTERVAL_MS)

    def shutdown_blink_on(self) -> bool:
        """2.17 shutdown 闪烁相位（frame_loop(2, 250) == 0 时可见 → 2Hz）。"""
        return self._clock.frame_loop(SHUTDOWN_BLINK_FRAMES, SHUTDOWN_BLINK_INTERVAL_MS) == 0

    def heat_shown(self, unit_id: str, actual_heat: float) -> float:
        """2.17 热量条显示值：clock.lerp 200ms 线性平滑（收敛不超调）。"""
        shown = self._clock.lerp(f"heat:{unit_id}", actual_heat, HEAT_LERP_MS)
        self._heat_display[unit_id] = shown
        return shown

    def _water_asset_frame(self, frame: int) -> pygame.Surface | None:
        """水域资产帧（pack water 族池循环，缩至 tile 尺寸）；无资产/池空 → None
        （走程序化波纹路径）。"""
        assets = self._assets
        if assets is None:
            return None
        if self._water_frames is None:
            pool = assets.ground_pool("water")
            self._water_frames = tuple(
                pygame.transform.smoothscale(surface, (TILE_SIZE_PX, TILE_SIZE_PX))
                if surface.get_size() != (TILE_SIZE_PX, TILE_SIZE_PX)
                else surface
                for surface in pool
            )
        frames = self._water_frames
        if frames:
            return frames[frame % len(frames)]
        return None

    def _water_tile_surface(self, frame: int, tier: int) -> pygame.Surface:
        """程序化水 tile（W9 D1，缓存键 (帧, 深浅档)）：对角正弦相位波纹——条纹
        相位随帧推进 1/4 周期（4 帧循环肉眼可见的水面流动）；tier 1=浅水/0=深水
        两档基色 + 半透明 alpha（叠在地形纹理上）。空间周期取 tile 整除值 → 相邻
        tile 波纹缝合无缝。"""
        key = (frame, tier)
        cached = self._water_tile_cache.get(key)
        if cached is not None:
            return cached
        base = _WATER_SHALLOW_BASE if tier else _WATER_DEEP_BASE
        alpha = _WATER_ALPHA_SHALLOW if tier else _WATER_ALPHA_DEEP
        surface = pygame.Surface((TILE_SIZE_PX, TILE_SIZE_PX), pygame.SRCALPHA)
        for py in range(TILE_SIZE_PX):
            for px in range(TILE_SIZE_PX):
                phase = math.tau * (px + py) / _WATER_WAVE_PERIOD_PX - math.tau * frame / WATER_FRAME_COUNT
                delta = round(_WATER_RIPPLE_AMP * math.sin(phase))
                surface.set_at(
                    (px, py), (_clamp8(base[0] + delta), _clamp8(base[1] + delta), _clamp8(base[2] + delta), alpha)
                )
        self._water_tile_cache[key] = surface
        return surface

    def _tier_alpha_frame(self, frame_surface: pygame.Surface, frame_index: int, tier: int) -> pygame.Surface:
        """资产水域帧的半透明档位副本（W9 D1 alpha 分层；缓存避免逐帧 copy）。"""
        key = (frame_index, tier)
        cached = self._water_alpha_cache.get(key)
        if cached is None:
            cached = frame_surface.copy()
            cached.set_alpha(_WATER_ALPHA_SHALLOW if tier else _WATER_ALPHA_DEEP)
            self._water_alpha_cache[key] = cached
        return cached

    def _water_foam_strip(self, edge: int) -> pygame.Surface:
        """岸线泡沫条（W9 D1，缓存按边向 0=N/1=E/2=S/3=W）：贴陆边缘内侧的浅色
        半透明条带，宽度/亮度沿边正弦起伏（断续泡沫感，消水域-陆地直角硬边）。"""
        cached = self._foam_cache.get(edge)
        if cached is not None:
            return cached
        surface = pygame.Surface((TILE_SIZE_PX, TILE_SIZE_PX), pygame.SRCALPHA)
        for offset in range(TILE_SIZE_PX):
            wobble = math.sin(math.tau * offset / TILE_SIZE_PX * 3.0)
            width = 2 + (1 if wobble > 0.2 else 0)
            alpha = max(0, min(255, round(_WATER_FOAM_ALPHA * (0.65 + 0.35 * abs(wobble)))))
            for k in range(width):
                if edge in (0, 2):  # 北/南缘：水平条带
                    py = k if edge == 0 else TILE_SIZE_PX - 1 - k
                    surface.set_at((offset, py), (*_WATER_FOAM_COLOR, alpha))
                else:  # 东/西缘：竖直条带
                    px = k if edge == 3 else TILE_SIZE_PX - 1 - k
                    surface.set_at((px, offset), (*_WATER_FOAM_COLOR, alpha))
        self._foam_cache[edge] = surface
        return surface

    def _water_tier(self, tile: tuple[int, int]) -> int:
        """水域深浅档（W9 D1 两档分层）：4 邻有图内陆地 tile = 浅水 1，否则深水 0
        （图外视为水域 → 图缘不生岸线）。判定源 = self._water_tiles（terrain_rules
        同源派生）。"""
        tile_x, tile_y = tile
        for x, y in ((tile_x, tile_y - 1), (tile_x, tile_y + 1), (tile_x - 1, tile_y), (tile_x + 1, tile_y)):
            if 0 <= x < MAP_TILES and 0 <= y < MAP_TILES and (x, y) not in self._water_tiles:
                return 1
        return 0

    def _water_land_edges(self, tile: tuple[int, int]) -> tuple[int, ...]:
        """与图内陆地相邻的边向（0=N/1=E/2=S/3=W；图外视为水域 → 图缘无泡沫）。"""
        tile_x, tile_y = tile
        edges = []
        for x, y, edge in (
            (tile_x, tile_y - 1, 0),
            (tile_x + 1, tile_y, 1),
            (tile_x, tile_y + 1, 2),
            (tile_x - 1, tile_y, 3),
        ):
            if 0 <= x < MAP_TILES and 0 <= y < MAP_TILES and (x, y) not in self._water_tiles:
                edges.append(edge)
        return tuple(edges)

    def _draw_water_tiles(self, cam_x: float, cam_y: float) -> None:
        """2.12 水域 tile 逐帧绘制（M1；W9 D1 波纹/深浅分层/岸线泡沫）：地形层
        之上、装饰/单位之下；视口裁剪 + 高程同步（水域恒低地）。空集零 blit →
        存量渲染逐字节不变。W9 E2：isometric 下贴片按深度透视缩放——横向 ×scale、
        纵向取透视足迹（上下缘各按该行 scale 投影，相邻行 tile 精确拼接，无双混叠），
        与地形行带同源对齐；top 恒等存量。"""
        if not self._water_tiles:
            return
        frame = self.water_frame_index()
        asset_frame = self._water_asset_frame(frame)
        asset_index = -1
        if asset_frame is not None and self._water_frames:
            asset_index = frame % len(self._water_frames)
        half = TILE_SIZE_PX // 2
        blit = self.screen.blit
        iso = self._iso
        cam_cy = cam_y + ISO_ANCHOR_Y
        for tile_x, tile_y in self._water_tiles:
            wx = tile_x * TILE_SIZE_PX + half
            wy = tile_y * TILE_SIZE_PX + half
            sx, sy = self.world_to_screen(wx, wy, cam_x, cam_y)
            if iso:
                s = scale_at(float(wy), cam_cy, self._altitude)
                width = max(1, int(TILE_SIZE_PX * s))
                top = int(
                    ISO_ANCHOR_Y + (wy - half - cam_cy) * scale_at(float(wy - half), cam_cy, self._altitude) * GROUND_K
                )
                bottom = int(
                    ISO_ANCHOR_Y + (wy + half - cam_cy) * scale_at(float(wy + half), cam_cy, self._altitude) * GROUND_K
                )
                height = max(1, bottom - top)
                blit_x, blit_y = sx - width // 2, top
            else:
                width = height = TILE_SIZE_PX
                blit_x, blit_y = sx - half, sy - half
            if sx < -width or sy < -height or sx > WINDOW_WIDTH_PX or sy > WINDOW_HEIGHT_PX:
                continue  # 视口外裁剪（水域集合有限，逐 tile 判定成本可忽略）
            blit_y -= self._elev_offset((tile_x, tile_y), float(wy), cam_y)
            tier = self._water_tier((tile_x, tile_y))
            if asset_frame is not None:
                surface = self._tier_alpha_frame(asset_frame, asset_index, tier)
                cache_key: tuple[object, ...] = ("a", asset_index, tier, width, height)
            else:
                surface = self._water_tile_surface(frame, tier)
                cache_key = ("t", frame, tier, width, height)
            if iso:
                surface = self._scaled_water_surface(cache_key, surface, width, height)
            blit(surface, (blit_x, blit_y))
            for land_edge in self._water_land_edges((tile_x, tile_y)):
                foam = self._water_foam_strip(land_edge)
                if iso:
                    foam = self._scaled_water_surface(("f", land_edge, width, height), foam, width, height)
                blit(foam, (blit_x, blit_y))

    def _scaled_water_surface(
        self, key: tuple[object, ...], source: pygame.Surface, width: int, height: int
    ) -> pygame.Surface:
        """iso 水贴片透视缩放副本（W9 E2）：键含帧档/深浅档/尺寸——同键只缩一次。"""
        cached = self._water_iso_cache.get(key)
        if cached is not None and cached.get_size() == (width, height):
            return cached
        scaled = pygame.transform.smoothscale(source, (width, height))
        self._water_iso_cache[key] = scaled
        return scaled

    def _forest_tile_surface(self, tile: tuple[int, int]) -> pygame.Surface:
        """程序化树丛 tile（2.22 森林视觉，W9 目检返工缺陷 1；缓存按 tile）：2-3 个
        深绿圆冠（双色档）+ 各冠西北角浅绿高光。冠心/半径/色档由 tile 坐标 md5 哈希
        派生——同 tile 恒同形、相邻 tile 异形（与 _grass_color/装饰撒点同款确定性
        风格）；程序化零资产。"""
        cached = self._forest_tile_cache.get(tile)
        if cached is not None:
            return cached
        surface = pygame.Surface((TILE_SIZE_PX, TILE_SIZE_PX), pygame.SRCALPHA)
        digest = hashlib.md5(f"pymc2-forest:{tile[0]}:{tile[1]}".encode()).digest()
        # 象限布点（目检返工二次：哈希自由布点会聚簇、tile 大面积裸露）——四象限各
        # 一冠 ± 3px 抖动 + 哈希奇偶决定中央补冠，radius 覆盖象限间隙 → 满铺成片。
        quadrant_centers = ((8, 8), (24, 8), (8, 24), (24, 24))
        for index, (qx, qy) in enumerate(quadrant_centers):
            crown_x = qx + digest[1 + index * 3] % 7 - 3
            crown_y = qy + digest[2 + index * 3] % 7 - 3
            radius = 7 + digest[3 + index * 3] % 3  # 7-9px 冠，象限间隙由邻冠重叠补齐
            base = _FOREST_CROWN_LIGHT if index % 2 else _FOREST_CROWN_DARK
            pygame.draw.circle(surface, (*base, _FOREST_ALPHA), (crown_x, crown_y), radius)
            pygame.draw.circle(
                surface,
                (*_FOREST_HIGHLIGHT, _FOREST_ALPHA),
                (crown_x - radius // 3, crown_y - radius // 3),
                max(1, radius // 2),
            )
        if digest[0] % 2:  # 中央补冠（半数 tile）：填补四象限中心间隙
            pygame.draw.circle(
                surface,
                (*_FOREST_CROWN_DARK, _FOREST_ALPHA),
                (16 + digest[4] % 5 - 2, 16 + digest[5] % 5 - 2),
                7,
            )
            pygame.draw.circle(
                surface,
                (*_FOREST_HIGHLIGHT, _FOREST_ALPHA),
                (14 + digest[4] % 5 - 2, 14 + digest[5] % 5 - 2),
                3,
            )
        self._forest_tile_cache[tile] = surface
        return surface

    def _scaled_forest_surface(
        self, key: tuple[object, ...], source: pygame.Surface, width: int, height: int
    ) -> pygame.Surface:
        """iso 树丛贴片透视缩放副本（W9 目检返工；_scaled_water_surface 同款）：
        键含 tile/尺寸——同键只缩一次；top 不消费（零改动）。"""
        cached = self._forest_iso_cache.get(key)
        if cached is not None and cached.get_size() == (width, height):
            return cached
        scaled = pygame.transform.smoothscale(source, (width, height))
        self._forest_iso_cache[key] = scaled
        return scaled

    def _draw_forest_tiles(self, cam_x: float, cam_y: float) -> None:
        """2.22 森林 tile 树丛绘制（W9 目检返工缺陷 1）：地形层之上、装饰/单位之下；
        视口裁剪 + 高程同步（树随所在 tile 抬升）。空集零 blit → 存量渲染逐字节
        不变。iso 沿用水域透视先例（W9 E2）：横向 ×scale + 纵向足迹投影（上下缘
        各按该行 scale 投影，与地形行带同源对齐）；top 恒等 32px 直贴。"""
        if not self._forest_tiles:
            return
        half = TILE_SIZE_PX // 2
        blit = self.screen.blit
        iso = self._iso
        cam_cy = cam_y + ISO_ANCHOR_Y
        for tile_x, tile_y in self._forest_tiles:
            wx = tile_x * TILE_SIZE_PX + half
            wy = tile_y * TILE_SIZE_PX + half
            sx, sy = self.world_to_screen(wx, wy, cam_x, cam_y)
            if iso:
                s = scale_at(float(wy), cam_cy, self._altitude)
                width = max(1, int(TILE_SIZE_PX * s))
                top = int(
                    ISO_ANCHOR_Y + (wy - half - cam_cy) * scale_at(float(wy - half), cam_cy, self._altitude) * GROUND_K
                )
                bottom = int(
                    ISO_ANCHOR_Y + (wy + half - cam_cy) * scale_at(float(wy + half), cam_cy, self._altitude) * GROUND_K
                )
                height = max(1, bottom - top)
                blit_x, blit_y = sx - width // 2, top
            else:
                width = height = TILE_SIZE_PX
                blit_x, blit_y = sx - half, sy - half
            if sx < -width or sy < -height or sx > WINDOW_WIDTH_PX or sy > WINDOW_HEIGHT_PX:
                continue  # 视口外裁剪（森林集合有限，逐 tile 判定成本可忽略）
            blit_y -= self._elev_offset((tile_x, tile_y), float(wy), cam_y)
            surface = self._forest_tile_surface((tile_x, tile_y))
            if iso:
                surface = self._scaled_forest_surface(("f", tile_x, tile_y, width, height), surface, width, height)
            blit(surface, (blit_x, blit_y))

    @property
    def last_cam(self) -> tuple[float, float]:
        """最近一帧 render 的相机 top-left（W7 粒子层世界→屏幕换算输入）。"""
        return self._last_cam

    def _apply_terrain_surface(self, base: pygame.Surface, offset: int) -> None:
        """地形表面落位（W5R）：isometric 不再整面缩放——存原底图，render 时按
        行带透视缩放（_draw_terrain_iso）；top 恒等存量（逐字节一致）。"""
        self._terrain, self._terrain_y_offset = base, offset
        self._strip_cache.clear()  # 底图重建（含 W4 读档）→ 条带缓存失效
        self._water_iso_cache.clear()  # W9 E2：水域集合/底图重建 → 水贴片缓存失效
        self._forest_iso_cache.clear()  # W9 目检返工：树丛贴片缓存同款失效
        # W6 战术地图底图（D2）：取世界区（terrace 预留以下）一次降采样，随地形重建。
        # W9 D6：水域 tile 画入底图（与主图同判定源）——战术 minimap 与简报缩略受益。
        # W9 目检返工：森林 tile 淡绿叠加（set_forest_tiles 注入源，空集零改动）。
        self._minimap_base = bake_minimap(
            base, y_offset=offset, water_tiles=self._water_tiles or None, forest_tiles=self._forest_tiles or None
        )

    def set_water_tiles(self, tiles: frozenset[tuple[int, int]]) -> None:
        """注入水域 tile 集合并重烘焙地形/底图（W9 D6）：无 pak 场景的显式入口
        （组合根 pak 会话走 mission_terrain 构造路径）。"""
        self._water_tiles = frozenset(tiles)
        self._apply_terrain_surface(*self._build_terrain())

    def set_forest_tiles(self, tiles: frozenset[tuple[int, int]]) -> None:
        """注入森林 tile 集合并重烘焙地形/底图（2.22 森林视觉，W9 目检返工缺陷 1；
        set_water_tiles 先例）：判定源 = BattleService.forest_tiles 注入集合
        （terrain_rules 同源）；minimap 淡绿同步。空集 = 输出与存量逐字节一致。"""
        self._forest_tiles = frozenset(tiles)
        self._apply_terrain_surface(*self._build_terrain())

    def rebuild_terrain(self, elevation: ElevationGrid) -> None:
        """W4 读档：替换高程数据源并重烘焙地形表面（含 terrace/方向光，一次性开销）。"""
        self._elevation = elevation
        self._render_flat = elevation.is_flat()
        self._apply_terrain_surface(*self._build_terrain())

    def terrain_screen_height(self) -> int:
        """地形（含 terrace 顶部预留）的有效屏幕高度（isometric 相机钳制边界）。

        W5R：isometric 不再整面压缩，钳制近似用底图全跨度（透视非线性边界取
        直，W3 版钳制语义延续；主用视角内缘不越界即可）。"""
        return self._terrain.get_height() + self._terrain_y_offset

    def _cam_center(self, cam_x: float, cam_y: float) -> tuple[float, float]:
        """top-left 相机 → 屏幕锚点（窗口中心）世界坐标（W5R 透视 cam 语义换算）。"""
        return (cam_x + ISO_ANCHOR_X, cam_y + ISO_ANCHOR_Y)

    def _draw_terrain_iso(self, cam_x: float, cam_y: float) -> None:
        """W5R isometric 地形：底图按行带（tile-row）透视缩放渲染。

        北（远）→ 南（近）逐行绘制，南后画保近处遮挡；行带缩放比 scale_at
        单调递增（南大北小，FR-1.2 近大远小）。仅缩放可视行（屏外跳过）；
        条带按 cam_y 32px 量化缓存一代（相机平移跨档重烘，防每帧 40 次缩放）。
        M2 五轮：距离雾随条带烘焙（深度 → 雾色 alpha，原版 fog 语义；近场零雾，
        北缘接近全雾——背景延续色同步雾化，衔接无缝）。"""
        cam_cx, cam_cy = self._cam_center(cam_x, cam_y)
        base = self._terrain
        off = self._terrain_y_offset
        # 背景 fill 取地形北缘主色并按北缘深度雾化（地图以北的「远景延续」；
        # top 模式整面覆盖不可见，字节钉不受影响）。
        edge = base.get_at((base.get_width() // 2, min(off + 1, base.get_height() - 1))) or _GRASS_BASE
        fa = fog_alpha_at(depth_at(-off, cam_cy, self._altitude))
        self.screen.fill(
            (
                round(edge[0] + (FOG_COLOR[0] - edge[0]) * fa),
                round(edge[1] + (FOG_COLOR[1] - edge[1]) * fa),
                round(edge[2] + (FOG_COLOR[2] - edge[2]) * fa),
            )
        )
        row_h = _ISO_SUB_BAND_PX  # M2 五轮：16px 子带（tile 一半）——透视 y 映射更平滑
        # W7 D3：量化键含 alt 档——同代切档/往返缩放缓存不错档（配 set_altitude 双保险）。
        alt_quant = round(self._altitude)
        quant = (int(cam_cy // 32), alt_quant)
        if quant != self._strip_cam_quant:
            self._strip_cam_quant = quant
            self._strip_cache.clear()
        for row in range(base.get_height() // row_h):
            wy = row * row_h + row_h / 2 - off  # 子带代表的世界 y（含烘焙顶部预留回退）
            s = scale_at(wy, cam_cy, self._altitude)
            w = max(1, int(base.get_width() * s))
            h = max(1, int(row_h * s))
            dy = int(ISO_ANCHOR_Y + (wy - row_h / 2 - cam_cy) * s * GROUND_K)
            if dy > WINDOW_HEIGHT_PX or dy + h < 0:
                continue  # 屏外行带跳过（可视裁剪）
            key = (row, alt_quant)
            strip = self._strip_cache.get(key)
            if strip is None or strip.get_size() != (w, h):
                src = base.subsurface((0, row * row_h, base.get_width(), row_h))
                strip = pygame.transform.smoothscale(src, (w, h))
                # M2 五轮：距离雾随条带烘焙（缓存一代内深度不变，零逐帧成本）
                fog_a = fog_alpha_at(depth_at(wy, cam_cy, self._altitude))
                if fog_a > 0.0:
                    fog = pygame.Surface(strip.get_size(), pygame.SRCALPHA)
                    fog.fill((*FOG_COLOR, round(fog_a * 255)))
                    strip.blit(fog, (0, 0))
                self._strip_cache[key] = strip
            self.screen.blit(strip, (int(ISO_ANCHOR_X - (cam_x + ISO_ANCHOR_X) * s), dy))

    def world_to_screen(self, x: float, y: float, cam_x: float, cam_y: float) -> tuple[int, int]:
        if self._iso:
            cam_cx, cam_cy = self._cam_center(cam_x, cam_y)
            return world_to_screen_iso(x, y, cam_cx, cam_cy, altitude=self._altitude)  # W7 缩放档透传
        return (int(x - cam_x), int(y - cam_y))

    def screen_to_world(self, sx: float, sy: float, cam_x: float, cam_y: float) -> tuple[float, float]:
        """点击拾取逆变换（W3 单一入口，main._world_pos 委托至此）。

        top：恒等存量 ``_world_pos`` 输出。isometric（W5R 透视）：南北双向行搜索
        ——近似落点（一阶 scale≈1）为中心行，向南北各扩 ELEVATION_MAX+1 行；逐行
        用该行 scale 反解 x、按行高程 z 预测 screen_y，|预测−点击| ≤ 半 tile 即命中
        （自南向北先命中更高表面，射线拾取惯例延续）。全不一致 → 近似落点。"""
        if not self._iso:
            return (sx + cam_x, sy + cam_y)
        cam_cx, cam_cy = self._cam_center(cam_x, cam_y)
        # M2 四轮校准（原版复现）：近似落点用针孔解析逆（精确，无迭代），
        # 高差歧义仍由行搜索消解（自南向北先命中更高表面，射线拾取惯例延续）。
        # W7：缩放档 altitude 透传（行搜索与 terrain 绘制同源 scale_at，FR-1.5）。
        _, approx_y = screen_to_world_iso(sx, sy, cam_cx, cam_cy, self._altitude)
        base_row = int(approx_y // TILE_SIZE_PX)
        _radius = 2 * (ELEVATION_MAX + 1)
        lo = max(base_row - _radius, 0)
        hi = min(base_row + _radius, MAP_TILES - 1)
        for row in range(hi, lo - 1, -1):
            y_row = row * TILE_SIZE_PX + TILE_SIZE_PX / 2
            s = scale_at(y_row, cam_cy, self._altitude)
            wx = cam_cx + (sx - ISO_ANCHOR_X) / s
            e = self._tile_elevation((int(wx) // TILE_SIZE_PX, row))
            predicted = ISO_ANCHOR_Y + (y_row - cam_cy) * s * GROUND_K - e * ELEVATION_STEP_PX * s * ELEV_K
            if abs(predicted - sy) <= TILE_SIZE_PX / 2:
                return (wx, y_row)
        s0 = scale_at(approx_y, cam_cy, self._altitude)
        return (cam_cx + (sx - ISO_ANCHOR_X) / s0, approx_y)

    def _tile_elevation(self, tile: tuple[int, int]) -> float:
        """tile 渲染高程（P1-A）：未注入网格视为 0（flat 语义，存量零改动）。

        M2 五轮：返回值改渲染级平滑高程（_render_elevation）——顶点插值语义
        （原版地形网格高程在顶点上双线性插值，非逐 tile 整块）。逻辑网格只读，
        游玩语义（移动代价/LOS）不受影响。"""
        return self._render_elevation(tile)

    def _logical_elevation(self, tile: tuple[int, int]) -> int:
        """tile 逻辑高程（P1-A 原值；HUD/游玩信息用，不受渲染平滑影响）。"""
        if self._elevation is None:
            return 0
        return self._elevation.elevation_at(tile)

    def _render_elevation(self, tile: tuple[int, int]) -> float:
        """渲染级平滑高程：十字核 (4×中心 + 北南西东)/8（越界视为 0）。

        单丘平滑成缓坡、平台边缘渐变——去除逐 tile 整块抬升的棋盘感；
        平坦区恒 0（渲染输出不变，字节钉不受影响）。W7：平坦快路径
        （_render_flat → 恒 0，语义等价：全零网格十字和恒 0）。"""
        if self._elevation is None or self._render_flat:
            return 0.0
        tx, ty = tile
        center = self._elevation.elevation_at(tile)
        cross = 0
        for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0)):
            x, y = tx + dx, ty + dy
            if 0 <= x < MAP_TILES and 0 <= y < MAP_TILES:
                cross += self._elevation.elevation_at((x, y))
        return (4 * center + cross) / 8.0

    def _corner_elevation(self, corner_x: int, corner_y: int) -> float:
        """顶点（tile 角点）平滑高程 = 相邻 4 tile 渲染高程均值（越界视为 0）。

        原版逐顶点光照语义（quad.cpp 每顶点 lightRGB 线性插值）的插值基准：
        corner (cx,cy) = tile (cx-1..cx, cy-1..cy) 四格交点。"""
        total = 0.0
        for ty in (corner_y - 1, corner_y):
            for tx in (corner_x - 1, corner_x):
                if 0 <= tx < MAP_TILES and 0 <= ty < MAP_TILES:
                    total += self._render_elevation((tx, ty))
        return total / 4.0

    def _tile_max_corner_elevation(self, tile_x: int, tile_y: int) -> float:
        """tile 四角点平滑高程最大值（平地临丘判定用）。"""
        return max(self._corner_elevation(tile_x + dx, tile_y + dy) for dx in (0, 1) for dy in (0, 1))

    def _build_vertex_tint_map(self) -> pygame.Surface:
        """顶点插值提亮图（M2 六轮）：角点值 = round(_TINT_PER_LEVEL × 角点高程)
        + 邻域 tile 方向光均值（原版 lightRGB 本为逐顶点语义，quad.cpp；W4 均匀
        逐 tile fill 在缓坡上呈矩形亮暗块——六轮截图复检定案，并入渐变）。
        角点网格 (MAP_TILES+1)² smoothscale 双线性放大到整幅。烘焙期一次性成本。
        负总增量钳 0（ADD 图无负通道；背光暗部由崖壁 BLEND_SUB 表达）。"""
        grid = self._elevation
        assert grid is not None
        grid_px = MAP_TILES + 1
        small = pygame.Surface((grid_px, grid_px))
        for corner_y in range(grid_px):
            for corner_x in range(grid_px):
                value = round(_TINT_PER_LEVEL * self._corner_elevation(corner_x, corner_y))
                light_total = 0
                count = 0
                for ty in (corner_y - 1, corner_y):
                    for tx in (corner_x - 1, corner_x):
                        if 0 <= tx < MAP_TILES and 0 <= ty < MAP_TILES:
                            light_total += tile_light_add(grid, (tx, ty))
                            count += 1
                value += round(light_total / count) if count else 0
                small.set_at((corner_x, corner_y), (max(0, value),) * 3)
        return pygame.transform.smoothscale(small, (MAP_SIZE_PX, MAP_SIZE_PX))

    def _elev_offset(self, tile: tuple[int, int], y: float, cam_y: float) -> int:
        """实体按所在 tile 高程的屏幕 y 上移量（P1-A terrace）。

        W5R isometric（原版针孔语义）：位移随深度缩放 × cos(pitch) 收缩
        （竖直方向与视平面成 pitch 角，与地形行带缩放同源，FR-1.3）。"""
        offset = round(self._tile_elevation(tile) * ELEVATION_STEP_PX)
        if not self._iso:
            return offset
        return int(offset * scale_at(y, cam_y + ISO_ANCHOR_Y, self._altitude) * ELEV_K)

    def _unit_depth_scale(self, y: float, cam_y: float) -> float:
        """实体深度缩放比（iso：scale_at 屏幕透视比；top：恒 1）。

        M2 四轮（原版复现）：机甲屏幕高 = MECH_WORLD_HEIGHT_PX × scale
        （世界高 × 透视比，近大远小由相机矩阵语义自然产生）。W7：缩放档透传
        （缩放后实体与地形行带同源缩放，FR-1.5 无撕裂错位）。"""
        if not self._iso:
            return 1.0
        return scale_at(y, cam_y + ISO_ANCHOR_Y, self._altitude)

    @staticmethod
    def _tile_of_px(x: float, y: float) -> tuple[int, int]:
        """世界像素坐标 → tile 坐标（与 Mech.tile 同口径）。"""
        return (int(x) // TILE_SIZE_PX, int(y) // TILE_SIZE_PX)

    def render(
        self,
        service: BattleService,
        cam_x: float,
        cam_y: float,
        *,
        drag_rect: tuple[float, float, float, float] | None = None,
        auto_command: bool = False,
        show_hints: bool = True,
        mission_id: str | None = None,
        requisition_points: int | None = None,
        paused: bool = False,
        time_scale: float = 1.0,  # T6-3 变速：经典 2.5D 路径接受但忽略（Renderer 同协议）
        panel_tab: int = 0,  # H5 底栏页签（TAB 循环 0=TACMAP/1=INFO/2=VEHICLE）
        render_alpha: float = 1.0,  # W13 插值：经典 2.5D 路径接受但忽略（插值仅 3D 管线——留痕）
    ) -> None:
        """绘制一帧：地形 → 水域动画 → 移动标记 → 弹丸 → 机甲（按 y 排序，血条/选中框）→ 攻击高亮 → 框选矩形 → UI。

        auto_command：托管激活时状态行/任务条追加 ``AUTO: ON``；show_hints：追加键位
        提示（``--demo`` 自动演示传 False——A 托管提示对无人交互模式无意义）；
        mission_id/requisition_points：V3 面板槽位内容（默认 None → 槽位不画，存量
        调用零改动）。面板可用时槽位化呈现，否则维持现状 HUD（逐字节不变）。
        paused（2.16）：状态行/任务条追加 ``PAUSED``（默认 False，存量调用零改动）。
        time_scale（T6-3）：存储供 HUD 状态行/断言消费（classic HUD v1 不绘制倍速文本）。
        W7：粒子层已注入（set_particle_layer）时在场景尾段、UI 之前绘制特效
        （UI 像素不被覆盖）；默认 None → 输出与存量逐字节一致（D6/D8）。
        """
        self._last_cam = (cam_x, cam_y)  # W7：粒子层绘制输入（last_cam 消费点）
        self._time_scale = time_scale  # T6-3 变速存储（HUD 断言消费——classic v1 不绘制文本）
        if self._iso:
            self._draw_terrain_iso(cam_x, cam_y)  # W5R：行带透视缩放（近大远小）
        else:
            self.screen.fill(_GRASS_BASE)
            self.screen.blit(self._terrain, (-int(cam_x), -int(cam_y) - self._terrain_y_offset))
        self._draw_water_tiles(cam_x, cam_y)
        self._draw_forest_tiles(cam_x, cam_y)  # 2.22 森林树丛（W9 目检返工缺陷 1）
        self._draw_gates(service, cam_x, cam_y)  # G1：建筑门（关闭实心/开启描边）
        self._draw_decorations(cam_x, cam_y)
        for uid in service.selected_ids:
            mech = service.get(uid)
            if mech is not None and mech.move_target is not None:
                self._draw_move_marker(mech.move_target, cam_x, cam_y)
        if self._particle_layer is not None:
            # W9 D3：弹着标记贴地通道（地面印记画在单位层之下，不遮单位/名牌）。
            self._particle_layer.draw_ground(self)
        for projectile in service.projectiles:
            self._draw_projectile(projectile, service, cam_x, cam_y)
        # y 排序 tie-break：先按所在 tile 高程（高层后画，避免被低层前景遮挡错序），
        # 再按 y 大者后画（后绘覆盖先绘），同格/重叠时消除叠压随机感。
        # flat 网格高程恒 0 → 退化为纯 y 排序（存量次序不变）。
        for unit in sorted(service.mechs.values(), key=lambda m: (self._tile_elevation(m.tile), m.y)):
            self._draw_unit(unit, cam_x, cam_y, selected=unit.id in service.selected_ids)
        for uid in service.selected_ids:
            selected_unit = service.get(uid)
            if selected_unit is None or selected_unit.attack_target_id is None:
                continue
            target = service.get(selected_unit.attack_target_id)
            if target is not None and target.alive:
                self._draw_attack_mark(target, cam_x, cam_y)
        if drag_rect is not None:
            self._draw_drag_rect(drag_rect, cam_x, cam_y)
        if self._particle_layer is not None:
            self._particle_layer.draw(self)  # W7 特效尾段：场景之后、UI 之前（UI 不被覆盖）
        self._draw_weather(service)  # G1：雨幕 overlay（粒子之后、UI 之前）
        self._draw_sensor_blips(service, cam_x, cam_y)  # H3：传感器打击脉冲（区域内敌显形）
        if self._panel is not None and self._layout is not None:
            self._draw_panel(
                service,
                cam_x,
                cam_y,
                auto_command=auto_command,
                show_hints=show_hints,
                mission_id=mission_id,
                requisition_points=requisition_points,
                paused=paused,
                panel_tab=panel_tab,
            )
        else:
            # W6 回退（D8）：地图先画（屏幕左下角），旧 HUD 状态行叠在其上保持可读。
            self._draw_tactical_hud(service, cam_x, cam_y, panel_tab=panel_tab)
            self._draw_hud(service, auto_command=auto_command, show_hints=show_hints, paused=paused)

        # W1 任务 2：HUD 目标面板（左上角，覆盖地形层，始终可见）
        self._draw_objectives()

    def _build_panel_surface(self) -> pygame.Surface | None:
        """按布局 bbox 预合成整块面板（Wave V3，每帧 1 blit）：部件逐个 blit 到
        bbox 局部坐标（负 dest 补边合法）；布局缺失时返回 None（回退现状 HUD）。"""
        if self._layout is None or not self._layout.pieces:
            return None
        origin_x, origin_y = self._layout.canvas_origin
        surface = pygame.Surface(self._layout.canvas_size, pygame.SRCALPHA)
        for piece in self._layout.pieces:
            surface.blit(piece.surface, (piece.dest[0] - origin_x, piece.dest[1] - origin_y))
        return surface

    def _panel_pos(self, base_x: int, base_y: int) -> tuple[int, int]:
        """画布坐标 → 屏幕坐标（全局偏移，槽位文字与面板同一参照系）。"""
        return (self._panel_offset[0] + base_x, self._panel_offset[1] + base_y)

    def _draw_panel(
        self,
        service: BattleService,
        cam_x: float,
        cam_y: float,
        *,
        auto_command: bool,
        show_hints: bool,
        mission_id: str | None,
        requisition_points: int | None,
        paused: bool = False,
        panel_tab: int = 0,
    ) -> None:
        """MC2 底部面板（Wave V3）：整块预合成贴图 + 官方文本槽位对齐的程序化文字。

        RP 槽位（[ResourcePoints]）、任务/托管条（compalette top）、dropteam 选中机甲
        槽（前 4 台）、键位提示槽（[HelpText] 底对齐）。字体缺失时只贴面板不画文字。
        W6：面板贴图之后、槽位文字之前画战术地图（RP 官方槽位 (9,746) 落在地图区
        内，文字保持可读）；信息窗口在 _draw_tactical_hud 内最后覆盖（D1 同槽互斥）。
        H5：panel_tab 决定地图区内容（TACMAP/INFO/VEHICLE）+ TabRect 高亮 + 悬停说明。"""
        layout, panel = self._layout, self._panel
        if layout is None or panel is None:
            return
        origin_x, origin_y = layout.canvas_origin
        self.screen.blit(panel, (self._panel_offset[0] + origin_x, self._panel_offset[1] + origin_y))
        self._draw_tactical_hud(service, cam_x, cam_y, panel_tab=panel_tab)
        self._draw_tab_hover_help(layout)
        if self._font is None:
            return
        # dropteam 槽位：选中机甲前 4 台逐槽 3 行（id / 火力姿态 / hull+heat）。
        selected_mechs = [mech for uid in service.selected_ids if (mech := service.get(uid)) is not None]
        if layout.dropteam_origin is not None:
            base_x, base_y = layout.dropteam_origin
            for index, mech in enumerate(selected_mechs[:_DROPTEAM_SLOT_COUNT]):
                slot_x, slot_y = self._panel_pos(base_x + index * layout.dropteam_stride, base_y)
                heat_text = f"{mech.heat.heat:.0f}"
                if mech.heat.shutdown_active:
                    heat_text += " SHUTDOWN"
                lines = (
                    mech.id,
                    f"FIRE {self._stance_text(mech)}",
                    f"HULL {mech.hull_ratio * 100:.0f}% HEAT {heat_text}",
                )
                for line_index, line in enumerate(lines):
                    self.screen.blit(
                        self._font.render(line, True, _LABEL_COLOR),
                        (slot_x + _PANEL_SLOT_PAD_X, slot_y + _PANEL_SLOT_PAD_Y + line_index * _PANEL_LINE_STEP),
                    )
        # 任务/托管条：compalette top 槽位（任务名 + AUTO + PAUSED + 超额选中计数）。
        strip_parts: list[str] = []
        if mission_id:
            strip_parts.append(f"M:{mission_id}")
        if auto_command:
            strip_parts.append("AUTO: ON")
        if paused:
            strip_parts.append("PAUSED")
        if len(selected_mechs) > _DROPTEAM_SLOT_COUNT:
            strip_parts.append(f"+{len(selected_mechs) - _DROPTEAM_SLOT_COUNT}")
        if strip_parts and layout.compalette_top_pos is not None:
            strip_x, strip_y = self._panel_pos(*layout.compalette_top_pos)
            self.screen.blit(
                self._font.render(" | ".join(strip_parts), True, _LABEL_COLOR),
                (strip_x + _PANEL_SLOT_PAD_X, strip_y + 1),
            )
        # RP 槽位：[ResourcePoints] 锚点（RP 未注入则不画）。2.32：展示层单点映射
        # C-Bills（currency_slot_text），存储键 requisition_points 不变。
        if requisition_points is not None and layout.rp_text_pos is not None:
            rp_x, rp_y = self._panel_pos(*layout.rp_text_pos)
            self.screen.blit(
                self._font.render(currency_slot_text(requisition_points), True, _LABEL_COLOR),
                (rp_x, rp_y),
            )
        # 键位提示槽位：[HelpText] 底对齐锚点（show_hints 才画；面板模式提示收进面板）。
        if show_hints and layout.help_text_pos is not None:
            help_x, help_bottom = self._panel_pos(*layout.help_text_pos)
            hint = self._font.render(_HINT_TEXT, True, _LABEL_COLOR)
            self.screen.blit(hint, (help_x, help_bottom - hint.get_height()))

    def _draw_tab_hover_help(self, layout: ButtonLayout) -> None:
        """H5 页签悬停说明（controlGui.cpp helpText 直源槽位）：鼠标悬停 TabRect
        区域 → help_text_pos 锚点画页签说明（官方 HelpCaption 资源 id 无字符串表
        ——本地文案映射留痕）。"""
        if self._font is None or not getattr(layout, "tab_rects", ()):  # 测试伪造 layout 容错
            return
        tab_rects = getattr(layout, "tab_rects", ())
        mx, my = pygame.mouse.get_pos()
        hover = next(
            (
                index
                for index, (x, y, w, h) in enumerate(tab_rects)
                if self._panel_pos(x, y)[0] <= mx <= self._panel_pos(x, y)[0] + w
                and self._panel_pos(x, y)[1] <= my <= self._panel_pos(x, y)[1] + h
            ),
            None,
        )
        if hover is None:
            return
        texts = ("TACMAP: TACTICAL MAP", "SUPPORT: ORDERS STRIP", "INFO: UNIT STATUS")
        if layout.help_text_pos is None:
            return
        help_x, help_bottom = self._panel_pos(*layout.help_text_pos)
        text = self._font.render(f"{texts[hover]}  (TAB TO CYCLE)", True, _LABEL_COLOR)
        self.screen.blit(text, (help_x, help_bottom - text.get_height()))

    def _draw_tactical_hud(self, service: BattleService, cam_x: float, cam_y: float, *, panel_tab: int = 0) -> None:
        """W6 战术地图 + 信息窗口（同槽互斥，D1）→ H5 三页签分支：tab0 = TACMAP
        （存量：地图 + 选中信息窗覆盖）、tab1 = INFO（信息窗常显）、tab2 = VEHICLE
        （编队清单）。页签高亮 = TabRect 金色描边（官方 blink 语义 MVP）。"""
        if self._minimap_base is None:
            return
        if self._panel is not None and self._layout is not None:
            origin = map_origin_with_panel(self._panel_offset)
            tab_rects = getattr(self._layout, "tab_rects", ())  # 测试伪造 layout 容错（H5 新字段）
        else:
            origin = (8, self.screen.get_height() - MINIMAP_SIZE_PX - 8)
            tab_rects = ()
        width, height = self.screen.get_size()
        corners = [
            self.screen_to_world(float(sx), float(sy), cam_x, cam_y)
            for sx, sy in ((0, 0), (width, 0), (width, height), (0, height))
        ]
        target = None
        for uid in service.selected_ids:
            mech = service.get(uid)
            if mech is not None and mech.attack_target_id is not None:
                candidate = service.get(mech.attack_target_id)
                if candidate is not None and candidate.alive:
                    target = candidate
                    break
        # 2.28 雷达三态（M6 纯感知层）：感知半径启用时逐帧 detect（输出不进 AI/命中
        # 判定）；None = 关闭（minimap 输出与存量逐字节一致）。
        sensor_states = detect(service, self.sensor_radius_tiles) if self.sensor_radius_tiles is not None else None
        primary = service.selected
        # H5 页签高亮（TabRect 金色描边——官方 blink 语义 MVP 静态化）。
        if panel_tab < len(tab_rects):
            tx, ty, tw, th = tab_rects[panel_tab]
            sx, sy = self._panel_pos(tx, ty)
            pygame.draw.rect(self.screen, (255, 210, 80), pygame.Rect(sx, sy, tw, th), width=2)
        if panel_tab == 1:  # INFO：信息窗常显（原版页签语义——地图区被信息窗替换）
            self._draw_info_or_hint(service, origin, primary)
            return
        if panel_tab == 2:  # VEHICLE：编队清单（玩家单位 roster）
            self._draw_roster(service, origin)
            return
        draw_minimap_overlay(
            self.screen,
            origin=origin,
            base=self._minimap_base,
            viewport_corners_world=corners,
            units=list(service.mechs.values()),
            target=target,
            sensor_states=sensor_states,
            sensor_radius_tiles=self.sensor_radius_tiles,
        )
        if isinstance(primary, Mech):  # 信息窗口仅机甲（Vehicle/Turret 无部位模型）
            # 2.17 热量条动画（M1）：显示值 lerp 200ms 平滑；shutdown 闪烁 2Hz（250ms 相位）。
            heat_value = self.heat_shown(primary.id, primary.heat.heat)
            blink_on = (not primary.heat.shutdown_active) or self.shutdown_blink_on()
            draw_info_window(self.screen, origin, primary, self._font, heat_value=heat_value, heat_blink=blink_on)

    def _draw_info_or_hint(self, service: BattleService, origin: tuple[int, int], primary: Unit | None) -> None:
        """H5 INFO 页签：选中机甲画信息窗（D1 同链），未选中画提示文字。"""
        if isinstance(primary, Mech):
            heat_value = self.heat_shown(primary.id, primary.heat.heat)
            blink_on = (not primary.heat.shutdown_active) or self.shutdown_blink_on()
            draw_info_window(self.screen, origin, primary, self._font, heat_value=heat_value, heat_blink=blink_on)
        elif self._font is not None:
            hint = self._font.render("INFO: SELECT A MECH", True, _LABEL_COLOR)
            self.screen.blit(hint, (origin[0] + 8, origin[1] + 8))

    def _draw_roster(self, service: BattleService, origin: tuple[int, int]) -> None:
        """H5 VEHICLE 页签：玩家单位编队清单（id / 姿态 / hull%——官方页签语义
        载具清单 MVP：机甲+载具混排）。"""
        rect = pygame.Rect(origin[0], origin[1], MINIMAP_SIZE_PX, MINIMAP_SIZE_PX)
        pygame.draw.rect(self.screen, (12, 16, 22), rect)
        if self._font is None:
            return
        roster = [u for u in service.mechs.values() if u.faction.value == "player"]
        for index, unit in enumerate(roster[:14]):
            line = f"{unit.id}  {self._stance_text(unit)}  HULL {unit.hull_ratio * 100:.0f}%"
            self.screen.blit(
                self._font.render(line, True, _LABEL_COLOR),
                (origin[0] + 8, origin[1] + 8 + index * 16),
            )

    @staticmethod
    def _stance_text(unit: Unit) -> str:
        """火力姿态文本（HUD 状态行与面板 dropteam 槽位共用，含警戒后缀）。"""
        stance = unit.fire_mode.value.upper()
        if unit.guarding:
            stance += "+GUARD"
        return stance

    def _draw_unit(self, unit: Unit, cam_x: float, cam_y: float, *, selected: bool) -> None:
        """绘制单单位（Unit 泛化）：机甲/载具走各自精灵链，无资产时程序化几何回退。

        回退几何（无资产/未命中）：机甲与载具=阵营色方块（载具以 id 标签区分），
        炮塔=阵营色圆形基座（固定工事几何区分）；描边/选中框/血条/残骸共用存量绘制。
        P4：机甲命中 .ase 朝向帧时（_unit_sprite 朝向分支）先铺程序化半透明椭圆脚影
        （mesh_render.mech_shadow_surface，与选中框/血条程序化风格一致）；静态卡路径
        不加脚影——存量像素输出不变。
        2.30：载具程序化回退改 8 向梯形车体（heading 方位标识）+ 炮塔条
        （turret_heading 独立）；炮塔基座圆形照旧 + 炮塔条。官方 TGA 命中仍走
        存量 blit 路径（零改动）。
        2.20：fall_enabled 且机甲倒地中 → Fall 分支（旋转 90° + 沉降合成），结束
        （falling 收口）后自然落回存量残骸分支——残骸+火焰链路零改动。"""
        sx, sy = self.world_to_screen(unit.x, unit.y, cam_x, cam_y)
        depth = self._unit_depth_scale(unit.y, cam_y)  # W5R：iso=透视 scale，top=1
        sy -= self._elev_offset(unit.tile, unit.y, cam_y)  # P1-A：随所在 tile 高程同步上移
        # 2.29 JumpJet：跳跃中叠加抛物线视觉高度（起/落各 ≥2 帧程序化动画；
        # NONE 时零偏移——存量输出逐字节不变）。
        if isinstance(unit, Mech) and unit.jump_phase is not JumpPhase.NONE:
            sy -= round(unit.jump_height_px)
        # M2 四轮（原版复现）：机甲屏幕高 = 世界高 × 透视 scale（iso）；top 恒 _MECH_SIZE_PX。
        # 资产帧基准 MECH_SPRITE_PX → 深度比 ratio = 世界屏高 / 帧基准。
        if self._iso:
            unit_h = MECH_WORLD_HEIGHT_PX * depth
            ratio = unit_h / MECH_SPRITE_PX
        else:
            unit_h = float(_MECH_SIZE_PX)
            ratio = 1.0
        half = int(unit_h) // 2
        rect = pygame.Rect(sx - half, sy - half, int(unit_h), int(unit_h))
        # 2.20：fall_enabled 且机甲倒地中 → Fall 分支（旋转 90° + 沉降合成）；
        # 收口（falling=False）后自然落回存量残骸分支——残骸+火焰链路零改动。
        falling_mech: Mech | None = None
        fall_progress = 0.0
        if self.fall_enabled and isinstance(unit, Mech):
            progress = unit.fall_progress
            if progress is not None:
                falling_mech = unit
                fall_progress = progress
            else:
                self._fall_dust_done.discard(unit.id)  # 倒地收口：尘土留痕复位
        if falling_mech is not None:
            self._draw_fall_unit(falling_mech, sx, sy, half, ratio, fall_progress)
        elif isinstance(unit, Mech) and unit.alive and unit.knockdown_progress is not None:
            # A3 击倒 gesture 分支（官方 knockdown 语义——mech.h:112-121）：falling/down
            # → Fall{Forward/Backward} 轨迹帧（按 hit_dir 选向）；rising → GetUp 帧。
            # 无资产 → 回退站姿（现状恒等——knock 此前无 2D 表现）。
            self._draw_knock_unit(unit, sx, sy)
        elif isinstance(unit, Mech) and unit.alive and unit.hit_pulse_s > 0.0:
            # A3 轻击 gesture 分支（MECH_GESTURE_WALK_HIT_B/F 语义）：Hit{Dir} 四向
            # 踉跄帧（progress = 脉冲已流逝比）。无资产 → 回退站姿（现状恒等）。
            self._draw_hit_gesture_unit(unit, sx, sy)
        elif unit.alive:
            sprite = self._unit_sprite(unit, ratio)
            if sprite is not None:
                if isinstance(unit, Mech) and self._heading_frames_active(unit):
                    shadow = mech_shadow_surface(sprite.get_width())
                    # W4 脚影方向偏移（FR-2.1）：影随光照反方向（东南）偏移；
                    # iso 偏移按 scale/2 世界语义缩放（屏上 ≈15px@中心档）。
                    shadow_k = depth / 2.0 if self._iso else 1.0
                    self.screen.blit(
                        shadow,
                        shadow.get_rect(
                            center=(
                                sx + int(SHADOW_OFFSET_PX[0] * shadow_k),
                                sy + sprite.get_height() // 4 + int(SHADOW_OFFSET_PX[1] * shadow_k),
                            )
                        ),
                    )
                # MC2 资产命中：精灵按格子尺寸缩放绘制；阵营描边/选中框/血条仍程序化。
                sprite_rect = sprite.get_rect(center=(sx, sy))
                self.screen.blit(sprite, sprite_rect)
                pygame.draw.rect(self.screen, _MECH_BORDER_COLOR, sprite_rect, 2)
                if selected:
                    pygame.draw.rect(self.screen, _SELECTION_COLOR, sprite_rect.inflate(8, 8), 2)
            else:
                # W4 程序化脚影（FR-2.1 无资产生效）：椭圆影随光照反方向偏移，先影后体。
                shadow = mech_shadow_surface(_MECH_SIZE_PX)
                shadow_rect = shadow.get_rect(center=(sx + SHADOW_OFFSET_PX[0], sy + half // 2 + SHADOW_OFFSET_PX[1]))
                self.screen.blit(shadow, shadow_rect)
                if isinstance(unit, Turret):
                    self._draw_turret_body(unit, sx, sy, half, selected)
                elif isinstance(unit, Vehicle):
                    self._draw_vehicle_body(unit, sx, sy, half, selected)
                else:
                    pygame.draw.rect(self.screen, _FACTION_COLORS[unit.faction], rect)
                    pygame.draw.rect(self.screen, _MECH_BORDER_COLOR, rect, 2)
                    if selected:
                        pygame.draw.rect(self.screen, _SELECTION_COLOR, rect.inflate(8, 8), 2)
        else:
            # 摧毁残骸：深灰块 + 交叉裂纹（机甲全毁爆炸的几何表现）。
            pygame.draw.rect(self.screen, _WRECK_COLOR, rect)
            pygame.draw.line(self.screen, _MECH_BORDER_COLOR, rect.topleft, rect.bottomright, 2)
            pygame.draw.line(self.screen, _MECH_BORDER_COLOR, rect.bottomleft, rect.topright, 2)
        if unit.alive:
            # T-B D2 残骸终态（原版残骸无标识口径）：击毁/倒地期不绘名牌/血条——
            # 名牌/血条仅存活单位呈现（W7 destroy 像素钉采样不含标识层，零扰动）。
            self._draw_health_bar(unit, sx, sy - half - 10)
            self._draw_label(unit.id, sx, sy - half - 26)

    def _draw_vehicle_body(self, unit: Vehicle, sx: int, sy: int, half: int, selected: bool) -> None:
        """2.30 载具程序化车体：8 向梯形方位标识（heading）+ 炮塔条（turret_heading
        独立于车体）。炮塔条先画（车体覆盖枢轴段，条尖伸出鼻端——中心像素保持
        阵营色，p2/p3 程序化回退钉口径）。TGA 帧命中不走本分支（存量 blit 零改动）。"""
        self._draw_turret_barrel(sx, sy, half, unit.turret_heading)
        body = [(sx + round(px), sy + round(py)) for px, py in vehicle_body_polygon(half, unit.heading)]
        pygame.draw.polygon(self.screen, _FACTION_COLORS[unit.faction], body)
        pygame.draw.polygon(self.screen, _MECH_BORDER_COLOR, body, 2)
        if selected:
            pygame.draw.rect(
                self.screen, _SELECTION_COLOR, pygame.Rect(sx - half, sy - half, half * 2, half * 2).inflate(8, 8), 2
            )

    def _draw_turret_body(self, unit: Turret, sx: int, sy: int, half: int, selected: bool) -> None:
        """2.30 炮塔程序化几何：炮塔条（turret_heading 独立转动）先画 + 圆形基座
        （固定工事，存量口径；中心像素保持阵营色）。"""
        self._draw_turret_barrel(sx, sy, half, unit.turret_heading)
        pygame.draw.circle(self.screen, _FACTION_COLORS[unit.faction], (sx, sy), half)
        pygame.draw.rect(self.screen, _MECH_BORDER_COLOR, pygame.Rect(sx - half, sy - half, half * 2, half * 2), 2)
        if selected:
            pygame.draw.rect(
                self.screen, _SELECTION_COLOR, pygame.Rect(sx - half, sy - half, half * 2, half * 2).inflate(8, 8), 2
            )

    def _draw_turret_barrel(self, sx: int, sy: int, half: int, heading: int) -> None:
        """炮塔条（2.30）：基座中心 → turret_heading 方向的短粗线条（16 桶）。"""
        end = turret_barrel_end(half, heading)
        pygame.draw.line(
            self.screen,
            _MECH_BORDER_COLOR,
            (sx, sy),
            (sx + round(end[0]), sy + round(end[1])),
            3,
        )

    def _draw_fall_unit(self, unit: Mech, sx: int, sy: int, half: int, ratio: float, progress: float) -> None:
        """2.20 Fall 倒地合成（progress 0→1）：T-C1 官方 FallForward 帧优先（bake 8
        相位按进度选帧，官方帧自带姿态无需旋转；高度沉降与存量路径同口径叠加）；
        未命中回退存量路径——机体旋转 FALL_ROTATION_DEG×progress + 高程沉降
        FALL_SINK_PX×progress（精灵路径整面旋转 blit；程序化路径=阵营色方块绕
        底部角点旋转，W9 D4）。收口（falling=False）后落回存量残骸分支。"""
        angle = FALL_ROTATION_DEG * progress
        sink = round(FALL_SINK_PX * progress)
        fall_sprite = (
            None
            if self._assets is None
            else self._assets.scaled_mech_fall_sprite(unit.id, unit.heading, progress, MECH_SPRITE_PX)
        )
        if fall_sprite is not None:
            self.screen.blit(fall_sprite, fall_sprite.get_rect(center=(sx, sy + sink)))
            pygame.draw.rect(self.screen, _MECH_BORDER_COLOR, fall_sprite.get_rect(center=(sx, sy + sink)), 2)
        else:
            sprite = self._unit_sprite(unit, ratio)
            if sprite is not None:
                rotated = pygame.transform.rotate(sprite, angle)
                self.screen.blit(rotated, rotated.get_rect(center=(sx, sy + sink)))
                pygame.draw.rect(self.screen, _MECH_BORDER_COLOR, rotated.get_rect(center=(sx, sy + sink)), 2)
            else:
                # 程序化路径（W9 D4）：四角绕机体底右角点旋转（视觉逆时针倾倒，0°=
                # 站立原位、90°=躺倒于角点西侧），高度沉降随进度叠加。
                pivot_x, pivot_y = sx + half, sy + half + sink
                rad = math.radians(angle)
                cos_a, sin_a = math.cos(rad), math.sin(rad)
                corners = []
                for lx, ly in ((-2 * half, -2 * half), (0, -2 * half), (0, 0), (-2 * half, 0)):
                    corners.append(
                        (
                            pivot_x + round(lx * cos_a + ly * sin_a),
                            pivot_y + round(-lx * sin_a + ly * cos_a),
                        )
                    )
                pygame.draw.polygon(self.screen, _FACTION_COLORS[unit.faction], corners)
                pygame.draw.polygon(self.screen, _MECH_BORDER_COLOR, corners, 2)
        # 接地尘土（W9 D4）：倒地临近收口时在机体落点撒一小簇尘土（一发）。
        if progress >= FALL_DUST_PROGRESS:
            self._spawn_fall_dust(unit)

    def _spawn_fall_dust(self, unit: Mech) -> None:
        """接地尘土（W9 D4）：粒子层已注入且本机甲本次倒地未发过 → 撒 6 粒尘土
        （确定性偏移外扩，无随机源；每机甲每次倒地一发）。"""
        layer = self._particle_layer
        if layer is None or unit.id in self._fall_dust_done:
            return
        self._fall_dust_done.add(unit.id)
        for dx, dy in _FALL_DUST_OFFSETS:
            layer.pool.spawn("dust", unit.x + dx, unit.y + dy, dx * 4.0, dy * 4.0, 0.3, 3.0)

    @staticmethod
    def _depth_scaled(sprite: pygame.Surface, depth: float) -> pygame.Surface:
        """W5R：精灵按深度缩放（2% 死区防抖；top depth=1 恒直通）。"""
        if abs(depth - 1.0) <= 0.02:
            return sprite
        w, h = sprite.get_size()
        return pygame.transform.smoothscale(sprite, (max(1, int(w * depth)), max(1, int(h * depth))))

    def _unit_sprite(self, unit: Unit, depth: float = 1.0) -> pygame.Surface | None:
        """资产包单位精灵：机甲走存量 id 链（受损变体口径不变），载具/炮塔走
        resolve_unit_sprite（kind → stem 常量）；未注入/未命中 → None。

        P4 朝向帧：机甲优先取 .ase 预渲染朝向帧（按 unit.heading 选帧）；未命中
        回退静态卡链（受损变体口径仅在静态卡路径生效，docs/P4_DESIGN_20261121.md
        §8 偏离 2）。W5 行走动画：机甲移动中优先取预烘焙行走帧，未命中回退朝向帧
        ——静止路径不进入本分支（逐字节回归钉）。M2 四轮：机甲基准 MECH_SPRITE_PX
        帧高，返回前乘深度比 ratio = 世界屏高/帧高（FR-2.2 近大远小）。"""
        if self._assets is None:
            return None
        if isinstance(unit, Mech):
            if unit.move_target is not None:
                walk_sprite = self._assets.scaled_mech_walk_sprite(
                    unit.id, unit.heading, self._walk_phase(), MECH_SPRITE_PX
                )
                if walk_sprite is not None:
                    return self._depth_scaled(walk_sprite, depth)
            heading_sprite = self._assets.scaled_mech_heading_sprite(unit.id, unit.heading, MECH_SPRITE_PX)
            if heading_sprite is not None:
                return self._depth_scaled(heading_sprite, depth)
            damaged = unit.alive and unit.hull_ratio <= MECH_DAMAGED_HULL_RATIO
            return self._assets.scaled_mech_sprite(unit.id, MECH_SPRITE_PX, damaged=damaged)
        damaged = unit.alive and unit.hull_ratio <= MECH_DAMAGED_HULL_RATIO
        sprite = self._assets.scaled_unit_sprite(unit.sprite_kind, TILE_SIZE_PX, damaged=damaged)
        return self._depth_scaled(sprite, depth) if sprite is not None else None

    def _walk_phase(self) -> int:
        """W5 行走相位：全局时钟 → 相位索引（时间驱动，帧率无关，FR-2.4）。"""
        return (pygame.time.get_ticks() // WALK_PHASE_MS) % WALK_PHASE_COUNT

    def _heading_frames_active(self, unit: Mech) -> bool:
        """机甲当前是否使用 .ase 帧链（脚影铺设条件；缓存命中零开销）。

        W5：移动中行走帧命中同样铺设脚影（FR-4.2 脚影与帧链一致）；判定含
        walk 查询仅发生在移动中——静止路径输出与收口版逐字节一致。查询尺寸
        MECH_SPRITE_PX 与 _unit_sprite 同口径（缓存命中）。"""
        if self._assets is None:
            return False
        if (
            unit.move_target is not None
            and self._assets.scaled_mech_walk_sprite(unit.id, unit.heading, self._walk_phase(), MECH_SPRITE_PX)
            is not None
        ):
            return True
        return self._assets.scaled_mech_heading_sprite(unit.id, unit.heading, MECH_SPRITE_PX) is not None

    def preload_mech_frames(self, kinds: Iterable[str]) -> None:
        """T-C2：战前预热官方帧（lazy bake ~200ms/族 → 组合根初始化一次性前置）。

        委托资产包逐 kind 触发静态朝向 + walk 相位全量 bake；无资产包零操作，
        资产缺失恒 None——预热前后渲染输出不变（D7 回退语义）。"""
        if self._assets is not None:
            self._assets.preload_mech_frames(kinds, MECH_SPRITE_PX)

    def _draw_gates(self, service: BattleService, cam_x: float, cam_y: float) -> None:
        """G1 建筑门可视化（gate.cpp 语义）：关闭 = 实心障碍块，开启 = 描边空门框。
        无门战局零绘制（存量输出逐字节不变）。"""
        gates = getattr(service, "systems", None)
        if gates is None or not gates.gates:
            return
        for gate in gates.gates:
            color = self._GATE_OPEN_COLOR if gate.opened else self._GATE_CLOSED_COLOR
            for tile_x, tile_y in gate.tiles:
                rect = pygame.Rect(
                    int(tile_x * TILE_SIZE_PX - cam_x), int(tile_y * TILE_SIZE_PX - cam_y), TILE_SIZE_PX, TILE_SIZE_PX
                )
                pygame.draw.rect(self.screen, color, rect, width=1 if gate.opened else 0)

    def _draw_sensor_blips(self, service: BattleService, cam_x: float, cam_y: float) -> None:
        """H3 传感器打击显形（missiongui.cpp:269 sendSensorStrike 语义近似）：
        脉冲激活期内，各脉冲半径内存活敌方单位画 blip——官方 Data/Art/blip.tga
        直引（H1 收口），无资产回退程序化黄点。无脉冲零绘制（存量输出不变）。"""
        strikes = getattr(service, "sensor_strikes", None)
        if not strikes:
            return
        blip = self._assets.blip_sprite if self._assets is not None else None
        for strike in strikes:
            for unit in service.mechs.values():
                if not unit.alive or unit.faction.value != "enemy":
                    continue
                if math.hypot(unit.x - strike.x, unit.y - strike.y) <= strike.radius_px:
                    pos = (int(unit.x - cam_x), int(unit.y - cam_y))
                    if blip is not None:
                        self.screen.blit(blip, blip.get_rect(center=pos))
                    else:
                        pygame.draw.circle(self.screen, (255, 210, 80), pos, 5)

    def _draw_weather(self, service: BattleService) -> None:
        """G1 雨幕 overlay → A5 天光联动（weather.cpp:268-278 + camera.cpp:1188-1215
        直源）：夜色层（nightFactor 线性）+ 日落红晕（近地平线 <35° 渐显）+ 雨暗层
        （weatherNightFactor = rainLightLevel/4 官方式，替代 H6 两档常量）+ 雨丝/
        雪花（snow 为程序化近似留痕——官方 weather.cpp 无雪系统实证）+ storm 白闪
        帧（H6 既有链）。clear 全缺 → 零绘制（存量输出逐字节不变）。"""
        systems = getattr(service, "systems", None)
        if systems is None:
            return
        weather = systems.weather
        rain_light = float(getattr(systems, "rain_light_level", 0.0))
        night = float(getattr(systems, "night_factor", 0.0))
        sunset = float(getattr(systems, "sunset_factor", 0.0))
        if weather == "clear" and night <= 0.0 and sunset <= 0.0:
            return
        width, height = self.screen.get_size()
        # A5 夜色层（camera.cpp:1188-1197 nightFactor 直源；夜色取夜 ambient 深蓝向）。
        if night > 0.0:
            night_layer = pygame.Surface((width, height), pygame.SRCALPHA)
            night_layer.fill((8, 10, 26, round(130 * night)))
            self.screen.blit(night_layer, (0, 0))
        # A5 日落红晕（camera.cpp:1209-1215 近地平线渐显；sunset 色直源）。
        if sunset > 0.0:
            sunset_layer = pygame.Surface((width, height), pygame.SRCALPHA)
            sunset_layer.fill((205, 84, 31, round(90 * sunset)))
            self.screen.blit(sunset_layer, (0, 0))
        # A5 雨暗层（weather.cpp:276 weatherNightFactor = rainLightLevel/4 直源式；
        # snow 弱暗半档——程序化近似口径）。
        if rain_light > 0.0 and weather in ("rain", "storm", "snow"):
            dim_scale = 140.0 if weather != "snow" else 70.0
            dim = pygame.Surface((width, height), pygame.SRCALPHA)
            dim.fill((10, 16, 32, round(dim_scale * rain_light / 4.0)))
            self.screen.blit(dim, (0, 0))
        # 降水粒子：雨丝（33ms 帧种子斜线）/ 雪花（66ms 慢相白点，确定性种子）。
        if weather in ("rain", "storm"):
            rng = random.Random(pygame.time.get_ticks() // 33)
            for _ in range(self._RAIN_STREAK_COUNT):
                x = rng.uniform(0, width)
                y = rng.uniform(0, height)
                pygame.draw.line(self.screen, self._RAIN_COLOR, (x, y), (x - 6.0, y - 18.0), 1)
        elif weather == "snow":
            rng = random.Random(pygame.time.get_ticks() // 66)
            for _ in range(self._SNOW_FLAKE_COUNT):
                x = rng.uniform(0, width)
                y = rng.uniform(0, height)
                radius = 1 + int(rng.random() * 2.0)
                pygame.draw.circle(self.screen, self._SNOW_COLOR, (int(x), int(y)), radius)
        # H6 闪电闪帧（lightening_level 64..255 → 白闪 alpha；flicker 衰减在
        # systems._tick_lightening 推进——渲染层只消费）。
        flash_level = float(getattr(systems, "lightening_level", 0.0))
        if weather == "storm" and flash_level > 0.0:
            flash_alpha = min(200, int(flash_level * 0.8))
            flash = pygame.Surface((width, height), pygame.SRCALPHA)
            flash.fill((240, 240, 255, flash_alpha))
            self.screen.blit(flash, (0, 0))

    # G1 建筑门/雨幕配色与密度（docs/G123_MISSION_SYSTEMS_PLAN_20261217.md §2 G1）
    _GATE_CLOSED_COLOR = (110, 72, 40)
    _GATE_OPEN_COLOR = (70, 96, 62)
    _RAIN_COLOR = (170, 190, 220)
    _RAIN_STREAK_COUNT = 140
    _SNOW_COLOR = (240, 244, 250)  # A5 雪花（程序化近似——官方无雪系统留痕）
    _SNOW_FLAKE_COUNT = 110
    _RAIN_DIM_ALPHA = 60  # H6 rain dim 常量退役（A5 rain_light_level 官方式替代）——保留兼容引用
    _STORM_DIM_ALPHA = 110  # H6 storm dim 常量退役（同上）——保留兼容引用

    def _draw_decorations(self, cam_x: float, cam_y: float) -> None:
        """环境点缀（Wave V1）：非道路空 tile 的树/房精灵，画在地形之上、机甲之下。
        资产未注入或单个 kind 未命中时逐个跳过；纯装饰不参与命中。"""
        if not self._decorations or self._assets is None:
            return
        for tile_x, tile_y, kind in self._decorations:
            wy = tile_y * TILE_SIZE_PX + TILE_SIZE_PX // 2
            # M2 六轮：iso 下装饰随深度缩放（官方近大远小；固定 32px 在 3-7× 行带
            # 放大的地面上成"小图标"）。top 投影 depth=1 尺寸不变（逐字节回归）。
            # 封顶 _DECORATION_MAX_PX：TGL 装饰源为多对象拼合图集，过度放大暴露穿帮。
            size = _DECORATION_SIZE_PX
            if self._iso:
                size = min(_DECORATION_MAX_PX, max(1, round(size * self._unit_depth_scale(wy, cam_y))))
            sprite = self._assets.scaled_environment_sprite(kind, size)
            if sprite is None:
                continue
            sx, sy = self.world_to_screen(
                tile_x * TILE_SIZE_PX + TILE_SIZE_PX // 2,
                wy,
                cam_x,
                cam_y,
            )
            sy -= self._elev_offset((tile_x, tile_y), tile_y * TILE_SIZE_PX + TILE_SIZE_PX / 2, cam_y)
            self.screen.blit(sprite, sprite.get_rect(center=(sx, sy)))

    def _draw_health_bar(self, unit: Unit, center_x: int, top: int) -> None:
        width, height = _HEALTH_BAR_WIDTH, _HEALTH_BAR_HEIGHT
        bg = pygame.Rect(center_x - width // 2, top, width, height)
        pygame.draw.rect(self.screen, (40, 16, 16), bg)
        fill_width = int(width * unit.hull_ratio)
        if fill_width > 0:
            pygame.draw.rect(self.screen, (80, 200, 80), (bg.x, bg.y, fill_width, height))

    def _draw_label(self, text: str, center_x: int, top: int) -> None:
        if self._font is None:
            return
        label = self._font.render(text, True, _LABEL_COLOR)
        self.screen.blit(label, (center_x - label.get_width() // 2, top - 12))

    def _draw_move_marker(self, target: tuple[float, float], cam_x: float, cam_y: float) -> None:
        """移动目的地光标（T-B D1 → T-C4 官方帧）：cursors.fit Cursor0（walk）帧优先
        （洋红色键透明，居中 blit 免锚点）；缺失回退 T-B 程序化角框+箭头（恒等）。
        iso 深度透视缩放（装饰/单位同源 _unit_depth_scale，水域足迹先例）；top 投影
        恒基准尺寸（depth=1）。"""
        sx, sy = self.world_to_screen(target[0], target[1], cam_x, cam_y)
        sy -= self._elev_offset(self._tile_of_px(target[0], target[1]), target[1], cam_y)  # P1-A：目标 tile 高程
        scale = self._unit_depth_scale(target[1], cam_y)
        if self._assets is not None:
            frame = self._assets.move_cursor_frame(max(4, round(_MOVE_CURSOR_FRAME_PX * scale)))
            if frame is not None:
                self.screen.blit(frame, frame.get_rect(center=(sx, sy)))
                return
        half = max(_MOVE_MARKER_MIN_HALF_PX, round(_MOVE_MARKER_BASE_PX / 2 * scale))
        arm = max(_MOVE_MARKER_MIN_ARM_PX, round(_MOVE_MARKER_ARM_PX * scale))
        color = _MOVE_MARKER_COLOR
        for sign_x, sign_y in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
            corner_x = sx + sign_x * half
            corner_y = sy + sign_y * half
            pygame.draw.line(self.screen, color, (corner_x, corner_y), (corner_x - sign_x * arm, corner_y), 2)
            pygame.draw.line(self.screen, color, (corner_x, corner_y), (corner_x, corner_y - sign_y * arm), 2)
        head = max(_MOVE_MARKER_MIN_ARM_PX, round(_MOVE_MARKER_HEAD_PX * scale))
        pygame.draw.line(self.screen, color, (sx, sy - head), (sx, sy + head), 2)  # 箭干（下指落点）
        pygame.draw.line(self.screen, color, (sx, sy + head), (sx - head, sy), 2)  # 左翼
        pygame.draw.line(self.screen, color, (sx, sy + head), (sx + head, sy), 2)  # 右翼

    def _draw_attack_mark(self, target: Unit, cam_x: float, cam_y: float) -> None:
        """攻击目标高亮：围绕被指定目标画一圈红色外框（M1 几何风格）。"""
        sx, sy = self.world_to_screen(target.x, target.y, cam_x, cam_y)
        sy -= self._elev_offset(target.tile, target.y, cam_y)  # P1-A：目标所在 tile 高程
        half = _MECH_SIZE_PX // 2
        rect = pygame.Rect(sx - half, sy - half, _MECH_SIZE_PX, _MECH_SIZE_PX)
        pygame.draw.rect(self.screen, _ATTACK_MARK_COLOR, rect.inflate(12, 12), 2)

    def _draw_drag_rect(self, rect: tuple[float, float, float, float], cam_x: float, cam_y: float) -> None:
        """框选拖拽矩形（世界坐标四元组 → 屏幕细边框）。"""
        x0, y0, x1, y1 = rect
        sx0, sy0 = self.world_to_screen(min(x0, x1), min(y0, y1), cam_x, cam_y)
        sx1, sy1 = self.world_to_screen(max(x0, x1), max(y0, y1), cam_x, cam_y)
        pygame.draw.rect(self.screen, _SELECTION_COLOR, pygame.Rect(sx0, sy0, sx1 - sx0, sy1 - sy0), 1)

    def _draw_hud(
        self, service: BattleService, *, auto_command: bool = False, show_hints: bool = True, paused: bool = False
    ) -> None:
        """底部状态行：火力姿态（含警戒/关机）、热量、选中列表、托管状态（AUTO: ON）、
        暂停标记（PAUSED）与键位提示。"""
        if self._font is None:
            return
        primary = service.selected
        if primary is None:
            stance = "-"
            heat_text = ""
        else:
            stance = self._stance_text(primary)
            heat_text = f" | HEAT: {primary.heat.heat:.0f}"
            if primary.heat.shutdown_active:
                heat_text += " [SHUTDOWN]"
        names = ",".join(service.selected_ids) if service.selected_ids else "-"
        text = f"FIRE: {stance} | SEL: {names}{heat_text}"
        if primary is not None:
            # P1-A：选中单位所在 tile 高程（ASCII，收进现有状态行尾部惯例）。
            text += f" | ELEV: {self._logical_elevation(primary.tile)}"
            # P1-B：锁定目标视线被地形遮挡提示（flat 快路径恒通 → 永不追加，
            # 存量 flat 帧逐字节不变）。
            target = service.get(primary.attack_target_id) if primary.attack_target_id is not None else None
            if (
                target is not None
                and target.alive
                and not service.elevation.has_line_of_sight(primary.tile, target.tile)
            ):
                text += " | NO LOS"
        if auto_command:
            text += " | AUTO: ON"
        if paused:
            text += " | PAUSED"
        if show_hints:
            # pygame 内置字体无 CJK 字形，提示行用 ASCII 保证可渲染（中文键位说明见 README）。
            # W7（D9）：追加 M 静音与滚轮缩放提示（与面板模式共用 _HINT_TEXT）。
            text += f" | {_HINT_TEXT}"
        line = self._font.render(text, True, _LABEL_COLOR)
        self.screen.blit(line, (8, self.screen.get_height() - 20))

    def _bolt_colors(self, projectile: Projectile, service: BattleService) -> WeaponBoltColors | None:
        """波3 官方四段弹色解析单点：攻击者武器 → pack.weapon_bolt_colors
        （BGR→RGB 官方 bgrTorgb 语义）。无资产/攻击者缺武器/无映射件 → None
        （A2 程序化色系回退口径）。"""
        if self._assets is None:
            return None
        attacker = service.get(projectile.attacker_id)
        weapon = getattr(attacker, "weapon", None)
        if weapon is None:
            return None
        return self._assets.weapon_bolt_colors(str(getattr(weapon, "name", "")))

    def _bolt_params(self, projectile: Projectile, service: BattleService) -> WeaponBoltParams | None:
        """W4 弹体几何参数单点：攻击者武器 → pack.weapon_bolt_params（weaponbolt.h
        ProjectileLength/BulgeLength/BulgeWidth 直源）。无资产/无段 → None
        （程序化几何回退口径——ppc 等 beam 类无段实证）。"""
        if self._assets is None:
            return None
        attacker = service.get(projectile.attacker_id)
        weapon = getattr(attacker, "weapon", None)
        if weapon is None:
            return None
        return self._assets.weapon_bolt_params(str(getattr(weapon, "name", "")))

    def _draw_projectile(self, projectile: Projectile, service: BattleService, cam_x: float, cam_y: float) -> None:
        """弹丸绘制（P2 三分类 + A2 官方 WeaponBolt 观感直源——weaponbolt.h:53-84）：

        - ENERGY = beam 光束（isBeam/beamDuration/beamWiggle :72-74）：发射者→弹丸
          当前位置双层线束（外层宽青 + 内芯白亮），中点正弦横摆 wiggle（弹丸推进
          即相位——天然 beamDuration 存续，到达即灭）；
        - BALLISTIC = 拉长弹体（projLength/bulgeWidth :58-60）：沿飞行方向胶囊
          （前亮黄后暗橙渐变段）；
        - MISSILE = 弹体 + 尾焰（arcEffect :80-81 弧线语义留痕，尾焰取反向三角）。
        波3：武器 .fit [BoltProjectileData] 四段色直源（front=弹着端/back=枪口端，
        bgrTorgb 官方语义）——lrm 弹体灰弹头+红橙尾焰（lrm.fit 实证）、AC 黄系、
        gauss 青系；无映射/无资产 → A2 程序化色系（激光系调色板索引挂起留痕）。"""
        sx, sy = self.world_to_screen(projectile.x, projectile.y, cam_x, cam_y)
        sy -= self._elev_offset(
            self._tile_of_px(projectile.x, projectile.y), projectile.y, cam_y
        )  # P1-A：所在 tile 高程
        colors = self._bolt_colors(projectile, service)
        if projectile.wtype is WeaponType.ENERGY:
            self._draw_beam(projectile, service, cam_x, cam_y)
            return
        # 飞行方向单位向量（弹丸 → 弹着点）
        dx = projectile.impact_x - projectile.x
        dy = projectile.impact_y - projectile.y
        dist = math.hypot(dx, dy) or 1.0
        ux, uy = dx / dist, dy / dist
        if projectile.wtype is WeaponType.MISSILE:
            body_color = colors.front if colors is not None else _MISSILE_PROJECTILE_COLOR
            flame_color = colors.back if colors is not None else _MISSILE_FLAME_COLOR
            pygame.draw.rect(self.screen, body_color, (sx - 2, sy - 2, 4, 4))
            # 尾焰：反向（弹着点 → 弹丸方向）渐隐三角（Missile_flare 语义近似）；
            # W4：尾焰长 = BulgeLength × 0.6（官方 fit 几何直源，lrm 15→9px 实证）
            params = self._bolt_params(projectile, service)
            flame_len = int(min(16.0, max(6.0, params.bulge_length * 0.6))) if params is not None else 10
            tip_x = int(sx - ux * flame_len)
            tip_y = int(sy - uy * flame_len)
            pygame.draw.polygon(
                self.screen,
                flame_color,
                [(sx - int(uy * 2), sy + int(ux * 2)), (sx + int(uy * 2), sy - int(ux * 2)), (tip_x, tip_y)],
            )
        else:
            # 拉长弹体：沿飞行方向两段胶囊（前=front 弹着端亮/后=back 枪口端暗）；
            # W4：半长 = ProjectileLength × 0.3、宽 = BulgeWidth × 2（官方 fit 几何
            # 直源——ac10 30/2.0 → 9px×4、gauss 20/2.5 → 6px×5；0.6 标定族拆半口径）
            params = self._bolt_params(projectile, service)
            half_len = int(min(20.0, max(3.0, params.projectile_length * 0.3))) if params is not None else 6
            width = max(2, min(5, round(params.bulge_width * 2))) if params is not None else 3
            head_color = colors.front if colors is not None else _PROJECTILE_COLOR
            tail_color = colors.back if colors is not None else _BOLT_TAIL_COLOR
            head_x = int(sx + ux * half_len)
            head_y = int(sy + uy * half_len)
            tail_x = int(sx - ux * half_len)
            tail_y = int(sy - uy * half_len)
            pygame.draw.line(self.screen, tail_color, (tail_x, tail_y), (sx, sy), width)
            pygame.draw.line(self.screen, head_color, (sx, sy), (head_x, head_y), width)

    def _draw_beam(self, projectile: Projectile, service: BattleService, cam_x: float, cam_y: float) -> None:
        """A2 能量武器 beam 光束：发射者→弹丸当前位置，6 段折线正弦横摆
        （beamWiggle 语义）+ 外层宽束/内芯亮线双层。发射者不在场（已毁）→
        退化为弹丸亮点。"""
        attacker = service.get(projectile.attacker_id)
        colors = self._bolt_colors(projectile, service)  # 波3：官方弹色（激光系映射挂起 → None 回退）
        glow = colors.mid_edge if colors is not None else _ENERGY_BEAM_GLOW_COLOR
        core = colors.middle if colors is not None else _ENERGY_BEAM_CORE_COLOR
        sx, sy = self.world_to_screen(projectile.x, projectile.y, cam_x, cam_y)
        sy -= self._elev_offset(self._tile_of_px(projectile.x, projectile.y), projectile.y, cam_y)
        if attacker is None or not attacker.alive:
            pygame.draw.circle(self.screen, _ENERGY_PROJECTILE_COLOR, (sx, sy), 3)
            return
        ax, ay = self.world_to_screen(attacker.x, attacker.y, cam_x, cam_y)
        ay -= self._elev_offset(self._tile_of_px(attacker.x, attacker.y), attacker.y, cam_y)
        segments = _BEAM_SEGMENTS
        dx, dy = sx - ax, sy - ay
        length = math.hypot(dx, dy) or 1.0
        px, py = -dy / length, dx / length  # 垂直向（wiggle 摆动轴）
        progress = 1.0 - min(length / _BEAM_FADE_LENGTH_PX, 1.0)  # 越接近弹着点越亮
        points = []
        for i in range(segments + 1):
            t = i / segments
            # 中点摆幅最大、两端锚定（正弦半波）；相位随弹丸推进（每帧位移）
            offset = math.sin(t * math.pi) * math.sin(progress * math.tau) * _BEAM_WIGGLE_PX
            points.append(
                (
                    int(ax + dx * t + px * offset),
                    int(ay + dy * t + py * offset),
                )
            )
        pygame.draw.lines(self.screen, glow, False, points, 4)
        pygame.draw.lines(self.screen, core, False, points, 1)
        pygame.draw.circle(self.screen, _ENERGY_PROJECTILE_COLOR, (sx, sy), 3)

    def _draw_knock_unit(self, unit: Mech, sx: int, sy: int) -> None:
        """A3 击倒 gesture 合成：falling/down → Fall 轨迹帧（progress 0→1 选相位，
        按 hit_dir 选 FallForward/FallBackward）；rising → GetUp 帧（progress 1→0
        反向选相位——起身进度）。官方帧自带姿态无需旋转/沉降；无资产 → 保留原
        站姿 blit（现状恒等回退）。"""
        progress = unit.knockdown_progress
        if progress is None or not unit.alive or self._assets is None:
            return
        rising = unit.getup_active
        suffix = (ASE_GETUP_SUFFIX_BY_DIR if rising else ASE_FALL_SUFFIX_BY_DIR).get(
            unit.hit_dir, ASE_FALL_FORWARD_SUFFIX
        )
        gesture = self._assets.scaled_mech_gesture_sprite(
            unit.id, unit.heading, progress, MECH_SPRITE_PX, suffix=suffix
        )
        if gesture is not None:
            self.screen.blit(gesture, gesture.get_rect(center=(sx, sy)))
            pygame.draw.rect(self.screen, _MECH_BORDER_COLOR, gesture.get_rect(center=(sx, sy)), 2)

    def _draw_hit_gesture_unit(self, unit: Mech, sx: int, sy: int) -> None:
        """A3 轻击 gesture 合成（MECH_GESTURE_WALK_HIT_B/F 语义）：Hit{Dir} 四向
        踉跄轨迹帧，progress = 脉冲已流逝比（击中瞬间 0 → 恢复 1）。无资产 →
        保留原站姿 blit（现状恒等回退）。"""
        if not unit.alive or self._assets is None:
            return
        suffix = ASE_HIT_SUFFIX_BY_DIR.get(unit.hit_dir)
        if suffix is None:
            return
        progress = (HIT_PULSE_S - unit.hit_pulse_s) / HIT_PULSE_S
        gesture = self._assets.scaled_mech_gesture_sprite(
            unit.id, unit.heading, progress, MECH_SPRITE_PX, suffix=suffix
        )
        if gesture is not None:
            self.screen.blit(gesture, gesture.get_rect(center=(sx, sy)))

    def _draw_objectives(self) -> None:
        """W1 任务 2：HUD 目标面板（左上角半透明背景 + 分组标题 + 程序化复选框）。

        布局：左上角 (10, 10) 偏移，宽 400px × 高自适应，半透明黑背景 alpha=180。
        分组：PRIMARY / SECONDARY / BONUS（有目标才显示分组标题）。
        复选框：12×12px，绿勾（√）/ 白框（☐）/ 红叉（✗）。
        """
        if self._objectives is None or not self._objectives.objectives:
            return  # 无目标系统或空目标列表 → 不绘制面板

        # 半透明背景面板（黑色 alpha=180，遮罩效果）
        panel_x, panel_y = 10, 10
        panel_width = 400
        line_height = 20

        # 计算面板高度：标题 + 各分组（标题 + 目标列表）
        title_height = 30
        group_heights = []
        for obj_type in [ObjectiveType.PRIMARY, ObjectiveType.SECONDARY, ObjectiveType.BONUS]:
            type_objs = [obj for obj in self._objectives.objectives if obj.type == obj_type]
            if type_objs:
                group_heights.append(25 + len(type_objs) * line_height)  # 分组标题 25px + 每目标 20px

        panel_height = title_height + sum(group_heights) + 10  # 底部留 10px padding
        panel_rect = pygame.Rect(panel_x, panel_y, panel_width, panel_height)
        panel_surf = pygame.Surface(panel_rect.size, pygame.SRCALPHA)
        panel_surf.fill((0, 0, 0, 180))  # 黑色半透明 alpha=180
        self.screen.blit(panel_surf, panel_rect.topleft)

        # 面板标题（白色加粗 20px）
        if self._font_bold is not None:
            title = self._font_bold.render("MISSION OBJECTIVES", True, (255, 255, 255))
            self.screen.blit(title, (panel_x + 10, panel_y + 5))

        # 分组渲染
        y_offset = panel_y + title_height
        for obj_type in [ObjectiveType.PRIMARY, ObjectiveType.SECONDARY, ObjectiveType.BONUS]:
            type_objs = [obj for obj in self._objectives.objectives if obj.type == obj_type]
            if not type_objs:
                continue  # 跳过空组

            # 分组标题（灰白色 16px）
            if self._font is not None:
                group_title = self._font.render(
                    f"{obj_type.value.upper()}:",
                    True,
                    (200, 200, 200),
                )
                self.screen.blit(group_title, (panel_x + 10, y_offset))
            y_offset += 25

            # 目标列表
            for obj in type_objs:
                # 程序化复选框（12×12px，左对齐 20px）
                checkbox_x = panel_x + 20
                checkbox_y = y_offset + 4  # 垂直居中对齐文本基线
                checkbox_color = {
                    ObjectiveStatus.COMPLETED: (0, 255, 0),  # 绿色
                    ObjectiveStatus.FAILED: (255, 0, 0),  # 红色
                    ObjectiveStatus.PENDING: (255, 255, 255),  # 白色
                }[obj.status]

                # 绘制复选框边框（2px 线宽）
                pygame.draw.rect(
                    self.screen,
                    checkbox_color,
                    (checkbox_x, checkbox_y, 12, 12),
                    2,  # 边框宽度
                )

                # 绘制状态符号
                if obj.status == ObjectiveStatus.COMPLETED:
                    # 绿勾（√）：两条斜线组成对勾
                    pygame.draw.line(
                        self.screen,
                        checkbox_color,
                        (checkbox_x + 2, checkbox_y + 6),
                        (checkbox_x + 5, checkbox_y + 9),
                        2,
                    )
                    pygame.draw.line(
                        self.screen,
                        checkbox_color,
                        (checkbox_x + 5, checkbox_y + 9),
                        (checkbox_x + 10, checkbox_y + 2),
                        2,
                    )
                elif obj.status == ObjectiveStatus.FAILED:
                    # 红叉（✗）：两条对角线
                    pygame.draw.line(
                        self.screen,
                        checkbox_color,
                        (checkbox_x + 2, checkbox_y + 2),
                        (checkbox_x + 10, checkbox_y + 10),
                        2,
                    )
                    pygame.draw.line(
                        self.screen,
                        checkbox_color,
                        (checkbox_x + 10, checkbox_y + 2),
                        (checkbox_x + 2, checkbox_y + 10),
                        2,
                    )
                # PENDING 状态只画边框，不画符号

                # 目标描述文本（白色 16px，右侧对齐复选框）
                if self._font is not None:
                    desc = self._font.render(obj.description, True, (255, 255, 255))
                    self.screen.blit(desc, (checkbox_x + 18, y_offset))

                y_offset += line_height
