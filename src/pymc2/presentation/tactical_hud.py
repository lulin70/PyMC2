"""W6 战术地图（2.8）+ 信息窗口（2.9）：程序化 HUD 组件（渲染层）。

零资产零领域侵入（W6_DESIGN §2）：缩略图 = renderer 地形底图降采样烘焙（D2）；
映射 = 世界像素 → 缩略图的单一尺度仿射（D3，误差构造性 <1px，验收线 2 tile）；
视野框 = 屏幕四角逆变换 polygon（D4，top=矩形/iso=四边形统一路径）；单位点与
目标星标每帧叠加、不改烘焙底图（D5）；信息窗口每帧重绘（D7，受击同帧刷新零
事件通道）。槽位对齐 buttonlayout1280.fit 实测：战术地图（[Static6/7] mapframe
之间）与信息窗口（[InfoWindow]）同槽 (4,556) 208×208，选中时信息窗口覆盖
（D1 官方 tab 语义）；无面板布局时回退屏幕左下角（D8）。"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

import pygame

from pymc2.domain.entities.mech import MAP_SIZE_PX, MAP_TILES, TILE_SIZE_PX, Faction, Mech, MechLocation
from pymc2.domain.entities.mech_chassis import _MEDIUM_TEMPLATE  # noqa: SLF001 - 渲染层只读上限比例
from pymc2.domain.entities.unit import Unit
from pymc2.domain.systems.heat import MAX_HEAT as _MAX_HEAT
from pymc2.services.sensor_service import SensorState

MINIMAP_SIZE_PX = 208
# fit 实测槽位（1024×768 画布参照系）：[Static6] x=212..227 / [Static7] x=0..4 之间。
MAP_SLOT_POS_FIT = (4, 556)

# 2.17 热量条几何（hull 条正下方的几何条形；绿→红随热量比渐变）。
_HEAT_BAR_SIZE = (180, 5)
_HEAT_BAR_BG = (40, 16, 16)
_HEAT_BAR_LOW = (80, 200, 80)
_HEAT_BAR_HIGH = (220, 80, 60)

# 单位点/星标/视野框分色（D5：玩家绿、敌红、残骸灰、目标金星、视野框亮白）。
_MINIMAP_BORDER = (140, 140, 140)
_MINIMAP_VIEW = (235, 235, 235)
# W9 D6：minimap 水域 tile 底色（与主图水域同判定源 terrain_rules，观感同族）。
_MINIMAP_WATER = (44, 84, 150)
# 2.22 森林 minimap 淡绿（W9 目检返工缺陷 1；判源同主图 set_forest_tiles 注入集）。
_MINIMAP_FOREST = (110, 160, 96)
_MINIMAP_PLAYER = (90, 220, 90)
_MINIMAP_ENEMY = (235, 75, 60)
_MINIMAP_WRECK = (130, 130, 130)
_MINIMAP_TARGET = (255, 210, 60)
# 2.28 传感器雷达（M6）：雷达态敌点琥珀色（可视红/未知隐藏）；雷达范围圈淡蓝。
_MINIMAP_RADAR = (235, 165, 60)
_MINIMAP_SENSOR_RING = (96, 150, 220)

# 信息窗口配色（程序化深底面板，风格对齐 V3 面板槽位文字）。
_INFO_BG = (16, 20, 26)
_INFO_BORDER = (110, 118, 128)
_INFO_TEXT = (225, 228, 232)
_INFO_TEXT_DIM = (200, 120, 110)
_PART_BG = (34, 38, 44)
_ARMOR_COLOR = (95, 200, 95)
_STRUCTURE_COLOR = (95, 140, 225)
_DESTROYED_COLOR = (85, 85, 90)

# 部位上限比例基准（中型模板，渲染层只读）：cap(loc) = max_hull × (ta+ts)/Σ，
# armor/structure 上限再按模板内占比拆分（D6：数值直读 parts，上限仅用于条形占比）。
_TEMPLATE_TOTAL = sum(armor + structure for armor, structure in _MEDIUM_TEMPLATE.values())

# 8 部位人形布局（相对部件区原点 (6,42) 的 (x,y,w,h)，区宽 96px：HD 顶中 →
# CT 中柱 → LT/RT 两侧 → LA/RA 两翼 → LL/RL 底部，D6）。
_PARTS_AREA = (6, 42)
_PART_RECTS: dict[MechLocation, tuple[int, int, int, int]] = {
    MechLocation.HEAD: (34, 0, 28, 14),
    MechLocation.CT: (36, 18, 24, 46),
    MechLocation.LT: (18, 18, 14, 46),
    MechLocation.RT: (64, 18, 14, 46),
    MechLocation.LA: (4, 22, 12, 38),
    MechLocation.RA: (80, 22, 12, 38),
    MechLocation.LL: (22, 68, 24, 36),
    MechLocation.RL: (50, 68, 24, 36),
}
# 部位内数值文本的最小部位尺寸（16px 字体可读下限；更小部位只画色条）。
_PART_TEXT_MIN_W = 24
_PART_TEXT_MIN_H = 30
# 武器列表区（相对窗口原点）：右列逐行，行距对齐面板槽位文本。
_WEAPON_COL_X = 106
_WEAPON_COL_Y = 46
_WEAPON_LINE_STEP = 15
_WEAPON_MAX_LINES = 10


@dataclass(frozen=True)
class PartDisplay:
    """单部位展示模型（纯函数产出，绘制与测试同源——U11 数值同源断言面）。"""

    armor: float
    structure: float
    armor_cap: int
    structure_cap: int
    destroyed: bool


def bake_minimap(
    terrain: pygame.Surface,
    size: int = MINIMAP_SIZE_PX,
    y_offset: int = 0,
    water_tiles: frozenset[tuple[int, int]] | None = None,
    forest_tiles: frozenset[tuple[int, int]] | None = None,
) -> pygame.Surface:
    """地形底图 → 缩略图（D2）：取世界区（terrace 顶部预留以下）一次 smoothscale。

    W9 D6：``water_tiles``（terrain_rules 同源水域集合）注入时逐 tile 画水色——
    战术 minimap 与简报缩略同步受益；None/空集 = 存量输出逐字节不变。
    W9 目检返工：``forest_tiles``（2.22 注入集合）同款逐 tile 淡绿叠加。"""
    src_w = min(MAP_SIZE_PX, terrain.get_width())
    src_h = min(MAP_SIZE_PX, terrain.get_height() - y_offset)
    region = terrain.subsurface((0, y_offset, src_w, src_h))
    minimap = pygame.transform.smoothscale(region, (size, size))
    if water_tiles:
        step = size / MAP_TILES
        for tile_x, tile_y in water_tiles:
            rect = pygame.Rect(
                round(tile_x * step),
                round(tile_y * step),
                max(1, round((tile_x + 1) * step) - round(tile_x * step)),
                max(1, round((tile_y + 1) * step) - round(tile_y * step)),
            )
            minimap.fill(_MINIMAP_WATER, rect)
    if forest_tiles:
        step = size / MAP_TILES
        for tile_x, tile_y in forest_tiles:
            rect = pygame.Rect(
                round(tile_x * step),
                round(tile_y * step),
                max(1, round((tile_x + 1) * step) - round(tile_x * step)),
                max(1, round((tile_y + 1) * step) - round(tile_y * step)),
            )
            minimap.fill(_MINIMAP_FOREST, rect)
    return minimap


def world_to_minimap(x: float, y: float, size: int = MINIMAP_SIZE_PX) -> tuple[int, int]:
    """世界像素 → 缩略图像素（D3 纯仿射）：单一尺度 size/MAP_SIZE_PX，端点钳内。"""
    scale = size / MAP_SIZE_PX
    px = max(0, min(size - 1, int(x * scale)))
    py = max(0, min(size - 1, int(y * scale)))
    return (px, py)


def map_origin_with_panel(panel_offset: tuple[int, int]) -> tuple[int, int]:
    """面板模式槽位原点：panel_offset + fit 槽位 (4,556)。"""
    return (panel_offset[0] + MAP_SLOT_POS_FIT[0], panel_offset[1] + MAP_SLOT_POS_FIT[1])


def part_display(mech: Mech) -> dict[MechLocation, PartDisplay]:
    """8 部位展示模型（D6）：数值直读 chassis.parts，上限 = max_hull 按模板比例拆分。"""
    result: dict[MechLocation, PartDisplay] = {}
    for location, part in mech.chassis.parts.items():
        template_armor, template_structure = _MEDIUM_TEMPLATE[location]
        cap = mech.max_hull * (template_armor + template_structure) / _TEMPLATE_TOTAL
        armor_cap = round(cap * template_armor / (template_armor + template_structure))
        result[location] = PartDisplay(
            armor=part.armor,
            structure=part.structure,
            armor_cap=max(1, armor_cap),
            structure_cap=max(1, round(cap) - max(1, armor_cap)),
            destroyed=part.destroyed,
        )
    return result


def weapon_lines(mech: Mech) -> list[str]:
    """武器列表行文本（D6）：名称 + 伤害 + 每击产热（静态列表，FR-2.3）。"""
    return [f"{w.name} D{w.damage} H{w.heat_per_shot:.0f}" for w in mech.weapons]


def draw_minimap_overlay(
    screen: pygame.Surface,
    *,
    origin: tuple[int, int],
    base: pygame.Surface,
    viewport_corners_world: list[tuple[float, float]],
    units: list[Unit],
    target: Unit | None,
    size: int = MINIMAP_SIZE_PX,
    sensor_states: Mapping[str, SensorState] | None = None,
    sensor_radius_tiles: float | None = None,
) -> None:
    """战术地图每帧叠加（D4/D5）：底图 blit → 视野框 polygon → 单位点 → 目标星标。

    底图只读（U6 回归钉）：所有动态元素直接画在 screen 上，不回写 base。
    2.28 传感器雷达（M6，纯感知层）：sensor_radius_tiles 提供时为存活玩家单位画
    雷达范围圈（半径按 minimap 尺度折算）；sensor_states 提供时存活敌点按三态
    过滤/变色——UNKNOWN（圈外）不画、RADAR 琥珀、VISIBLE 红（存量口径）。
    两参数缺省 None = 存量输出逐字节不变。"""
    ox, oy = origin
    screen.blit(base, (ox, oy))
    pygame.draw.rect(screen, _MINIMAP_BORDER, (ox, oy, size, size), 1)
    # 视野框：世界四角 → 缩略图 polygon（top=矩形，iso=四边形，统一代码路径）。
    corners = [world_to_minimap(x, y, size) for x, y in viewport_corners_world]
    if len(corners) == 4:
        pygame.draw.polygon(screen, _MINIMAP_VIEW, [(ox + px, oy + py) for px, py in corners], 1)
    # 2.28 雷达范围圈：存活玩家单位淡蓝圈（世界半径 → 缩略图像素半径折算）。
    if sensor_radius_tiles is not None:
        ring_radius = max(1, round(sensor_radius_tiles * TILE_SIZE_PX * size / MAP_SIZE_PX))
        for unit in units:
            if unit.alive and unit.faction == Faction.PLAYER:
                px, py = world_to_minimap(unit.x, unit.y, size)
                pygame.draw.circle(screen, _MINIMAP_SENSOR_RING, (ox + px, oy + py), ring_radius, 1)
    # 单位点：玩家绿/敌红/残骸灰 3×3 方点（钳内防越槽）；敌点三态过滤/变色（2.28）。
    for unit in units:
        px, py = world_to_minimap(unit.x, unit.y, size)
        if not unit.alive:
            color = _MINIMAP_WRECK
        elif unit.faction == Faction.PLAYER:
            color = _MINIMAP_PLAYER
        else:
            state = sensor_states.get(unit.id) if sensor_states is not None else None
            if state is SensorState.UNKNOWN:
                continue  # 圈外未知：敌点不显示（FR-B4）
            color = _MINIMAP_RADAR if state is SensorState.RADAR else _MINIMAP_ENEMY
        pygame.draw.rect(screen, color, (ox + px - 1, oy + py - 1, 3, 3))
    # 攻击目标金色星标（4 角星，D5）。
    if target is not None:
        px, py = world_to_minimap(target.x, target.y, size)
        cx, cy = ox + px, oy + py
        r, r_in = 5, 2
        pygame.draw.polygon(
            screen,
            _MINIMAP_TARGET,
            [
                (cx, cy - r),
                (cx + r_in, cy - r_in),
                (cx + r, cy),
                (cx + r_in, cy + r_in),
                (cx, cy + r),
                (cx - r_in, cy + r_in),
                (cx - r, cy),
                (cx - r_in, cy - r_in),
            ],
        )


def draw_info_window(
    screen: pygame.Surface,
    origin: tuple[int, int],
    mech: Mech,
    font: pygame.font.Font | None,
    size: int = MINIMAP_SIZE_PX,
    *,
    heat_value: float | None = None,
    heat_blink: bool = True,
) -> None:
    """信息窗口每帧重绘（D6/D7）：header（id+hull 条）→ 热量条（2.17）→ 8 部位人形图
    → 武器列表。

    heat_value：热量条显示值（renderer 经 AnimationClock lerp 200ms 平滑后传入；
    None → 直读 mech.heat.heat 存量口径）。heat_blink：shutdown 闪烁相位可见性
    （False = 本相位熄灭，只画底槽；renderer frame_loop(2, 250) 驱动，2Hz）。
    字体缺失降级：色块/条照画，文本跳过（D8，与 V3 面板口径一致）。"""
    ox, oy = origin
    pygame.draw.rect(screen, _INFO_BG, (ox, oy, size, size))
    pygame.draw.rect(screen, _INFO_BORDER, (ox, oy, size, size), 1)
    if font is not None:
        screen.blit(font.render(mech.id, True, _INFO_TEXT), (ox + 8, oy + 4))
    # hull 条（fit HealthBar 语义：18..197 → 180px 宽）。
    bar = pygame.Rect(ox + 14, oy + 26, 180, 6)
    pygame.draw.rect(screen, _PART_BG, bar)
    ratio = max(0.0, min(1.0, mech.hull_ratio))
    pygame.draw.rect(
        screen,
        (round(40 + 180 * ratio), round(60 + 120 * ratio), 60),
        (bar.x, bar.y, round(bar.w * ratio), bar.h),
    )
    # 热量条（2.17）：hull 条正下方几何条形，绿→红随热量比渐变；shutdown 闪烁熄灭
    # 相位只画底槽（frame_loop(2, 250) 相位由调用方折算成 heat_blink 传入）。
    heat_bar = pygame.Rect(ox + 14, oy + 34, _HEAT_BAR_SIZE[0], _HEAT_BAR_SIZE[1])
    pygame.draw.rect(screen, _HEAT_BAR_BG, heat_bar)
    if heat_blink:
        heat = mech.heat.heat if heat_value is None else max(0.0, heat_value)
        heat_ratio = max(0.0, min(1.0, heat / _MAX_HEAT))
        fill_w = round(heat_bar.w * heat_ratio)
        if fill_w > 0:
            pygame.draw.rect(
                screen,
                (
                    round(_HEAT_BAR_LOW[0] + (_HEAT_BAR_HIGH[0] - _HEAT_BAR_LOW[0]) * heat_ratio),
                    round(_HEAT_BAR_LOW[1] + (_HEAT_BAR_HIGH[1] - _HEAT_BAR_LOW[1]) * heat_ratio),
                    round(_HEAT_BAR_LOW[2] + (_HEAT_BAR_HIGH[2] - _HEAT_BAR_LOW[2]) * heat_ratio),
                ),
                (heat_bar.x, heat_bar.y, fill_w, heat_bar.h),
            )
    # 8 部位人形图：armor 左半条 / structure 右半条，自底向上按占比填充。
    displays = part_display(mech)
    area_x, area_y = ox + _PARTS_AREA[0], oy + _PARTS_AREA[1]
    for location, (rx, ry, rw, rh) in _PART_RECTS.items():
        display = displays[location]
        prect = pygame.Rect(area_x + rx, area_y + ry, rw, rh)
        pygame.draw.rect(screen, _PART_BG, prect)
        if display.destroyed:
            pygame.draw.rect(screen, _DESTROYED_COLOR, prect)
        else:
            half = max(1, rw // 2)
            armor_h = round(rh * max(0.0, min(1.0, display.armor / display.armor_cap)))
            structure_h = round(rh * max(0.0, min(1.0, display.structure / display.structure_cap)))
            pygame.draw.rect(screen, _ARMOR_COLOR, (prect.x, prect.bottom - armor_h, half, armor_h))
            pygame.draw.rect(
                screen, _STRUCTURE_COLOR, (prect.x + half, prect.bottom - structure_h, rw - half, structure_h)
            )
        pygame.draw.rect(screen, _INFO_BORDER, prect, 1)
        if font is not None and rw >= _PART_TEXT_MIN_W and rh >= _PART_TEXT_MIN_H:
            if display.destroyed:
                text = font.render("DOWN", True, _INFO_TEXT_DIM)
            else:
                text = font.render(f"{display.armor:.0f}/{display.structure:.0f}", True, _INFO_TEXT)
            screen.blit(text, text.get_rect(midbottom=(prect.centerx, prect.bottom - 2)))
    # 武器列表（静态逐行，FR-2.3 本波无滚动）。
    if font is not None:
        y = oy + _WEAPON_COL_Y
        for line in weapon_lines(mech)[:_WEAPON_MAX_LINES]:
            screen.blit(font.render(line, True, _INFO_TEXT), (ox + _WEAPON_COL_X, y))
            y += _WEAPON_LINE_STEP
