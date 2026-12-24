"""W9 批 A/B/C E2E 切片（W9_TEST_PLAN §4：E1-E5，真实用户路径模拟）。

dummy 驱动真实 create_game 战局（无头），输入经 pygame.event.post 走真实链路
（W7 切片同款）；W9 特性按 main.py 战役会话组合根先例开启——road_tiles 注入
（2.23）、sensor_radius_tiles（2.28）、fall_enabled（2.20）、loot rng 注入（2.19）。
简报场景（E4）手动构造 briefing 态（_open_briefing），不走 --demo 跳过口径。
截图存 docs/assets/uat_w9/（e1_*/e2_*/e3_*/e4_*；E5 存读回归无截图要求）。

投影口径（W9 收官，W7 iso 先例）：E2/E3 后半/E4 表现三测/E5 切 isometric——
M2 里程碑斜投影管线下的 W9 特性渲染覆盖；世界坐标→屏幕位一律经
renderer.world_to_screen 推导（勿硬编码像素）。iso cam(0,0) 视界为世界东半带
（x≈500-780@交战行），构局 tile 东移入镜；E1 交互串测/E4 简报保持 top（框选/
键位/三区块语义与投影无关，存量口径）。

- E1 批 A 交互串测：框选→右键散开→Ctrl+1 编队→暂停批量指令→恢复逐帧执行
  （FR-A6/A7/A8 程序断言）；
- E2 批 A 视觉串测：水域 4 帧 250ms/热量条 200ms lerp+shutdown 闪烁/弹着标记
  200ms 淡出/道路 120px/s（计时程序断言）；
- E3 批 B 战术串测：森林命中 ×0.8 十采样/战利品 20 采样 6±2/crater 后光照重算/
  雷达三态 + HUD 敌点过滤；
- E4 批 C 表现串测：16 朝向+相邻桶回退/Fall ≥1s→残骸+火焰/载具 8 向+炮塔独立/
  简报三区块确认进战斗/C-Bills 三处一致+战役链三连；
- E5 全特性存读回归：全开启战局快存快读（inventory/编队/高程破坏/Fall 残骸终态/
  雷达）+ 旧档缺键默认值加载不炸（FR-D3）。
"""

from __future__ import annotations

import math
import random
from collections.abc import Callable, Iterator
from pathlib import Path

import pygame
import pytest
from test_v3_ui_panel_slice import make_panel_pack

import pymc2.main as main_module
from pymc2.domain.entities.mech import (
    FALL_DURATION_S,
    HEADING_STEPS,
    MAP_TILES,
    TILE_SIZE_PX,
    Faction,
    FireMode,
    Mech,
    Weapon,
    WeaponType,
    heading_bucket,
)
from pymc2.domain.entities.turret import Turret
from pymc2.domain.entities.vehicle import VEHICLE_HEADING_STEPS, Vehicle
from pymc2.domain.save_game import SaveGame, build_save, restore_battle
from pymc2.domain.scripting.objective import Objective, ObjectiveSet, ObjectiveType
from pymc2.domain.terrain_rules import (
    FOREST_COVER_MULTIPLIER,
    default_road_tiles,
    water_tiles_from_grid,
)
from pymc2.infrastructure.mesh_render import nearest_heading_frame
from pymc2.infrastructure.mission_pak import MissionTerrain, TerrainGrid, TerrainTile
from pymc2.presentation.briefing import build_briefing_data
from pymc2.presentation.particles import FADE_MARKER_LIFE_S
from pymc2.presentation.renderer import (
    _WRECK_COLOR,
    MINIMAP_SIZE_PX,
    SHUTDOWN_BLINK_INTERVAL_MS,
    WATER_FRAME_COUNT,
    WATER_FRAME_INTERVAL_MS,
    WINDOW_HEIGHT_PX,
    WINDOW_WIDTH_PX,
    currency_slot_text,
    vehicle_body_polygon,
)
from pymc2.presentation.tactical_hud import (
    _MINIMAP_ENEMY,
    _MINIMAP_RADAR,
    map_origin_with_panel,
    world_to_minimap,
)
from pymc2.services.battle_service import BattleService, create_m2_battle, create_m3_battle
from pymc2.services.campaign_state import C_BILLS, PLAYER_PPC, CampaignState, make_roster_mech, start_campaign
from pymc2.services.loot_service import LOOT_DROP_CHANCE, LootService, collect_loot
from pymc2.services.mission_chain import MISSION_CHAIN, MissionChain
from pymc2.services.save_service import SaveService
from pymc2.services.sensor_service import DEFAULT_SENSOR_RADIUS_TILES, SensorState, detect

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "docs" / "assets" / "uat_w9"
FRAME_DT = 1 / 60
SCREEN_CENTER = (WINDOW_WIDTH_PX // 2, WINDOW_HEIGHT_PX // 2)
# briefing 区块配色（与 presentation/briefing.py 一致；私有常量不 import，集成 I4 先例）
_BRIEFING_BG = (16, 20, 26)
_BRIEFING_BORDER = (110, 118, 128)
# 水域探针 tile：iso cam(0,0) 视界内水域带（行 5-7 注入）取 (20,6)——屏幕位
# 经 renderer.world_to_screen(tile 中心) 推导（W7 先例，勿硬编码像素）。
_WATER_PROBE_TILE = (20, 6)
# 无面板回退槽位（D8）：战局地图屏幕左下角。
# W6 面板模式口径（用户返工勘漏：面板包 → 官方 buttonlayout 槽位 HUD，截图反映
# 真实会话 UI；回退原点常量仅供面板缺位断言参考）。
_MINIMAP_ORIGIN = (8, WINDOW_HEIGHT_PX - MINIMAP_SIZE_PX - 8)


def _minimap_origin(game: main_module.Game) -> tuple[int, int]:
    """面板模式 minimap 槽位原点（W6 map_origin_with_panel 先例；无面板回退兜底）。"""
    if game.renderer._panel is not None:  # noqa: SLF001 - 测试观察组合根装配结果
        return map_origin_with_panel(game.renderer._panel_offset)
    return _MINIMAP_ORIGIN


class StaticRng:
    """恒命中随机源（W6 切片同款）：random() 恒 0.0、uniform 恒中点，交战确定。"""

    def __init__(self) -> None:
        self._index = 0

    def random(self) -> float:
        self._index += 1
        return 0.0

    def uniform(self, a: float, b: float) -> float:
        return (a + b) / 2


class _FixedRng:
    """固定值随机源：random() 恒 value（单发判定/战利品采样确定性注入）。"""

    def __init__(self, value: float) -> None:
        self.value = value

    def random(self) -> float:
        return self.value

    def uniform(self, a: float, b: float) -> float:
        return (a + b) / 2


class _MissRng(random.Random):
    """定向失弹 rng（集成 I8 先例）：random() 恒 1.0 必失、uniform 恒中点。

    继承 random.Random——getstate/setstate 天然可用（E5 存读往返）。"""

    def random(self) -> float:
        return 1.0

    def uniform(self, a: float, b: float) -> float:
        return (a + b) / 2


@pytest.fixture()
def screen() -> Iterator[pygame.Surface]:
    pygame.init()
    try:
        yield pygame.display.set_mode(SCREEN_SIZE)
    finally:
        pygame.quit()


def save_screenshot(surface: pygame.Surface, name: str) -> Path:
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    path = SCREENSHOT_DIR / name
    pygame.image.save(surface, str(path))
    assert path.stat().st_size > 0
    return path


def _tile_center(tile: tuple[int, int]) -> tuple[float, float]:
    return (tile[0] * TILE_SIZE_PX + TILE_SIZE_PX / 2, tile[1] * TILE_SIZE_PX + TILE_SIZE_PX / 2)


def _center_mouse() -> None:
    """dummy 真实鼠标位回屏中（(0,0) 落边缘带会推镜头）。"""
    pygame.mouse.set_pos(SCREEN_CENTER)


def _post_key(key: int, mod: int = 0) -> None:
    pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=key, mod=mod))


def _post_mouse_down(x: int, y: int, button: int) -> None:
    pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=(x, y), button=button))


def _post_mouse_up(x: int, y: int, button: int) -> None:
    pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONUP, pos=(x, y), button=button))


def _post_motion(x: int, y: int) -> None:
    pygame.event.post(pygame.event.Event(pygame.MOUSEMOTION, pos=(x, y)))


def _box_select(game: main_module.Game, start: tuple[int, int], end: tuple[int, int]) -> None:
    """真实用户框选路径：左键按下 → 拖拽 → 松开（W7 e5 同款事件序列）。"""
    _post_mouse_down(start[0], start[1], 1)
    main_module.run_frame(game, FRAME_DT)
    _post_motion(end[0], end[1])
    main_module.run_frame(game, FRAME_DT)
    _post_mouse_up(end[0], end[1], 1)
    main_module.run_frame(game, FRAME_DT)


def _click(game: main_module.Game, x: int, y: int, button: int) -> None:
    _post_mouse_down(x, y, button)
    _post_mouse_up(x, y, button)
    main_module.run_frame(game, FRAME_DT)


def _right_click(game: main_module.Game, x: int, y: int) -> None:
    _click(game, x, y, 3)


def run_until(
    game: main_module.Game,
    predicate: Callable[[], bool],
    *,
    max_frames: int = 900,
) -> bool:
    """逐帧推进直至谓词满足（超帧返回 False——断言交由调用方表述）。"""
    for _ in range(max_frames):
        main_module.run_frame(game, FRAME_DT)
        if predicate():
            return True
    return predicate()


def _session_battle(rng: object) -> tuple[BattleService, CampaignState]:
    """组合根战役会话战局（main.main 先例）：三名册机甲 + 首关敌方编制。

    名册 3 台（px-01/02/03）满足散开下限（SPREAD_MIN_UNITS=3）；道路十字
    default_road_tiles() 注入（2.23 组合根口径）；全员 HOLD（交互串测静默）。"""
    state = start_campaign()
    state.roster.append(make_roster_mech("px-03", PLAYER_PPC, "player-third"))
    battle = MissionChain().start_mission(state, rng=rng)  # type: ignore[arg-type]
    battle.road_tiles = default_road_tiles()
    for mech in battle.mechs.values():
        mech.fire_mode = FireMode.HOLD
    return battle, state


# ---------------------------------------------------------------- E1 批 A 交互串测


def test_e1_batch_a_interaction_chain(screen: pygame.Surface, tmp_path: Path) -> None:
    """E1：框选→右键散开→Ctrl+1 编队→空格暂停批量指令→恢复逐帧执行。

    FR-A6 散开 3×3 间距 ≥2 tile / FR-A7 编队创建召回且 Ctrl 态不清框选 /
    FR-A8 暂停 tick 冻结 + ≥3 条缓冲 + 恢复保序出队。"""
    battle, _state = _session_battle(StaticRng())
    game = main_module.create_game(screen, service=battle, asset_pack=make_panel_pack(tmp_path))
    _center_mouse()
    main_module.run_frame(game, FRAME_DT)

    # 真实框选：矩形 (190,310)-(350,360) 覆盖三台玩家机甲出生点
    _box_select(game, (190, 310), (350, 360))
    assert game.service.selected_ids == ["px-01", "px-02", "px-03"]
    assert save_screenshot(game.screen, "e1_1_box_selected.png").exists()

    # 右键移动 → ≥3 单位散开：最近优先中心格 + 两两间距 ≥2 tile（FR-A6 DOD）
    _right_click(game, 528, 336)  # tile (16,10) 中心
    targets: dict[str, tuple[float, float]] = {}
    for uid in ("px-01", "px-02", "px-03"):
        mech = game.service.get(uid)
        assert mech is not None and mech.move_target is not None
        targets[uid] = mech.move_target
    assert targets["px-03"] == _tile_center((16, 10))  # 距目标最近者得中心格
    points = list(targets.values())
    for first in range(len(points)):
        for second in range(first + 1, len(points)):
            dist = math.hypot(points[first][0] - points[second][0], points[first][1] - points[second][1])
            assert dist >= 2 * TILE_SIZE_PX  # 3×3 格距 2 tile（DOD）
    assert _tile_center((18, 10)) not in points  # 敌占 tile 占位校验跳过
    assert save_screenshot(game.screen, "e1_2_spread_orders.png").exists()

    # Ctrl+1 创建编队：存选中集且 Ctrl 态不清框选（FR-A7 DOD）
    _post_key(pygame.K_1, mod=pygame.KMOD_CTRL)
    main_module.run_frame(game, FRAME_DT)
    assert game.formations[1] == ["px-01", "px-02", "px-03"]
    assert game.service.selected_ids == ["px-01", "px-02", "px-03"]
    # 空地拖选清空选择 → 裸数字 1 召回全选（FR-A7）
    _box_select(game, (600, 500), (620, 520))
    assert game.service.selected_ids == []
    _post_key(pygame.K_1)
    main_module.run_frame(game, FRAME_DT)
    assert game.service.selected_ids == ["px-01", "px-02", "px-03"]
    assert save_screenshot(game.screen, "e1_3_formation_recall.png").exists()

    # 空格暂停：tick 冻结（位置快照 5 帧不变，FR-A8 DOD）
    _post_key(pygame.K_SPACE)
    main_module.run_frame(game, FRAME_DT)
    assert game.paused is True
    frozen = {uid: (mech.x, mech.y) for uid, mech in game.service.mechs.items()}
    for _ in range(5):
        main_module.run_frame(game, FRAME_DT)
    assert {uid: (mech.x, mech.y) for uid, mech in game.service.mechs.items()} == frozen

    # 暂停期 3 条批量移动指令 → 全部入缓冲不下发（FR-A8 DOD ≥3 条）
    buffered_targets = [(400, 336), (464, 400), (528, 464)]
    for x, y in buffered_targets:
        _right_click(game, x, y)
    assert len(game.command_buffer) == 3
    assert all(order.unit_ids == ("px-01", "px-02", "px-03") for order in game.command_buffer)
    assert save_screenshot(game.screen, "e1_4_pause_buffer.png").exists()

    # 恢复：逐帧出队（每帧 1 条保序），tick 解冻继续推进（FR-A8 DOD）
    buffered_snapshot = list(game.command_buffer)
    _post_key(pygame.K_SPACE)
    main_module.run_frame(game, FRAME_DT)
    assert game.paused is False
    assert len(game.command_buffer) == 2  # 首帧只出队 1 条
    main_module.run_frame(game, FRAME_DT)
    main_module.run_frame(game, FRAME_DT)
    assert game.command_buffer == []
    player_moves = [
        order
        for order in game.dispatcher.order_log
        if order.origin is main_module.OrderOrigin.PLAYER and order.order_type is main_module.OrderType.MOVE_TO_POINT
    ]
    assert player_moves[-3:] == buffered_snapshot  # 保序：先缓冲先执行
    assert any((mech.x, mech.y) != frozen[uid] for uid, mech in game.service.mechs.items())
    assert save_screenshot(game.screen, "e1_5_resume_drain.png").exists()


# ---------------------------------------------------------------- E2 批 A 视觉串测


def test_e2_batch_a_visual_water_heat_marker_road(screen: pygame.Surface, tmp_path: Path) -> None:
    """E2（isometric）：水域 4 帧 250ms 切换/热量条 200ms lerp + shutdown 闪烁/
    弹着标记 200ms 淡出/道路 120px/s 计时程序断言（FR-A1-A4）。

    iso 口径：cam(0,0) 视界为世界东半带——水域注入带移至行 5-7（行 0-2 在北画外）、
    px-01 平移至 tile (22,10)；探针/点击屏幕位一律 world_to_screen 推导。"""
    service = create_m2_battle(rng=_MissRng(1))
    for mech in service.mechs.values():
        mech.fire_mode = FireMode.HOLD
    service.road_tiles = default_road_tiles()  # 2.23 组合根注入
    px01_setup = service.get("px-01")
    assert px01_setup is not None
    px01_setup.x, px01_setup.y = _tile_center((22, 10))  # 道路行 10；iso 视界内（出生 tile 在画外）
    # 合成 pak 地形：行 5-7 水域旗标（2.12 渲染消费；iso cam(0,0) 视界覆盖北带）
    tiles = tuple(
        tuple(TerrainTile(elevation=0.0, texture_id=None, terrain_type=None, water=5 <= row < 8) for _ in range(40))
        for row in range(40)
    )
    water_terrain = MissionTerrain(terrain=TerrainGrid(vertices_per_side=41, tiles=tiles), objects=())
    renderer = main_module.Renderer(
        screen,
        asset_pack=make_panel_pack(tmp_path),
        mission_terrain=water_terrain,
        elevation=service.elevation,
        projection="isometric",
    )
    game = main_module.Game(screen=screen, service=service, renderer=renderer)
    main_module._bind_combat_hook(game)  # create_game 同款接线（impact 事件 → 特效层）
    game.renderer.set_particle_layer(game.fx)
    game.service.terrain_changed_hook = game.renderer.rebuild_terrain
    _center_mouse()

    # --- 水域（FR-A4；W9 D1 断言升格）：4 帧 250ms 循环；波峰波谷亮度差 ≥30 ---
    # （单点像素可能恰逢正弦波节 → 差异幅度按探针区域最大通道差计量）
    assert WATER_FRAME_COUNT == 4 and WATER_FRAME_INTERVAL_MS == 250
    assert game.renderer.water_frame_index() == 0
    probe_x, probe_y = game.renderer.world_to_screen(*_tile_center(_WATER_PROBE_TILE), game.camera.x, game.camera.y)
    game.renderer.render(game.service, 0.0, 0.0)
    # 波纹空间周期经透视放大 → 探针区域覆盖整个周期（波峰波谷必入样）
    frame0_pixels = [
        game.screen.get_at((x, y))[:3]
        for x in range(probe_x - 48, probe_x + 48, 2)
        for y in range(probe_y - 32, probe_y + 32, 2)
    ]
    game.renderer.advance_animation(WATER_FRAME_INTERVAL_MS)
    game.renderer.advance_animation(WATER_FRAME_INTERVAL_MS)
    assert game.renderer.water_frame_index() == 2
    game.renderer.render(game.service, 0.0, 0.0)
    frame2_pixels = [
        game.screen.get_at((x, y))[:3]
        for x in range(probe_x - 48, probe_x + 48, 2)
        for y in range(probe_y - 32, probe_y + 32, 2)
    ]
    peak_diff = max(
        max(abs(a - b) for a, b in zip(pixel0, pixel2, strict=True))
        for pixel0, pixel2 in zip(frame0_pixels, frame2_pixels, strict=True)
    )
    assert peak_diff >= 30  # 帧间差异幅度阈值（D1：波纹肉眼可辨，非字节差存在即可）
    game.renderer.advance_animation(WATER_FRAME_INTERVAL_MS * 2)  # 累计 1000ms → 回卷
    assert game.renderer.water_frame_index() == 0  # 4 帧循环闭合
    assert save_screenshot(game.screen, "e2_1_water_frames.png").exists()

    # --- 道路加速（FR-A3）：道路 tile ×1.25 基线（R10-③ 官方直源 49→61.25）；无道路对照 49 ---
    select_x, select_y = game.renderer.world_to_screen(px01_setup.x, px01_setup.y, game.camera.x, game.camera.y)
    _click(game, select_x, select_y, 1)  # 单选 px-01（tile (22,10) 投影位）
    assert game.service.selected_ids == ["px-01"]
    px01 = game.service.get("px-01")
    assert px01 is not None
    order_x, order_y = game.renderer.world_to_screen(*_tile_center((17, 10)), game.camera.x, game.camera.y)
    _right_click(game, order_x, order_y)  # tile (17,10)：沿途恒在道路行，无阻挡
    x_after_order = px01.x  # 派发帧已含首段位移（事件处理后同帧 tick）
    main_module.run_frame(game, 0.1)
    assert px01.x - x_after_order == pytest.approx(-6.125)  # 本帧 61.25 px/s 西行（DOD 49×1.25）
    baseline = BattleService()
    baseline.add_mech(Mech("px-01", Faction.PLAYER, 208.0, 336.0, weapon=Weapon("ppc", 25, 420.0, 2.0)))
    assert baseline.move_mech("px-01", 80.0, 336.0)
    baseline.tick(0.1)
    base_mech = baseline.get("px-01")
    assert base_mech is not None
    assert base_mech.x == pytest.approx(208.0 - 49.0 * 0.1)  # 无道路对照 49 px/s
    assert save_screenshot(game.screen, "e2_2_road_speed.png").exists()

    # --- 热量条（FR-A2）：显示值 lerp 200ms 线性收敛不超调 ---
    game.renderer.advance_animation(100.0)
    assert game.renderer.heat_shown("px-01", 80.0) == pytest.approx(40.0)  # 半程
    game.renderer.advance_animation(100.0)
    assert game.renderer.heat_shown("px-01", 80.0) == pytest.approx(80.0)  # 200ms 收敛
    game.renderer.advance_animation(100.0)
    assert game.renderer.heat_shown("px-01", 80.0) == pytest.approx(80.0)  # 到值不超调
    # shutdown 闪烁 ≥2Hz：250ms 相位翻转（2 帧 500ms 一周期）
    assert px01.heat.heat == pytest.approx(0.0)
    px01.heat.add_heat(100.0)  # 触顶 → 强制关机
    assert px01.heat.shutdown_active
    blink0 = game.renderer.shutdown_blink_on()
    game.renderer.advance_animation(SHUTDOWN_BLINK_INTERVAL_MS)
    blink1 = game.renderer.shutdown_blink_on()
    game.renderer.advance_animation(SHUTDOWN_BLINK_INTERVAL_MS)
    assert blink0 != blink1 and game.renderer.shutdown_blink_on() == blink0  # 2Hz 翻转
    main_module.run_frame(game, FRAME_DT)
    assert save_screenshot(game.screen, "e2_3_heat_lerp.png").exists()

    # --- 弹着标记（FR-A1）：未命中弹丸落点贴地标记 200ms 淡出移除 ---
    assert FADE_MARKER_LIFE_S == 0.2
    px02 = service.get("px-02")
    assert px02 is not None
    px02.fire_mode = FireMode.FREE  # 手动击发：HOLD 咽喉拒射（发后即回收静默）
    assert service.fire_at("px-02", "ex-01") is True  # _MissRng 必失
    px02.fire_mode = FireMode.HOLD
    assert run_until(game, lambda: not service.projectiles, max_frames=120)
    ex01 = service.get("ex-01")
    assert ex01 is not None
    # 失弹散布 = 目标 + (cosπ, sinπ)×28px（集成 I8 口径）→ 屏幕位 world_to_screen 推导
    marker_x, marker_y = game.renderer.world_to_screen(ex01.x - 28.0, ex01.y, game.camera.x, game.camera.y)
    assert game.fx.pool.count_kind("fade_marker") == 1
    # 命中区域字节快照（标记 11×11 邻域，含并存尘土）——淡出前后像素差可辨
    marker_box = pygame.Rect(marker_x - 6, marker_y - 6, 14, 14)
    before_fade = pygame.image.tobytes(screen.subsurface(marker_box), "RGB")
    assert save_screenshot(game.screen, "e2_4_impact_marker.png").exists()
    for _ in range(13):  # 0.2s + 1 帧 → 标记淡出移除
        main_module.run_frame(game, FRAME_DT)
    assert game.fx.pool.count_kind("fade_marker") == 0
    for _ in range(8):  # 尘土寿命 0.3s 收尾 → 区域回到路面基线
        main_module.run_frame(game, FRAME_DT)
    after_fade = pygame.image.tobytes(screen.subsurface(marker_box), "RGB")
    assert before_fade != after_fade  # 弹着标记 200ms 淡出（FR-A1 像素差）


# ---------------------------------------------------------------- E3 批 B 战术串测


def _loot_roster(service: BattleService, count: int) -> None:
    """满编敌方名册（逐台双挂载武器——底盘可配武器表 = mlaser/ppc，U17 同款）。"""
    for index in range(count):
        mech = Mech(
            f"ex-{index:02d}", Faction.ENEMY, 100.0 + index * 40.0, 320.0, weapon=Weapon("mlaser", 15, 360.0, 2.5)
        )
        mech.chassis.mount_weapon(Weapon("ppc", 25, 420.0, 2.0))
        service.add_mech(mech)


def test_e3_forest_cover_and_loot_sampling(screen: pygame.Surface, tmp_path: Path) -> None:
    """E3 前半：森林 tile 命中 ×0.8（10 采样）+ 战利品 20 采样 6±2（注入 RNG）。"""
    # --- 森林遮挡（FR-B1）：命中率 -20%（10 采样对照）；LOS/移动不变 ---
    assert FOREST_COVER_MULTIPLIER == 0.8
    samples = [round(0.05 + 0.1 * index, 2) for index in range(10)]  # 0.05..0.95 十采样
    forest_tiles = frozenset({(7, 10), (8, 10), (7, 8)})

    def shoot_samples(forest: frozenset[tuple[int, int]]) -> int:
        trial = BattleService(rng=StaticRng(), forest_tiles=forest)
        # 0 距离贴脸基准（U20 同款：probability 恒 1.0，采样只验证 cover 系数）；
        # 冷却 0：十连发采样不受 CD 限流（产热 10×5=50 < 精度惩罚阈值 80）。
        trial.add_mech(Mech("px-01", Faction.PLAYER, 0.0, 0.0, weapon=Weapon("ppc", 25, 420.0, 0.0)))
        trial.add_mech(Mech("ex-01", Faction.ENEMY, 0.0, 0.0, weapon=Weapon("mlaser", 15, 360.0, 2.5)))
        for value in samples:
            trial._rng = _FixedRng(value)  # 逐发注入采样值（fire_at 咽喉确定性）
            assert trial.fire_at("px-01", "ex-01") is True
        return sum(1 for projectile in trial.projectiles if projectile.will_hit)

    assert shoot_samples(frozenset()) == 10  # 空集对照：贴脸基准 100%
    assert shoot_samples(frozenset({(0, 0)})) == 8  # 目标 tile (0,0) ∈ 森林集 → ×0.8（DOD -20%）
    battle = BattleService(rng=StaticRng(), forest_tiles=forest_tiles)
    battle.add_mech(Mech("px-01", Faction.PLAYER, *_tile_center((6, 10)), weapon=Weapon("ppc", 25, 420.0, 2.0)))
    battle.add_mech(Mech("ex-01", Faction.ENEMY, *_tile_center((7, 10)), weapon=Weapon("mlaser", 15, 360.0, 2.5)))
    assert battle.elevation.has_line_of_sight((6, 10), (7, 10)) is True  # LOS 不变
    assert battle.move_mech("px-01", *_tile_center((7, 8))) is True  # 森林 tile 不阻挡移动
    panel_pack = make_panel_pack(tmp_path)  # 单测内复用同一 pack（make_panel_pack 非幂等）
    # W9 目检返工（缺陷 1）：森林 tile 程序化树丛视觉——判定源 = battle.forest_tiles
    # （组合根 set_forest_tiles 注入先例）；tile (7,8) 面元冠层深绿像素可辨（截图留痕）。
    forest_renderer = main_module.Renderer(screen, asset_pack=panel_pack)
    forest_renderer.set_forest_tiles(battle.forest_tiles)
    forest_renderer.render(battle, 0.0, 0.0)
    probe = pygame.Rect(7 * TILE_SIZE_PX, 8 * TILE_SIZE_PX, TILE_SIZE_PX, TILE_SIZE_PX)  # tile (7,8)：无单位占位
    canopy = [
        screen.get_at((probe.x + x, probe.y + y))[:3]
        for x in range(0, TILE_SIZE_PX, 2)
        for y in range(0, TILE_SIZE_PX, 2)
    ]
    assert any(sum(c) < 150 and c[1] > c[0] and c[1] > c[2] for c in canopy)  # 深绿圆冠可辨（非纯草地）
    forest_bytes = pygame.image.tobytes(screen.subsurface(probe), "RGB")
    assert save_screenshot(screen, "e3_1_forest_cover.png").exists()
    plain = main_module.Renderer(screen, asset_pack=panel_pack)  # 无森林对照：同面元字节差可辨
    plain.render(battle, 0.0, 0.0)
    assert pygame.image.tobytes(screen.subsurface(probe), "RGB") != forest_bytes

    # --- 战利品（FR-B2）：20 次击毁采样 6±2（注入 RNG，确定性可复现）---
    assert LOOT_DROP_CHANCE == 0.3

    def loot_run(seed: int) -> list[str]:
        run_service = BattleService(rng=random.Random(seed))
        _loot_roster(run_service, 20)
        for unit in run_service.mechs.values():
            unit.take_damage(10_000)  # 全员击毁
        state = CampaignState(campaign_id="e3-loot")
        return LootService(random.Random(seed)).collect(state, run_service)

    collected = loot_run(2026)
    assert 4 <= len(collected) <= 8  # DOD 6±2（30% × 20）
    assert set(collected) <= {"mlaser", "ppc"}  # 白名单：底盘挂载武器池
    state = CampaignState(campaign_id="e3-loot")
    state.inventory = list(collected)
    assert state.inventory == collected  # 库存入战役序列化
    assert loot_run(2026) == collected  # 同 seed 确定性复现
    main_module.Renderer(screen, asset_pack=panel_pack).render(_wreck_field(), 0.0, 0.0)
    assert save_screenshot(screen, "e3_2_loot_wrecks.png").exists()


def _wreck_field() -> BattleService:
    """20 台击毁残骸战局（e3_2 截图证据：战利品采样战场终态）。"""
    wreck_service = BattleService(rng=random.Random(2026))
    _loot_roster(wreck_service, 20)
    for unit in wreck_service.mechs.values():
        unit.take_damage(10_000)
    return wreck_service


def test_e3_crater_rebuild_and_radar_three_states(screen: pygame.Surface, tmp_path: Path) -> None:
    """E3 后半（isometric）：crater 后地形/光照重算（1 帧内回调）+ 雷达三态与
    HUD 敌点过滤。构局 tile 东移 +8（iso cam(0,0) 视界；相对几何不变）。"""
    # --- 地形破坏（FR-B3）：MISSILE 弹着 crater → 重算回调 → 渲染重烘焙（含光照）---
    grid_rows = [[2] * MAP_TILES for _ in range(MAP_TILES)]  # 均匀台地（terrace 可见）
    battle = BattleService(rng=_MissRng(1), elevation=main_module.MutableElevationGrid(grid_rows))
    battle.add_mech(
        Mech(
            "px-01",
            Faction.PLAYER,
            *_tile_center((18, 10)),
            weapon=Weapon("lrm", 10, 400.0, 0.0, wtype=WeaponType.MISSILE),
        )
    )
    battle.add_mech(Mech("ex-01", Faction.ENEMY, *_tile_center((21, 12)), weapon=Weapon("mlaser", 15, 360.0, 2.5)))
    for mech in battle.mechs.values():
        mech.fire_mode = FireMode.HOLD
    panel_pack = make_panel_pack(tmp_path)  # 单测内复用同一 pack（make_panel_pack 非幂等）
    game = main_module.create_game(screen, service=battle, asset_pack=panel_pack, projection="isometric")
    _center_mouse()
    main_module.run_frame(game, FRAME_DT)
    calls: list[object] = []
    inner_rebuild = game.renderer.rebuild_terrain

    def _counting_hook(grid: object) -> None:
        calls.append(grid)
        inner_rebuild(grid)  # type: ignore[arg-type]

    battle.terrain_changed_hook = _counting_hook
    terrain_before = game.renderer._terrain
    tint_before = game.renderer._vertex_tint
    px01 = battle.get("px-01")
    assert px01 is not None
    px01.fire_mode = FireMode.FREE  # 手动击发：HOLD 咽喉拒射（发后即回收静默）
    assert battle.fire_at("px-01", "ex-01") is True  # _MissRng 必失 → 弹着 crater
    px01.fire_mode = FireMode.HOLD
    assert run_until(game, lambda: not battle.projectiles, max_frames=120)
    main_module.run_frame(game, FRAME_DT)  # tick 尾 flush 重算回调
    assert len(calls) == 1  # 同 tile 三发齐射去重 → 单次回调（1 帧内触发）
    assert battle.elevation.elevation_at((20, 12)) == 1  # 弹着 tile (20,12) -1 级
    assert game.renderer._terrain is not terrain_before  # 地形重烘焙
    assert game.renderer._vertex_tint is not tint_before  # 光照提亮图重算
    assert save_screenshot(game.screen, "e3_3_crater_relight.png").exists()

    # --- 传感器雷达（FR-B4）：三态判定 + minimap 敌点过滤/变色 ---
    assert DEFAULT_SENSOR_RADIUS_TILES == 5.0
    radar_rows = [[0] * MAP_TILES for _ in range(MAP_TILES)]
    radar_rows[10][19] = 3  # 视线墙（集成 U31 同款遮挡构型）
    radar_rows[10][20] = 3
    radar = BattleService(rng=StaticRng(), elevation=main_module.ElevationGrid(radar_rows))
    radar.add_mech(Mech("px-01", Faction.PLAYER, *_tile_center((18, 10)), weapon=Weapon("ppc", 25, 420.0, 2.0)))
    radar.add_mech(Mech("ex-01", Faction.ENEMY, *_tile_center((21, 12)), weapon=Weapon("mlaser", 15, 360.0, 2.5)))
    radar.add_mech(Mech("ex-02", Faction.ENEMY, *_tile_center((21, 10)), weapon=Weapon("mlaser", 15, 360.0, 2.5)))
    radar.add_mech(Mech("ex-03", Faction.ENEMY, *_tile_center((30, 10)), weapon=Weapon("mlaser", 15, 360.0, 2.5)))
    assert detect(radar) == {
        "ex-01": SensorState.VISIBLE,  # 圈内 LOS 通（对角途经 tile 无遮挡）
        "ex-02": SensorState.RADAR,  # 圈内 LOS 被墙挡
        "ex-03": SensorState.UNKNOWN,  # 12 tile > 5 圈外
    }
    radar_game = main_module.create_game(screen, service=radar, asset_pack=panel_pack, projection="isometric")
    radar_game.renderer.sensor_radius_tiles = DEFAULT_SENSOR_RADIUS_TILES  # 组合根先例开启
    main_module.run_frame(radar_game, FRAME_DT)
    origin = _minimap_origin(radar_game)
    for uid, expected in (("ex-01", _MINIMAP_ENEMY), ("ex-02", _MINIMAP_RADAR)):
        unit = radar.get(uid)
        assert unit is not None
        dot_x, dot_y = world_to_minimap(unit.x, unit.y)
        pixel = screen.get_at((origin[0] + dot_x, origin[1] + dot_y))[:3]
        assert pixel == expected  # 可视红 / 雷达琥珀
    far = radar.get("ex-03")
    assert far is not None
    far_x, far_y = world_to_minimap(far.x, far.y)
    hidden = screen.get_at((origin[0] + far_x, origin[1] + far_y))[:3]
    assert hidden != _MINIMAP_ENEMY and hidden != _MINIMAP_RADAR  # 圈外未知：敌点不显示
    assert save_screenshot(screen, "e3_4_radar_states.png").exists()


# ---------------------------------------------------------------- E4 批 C 表现串测


def test_e4_heading_sixteen_buckets_and_fallback(screen: pygame.Surface, tmp_path: Path) -> None:
    """E4-1（isometric）：16 朝向 360° 均匀分布 + 相邻桶回退 + 战斗层转向接线（FR-C1）。"""
    assert HEADING_STEPS == 16
    buckets = set()
    for deg in range(0, 360, 22):  # 22.5° 扇区采样 → 16 桶全覆盖
        rad = math.radians(deg)
        buckets.add(heading_bucket(math.sin(rad), -math.cos(rad)))
    assert buckets == set(range(16))  # 均匀无跳帧
    frames = tuple(pygame.Surface((1, 1)) for _ in range(8))  # 部分帧集（资产缺桶防御路径）
    assert nearest_heading_frame(frames, 0) is frames[0]  # 精确桶直取
    assert nearest_heading_frame(frames, 8) is frames[7]  # 环形左邻回退
    assert nearest_heading_frame(frames, 15) is frames[0]  # 右邻回绕 0
    # 战斗层接线：静止锁定目标 → 16 桶朝向量化（tile 东移 +7：iso 视界入镜）
    battle = BattleService(rng=StaticRng())
    battle.add_mech(Mech("px-01", Faction.PLAYER, *_tile_center((16, 9)), weapon=Weapon("ppc", 25, 420.0, 2.0)))
    battle.add_mech(Mech("ex-01", Faction.ENEMY, *_tile_center((23, 9)), weapon=Weapon("mlaser", 15, 360.0, 2.5)))
    px01 = battle.get("px-01")
    assert px01 is not None
    px01.attack_target_id = "ex-01"
    battle.tick(0.05)
    assert px01.heading == heading_bucket(224.0, 0.0) == 4  # 东向桶（16 桶）
    game = main_module.create_game(screen, service=battle, asset_pack=make_panel_pack(tmp_path), projection="isometric")
    _center_mouse()
    main_module.run_frame(game, FRAME_DT)
    assert save_screenshot(game.screen, "e4_1_heading16.png").exists()


def test_e4_fall_animation_then_wreck_flame(screen: pygame.Surface, tmp_path: Path) -> None:
    """E4-2（isometric）：击毁 → Fall 倒地 ≥1s → 残骸+火焰链路（FR-C2，
    fall_enabled 注入开启）。机体像素位 world_to_screen 推导（W7 先例）。"""
    assert FALL_DURATION_S == 1.0  # DOD ≥1s
    battle = create_m3_battle(rng=StaticRng())
    game = main_module.create_game(screen, service=battle, asset_pack=make_panel_pack(tmp_path), projection="isometric")
    game.renderer.fall_enabled = True  # 2.20 注入式激活（组合根先例）
    _center_mouse()
    assert battle.fire_at("px-01", "ex-01") is True  # 击发在前（FREE 缺省；防 CD 占用）
    for mech in battle.mechs.values():
        mech.fire_mode = FireMode.HOLD  # 静默：单发落点确定（集成 I10 同序）
    main_module.run_frame(game, FRAME_DT)
    assert run_until(game, lambda: not battle.projectiles, max_frames=120)
    enemy = battle.get("ex-01")
    assert enemy is not None
    assert enemy.alive is False and enemy.falling is True  # 倒地状态机置位
    body_x, body_y = game.renderer.world_to_screen(enemy.x, enemy.y, game.camera.x, game.camera.y)
    # 采样位取机体箱内远离中心的角区（iso 深度放大下 destroy 爆炸/火焰粒群聚中心）
    assert game.screen.get_at((body_x - 60, body_y - 40))[:3] == (210, 70, 60)  # 倒地起始帧机体（非残骸色）
    assert game.fx.pool.count_kind("fire") > 0  # destroy 火焰发射器并存
    for _ in range(54):  # 推进至 fall 进度 ≈0.9（W9 D4：中间帧角点倾倒 + 接地尘土入镜）
        main_module.run_frame(game, FRAME_DT)
    assert save_screenshot(game.screen, "e4_2_fall_mid.png").exists()
    for _ in range(int(FALL_DURATION_S / 0.05) + 6):  # ≥1s 收口
        main_module.run_frame(game, 0.05)
    assert enemy.falling is False
    for _ in range(60):  # 火焰烧尽（2.0s + 末粒寿命，集成 I10 同口径）
        main_module.run_frame(game, 0.05)
        if game.fx.pool.count_kind("fire") == 0:
            break
    assert game.screen.get_at((body_x - 60, body_y - 40))[:3] == _WRECK_COLOR  # 收口残骸（链路切回存量）
    assert save_screenshot(game.screen, "e4_3_wreck_flame.png").exists()


def test_e4_vehicle_body_eight_way_turret_independent(screen: pygame.Surface, tmp_path: Path) -> None:
    """E4-3（isometric）：载具车体 8 向均匀 + 炮塔条 16 桶独立（FR-C3，战斗层接线）。"""
    assert VEHICLE_HEADING_STEPS == 8
    shapes = {
        heading: tuple(round(v, 6) for point in vehicle_body_polygon(12, heading) for v in point)
        for heading in range(VEHICLE_HEADING_STEPS)
    }
    assert len(set(shapes.values())) == 8  # 8 向均匀互异（方位标识可辨）
    battle = BattleService(rng=StaticRng())
    battle.add_mech(Vehicle("ev-01", Faction.PLAYER, *_tile_center((16, 9)), weapon=Weapon("ac", 10, 400.0, 0.0)))
    battle.add_mech(Turret("et-01", Faction.ENEMY, *_tile_center((23, 9)), weapon=Weapon("ac", 10, 400.0, 0.0)))
    vehicle = battle.get("ev-01")
    turret = battle.get("et-01")
    assert vehicle is not None and turret is not None
    vehicle.attack_target_id = "et-01"
    turret.attack_target_id = "ev-01"
    battle.tick(0.05)
    east = heading_bucket(224.0, 0.0)  # 东向 16 桶 = 4
    assert vehicle.heading == east // (HEADING_STEPS // VEHICLE_HEADING_STEPS) == 2  # 车体 8 桶折算
    assert vehicle.turret_heading == east  # 炮塔条 16 桶独立字段
    assert turret.turret_heading == heading_bucket(-224.0, 0.0) == 12  # 西向炮塔条
    assert turret.heading == 0  # 固定工事车体不转
    game = main_module.create_game(screen, service=battle, asset_pack=make_panel_pack(tmp_path), projection="isometric")
    _center_mouse()
    main_module.run_frame(game, FRAME_DT)
    assert save_screenshot(game.screen, "e4_4_vehicle_turret.png").exists()


def test_e4_briefing_blocks_confirm_into_battle(screen: pygame.Surface, tmp_path: Path) -> None:
    """E4-4：简报三区块呈现 → 空格确认进战斗（FR-C5；手动构造 briefing 态）。"""
    battle = create_m2_battle(rng=StaticRng())
    for mech in battle.mechs.values():
        mech.fire_mode = FireMode.HOLD
    game = main_module.create_game(screen, service=battle, asset_pack=make_panel_pack(tmp_path))
    # W9 D6：m1 渡河场景构局——注入水域 tile（行 0-2，E2 同款合成 pak），简报缩略
    # 与战术 minimap 同源画出水色（set_water_tiles 单点 → 底图重烘焙）。
    water_tiles = tuple(
        tuple(TerrainTile(elevation=0.0, texture_id=None, terrain_type=None, water=row < 3) for _ in range(40))
        for row in range(40)
    )
    water_terrain = MissionTerrain(terrain=TerrainGrid(vertices_per_side=41, tiles=water_tiles), objects=())
    game.renderer.set_water_tiles(water_tiles_from_grid(water_terrain.terrain))
    _center_mouse()
    main_module.run_frame(game, FRAME_DT)
    objectives = ObjectiveSet(objectives=[Objective("obj-1", ObjectiveType.PRIMARY, "DESTROY ENEMY FORCE")])
    main_module._open_briefing(game, MISSION_CHAIN[0], objectives, 45)
    assert game.screen_state == "briefing"
    # 三区块数据同源（情报 = 敌方表 / 目标 = ObjectiveSet / 账本 = C-Bills）
    assert game.briefing is not None
    assert game.briefing.enemy_lines == ("ex-01  HULL 100%",)
    assert game.briefing.objective_lines == ("[PRI] DESTROY ENEMY FORCE",)
    assert game.briefing.c_bills == 45
    main_module.run_frame(game, FRAME_DT)  # briefing 分支渲染三区块
    assert screen.get_at((640, 320))[:3] == _BRIEFING_BG
    assert screen.get_at((268, 140))[:3] == _BRIEFING_BORDER  # 缩略区块边框
    intel_pixels = [screen.get_at((x, y))[:3] for x in range(520, 760, 3) for y in range(150, 178, 2)]
    assert any(pixel[0] > 200 and pixel[1] < 160 for pixel in intel_pixels)  # 情报行文字（敌方红系）
    assert save_screenshot(game.screen, "e4_5_briefing.png").exists()
    # 简报期战斗冻结（tick 挂起）：位置快照不变
    frozen = {uid: (mech.x, mech.y) for uid, mech in battle.mechs.items()}
    for _ in range(30):  # R5 防误触冷却（24 帧）+ 冻结断言同段覆盖
        main_module.run_frame(game, FRAME_DT)
    assert {uid: (mech.x, mech.y) for uid, mech in battle.mechs.items()} == frozen
    # 空格 = 确认（先于暂停路由）：进 battle 且不触暂停；确认后指令照常下发
    _post_key(pygame.K_SPACE)
    main_module.run_frame(game, FRAME_DT)
    assert game.screen_state == "battle" and game.paused is False
    game.service.selected_ids = ["px-01"]
    _right_click(game, 592, 336)
    px01 = battle.get("px-01")
    assert px01 is not None and px01.move_target is not None
    _post_key(pygame.K_SPACE)
    main_module.run_frame(game, FRAME_DT)
    assert game.paused is True  # 确认后空格走暂停路由（互斥零串扰）


def test_e4_cbills_surfaces_and_mission_chain_three() -> None:
    """E4-5：C-Bills 三处展示一致（面板/结算/简报）+ 战役链三连任务跑通（FR-C4）。"""
    assert C_BILLS == "C-Bills"
    assert currency_slot_text(130) == "C-Bills: 130"  # 面板槽位
    state = start_campaign()
    state.requisition_points = 130
    result = main_module.MissionResult(
        mission_id="m1_river_crossing", victory=True, rp_reward=25, rp_salvage=9, lost_unit_ids=[], survivor_ids=[]
    )
    _title, lines = main_module._settlement_overlay(state, result)  # 结算 overlay
    assert any(f"{C_BILLS} +25 reward +9 salvage = 130" in line for line in lines)
    briefing = build_briefing_data("m1", "渡河突破口", None, (), None, 130)  # 简报账本行
    assert briefing.c_bills == 130
    # 存储键零迁移：序列化键保持 requisition_points（旧档兼容）
    data = state.to_dict()
    assert "requisition_points" in data and "c_bills" not in data
    # 战役链三连：三任务串行开局/结算/指针推进/名册携带（FR-C4）
    chain = MissionChain()
    assert tuple(mission.mission_id for mission in chain.missions) == (
        "m1_river_crossing",
        "m2_ridge_ambush",
        "m3_final_assault",
    )
    for index in range(3):
        mission = chain.missions[index]
        mission_battle = chain.start_mission(state, rng=random.Random(index))
        for unit in list(mission_battle.mechs.values()):
            if unit.faction is Faction.ENEMY:
                unit.take_damage(10_000)  # 敌全灭 → 胜利结算
        settled = chain.complete_mission(state, mission_battle)
        assert settled.victory is True and settled.mission_id == mission.mission_id
        assert state.mission_index == index + 1  # 指针串行推进
    assert not chain.has_next(state)
    assert len(state.roster) == 2  # 幸存者携带回写


# ---------------------------------------------------------------- E5 全特性存读回归


def test_e5_full_feature_quicksave_quickload(
    screen: pygame.Surface, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """E5（isometric）：全特性开启战局快存快读（FR-D3）——inventory/编队/高程破坏/
    Fall 残骸终态/雷达全链恢复 + 旧档缺键默认值加载不炸。构局 tile 东移 +8（iso
    cam(0,0) 视界；相对几何不变）；残骸像素 world_to_screen 推导。无截图要求
    （测试计划 §4）。"""
    rows = [[0] * MAP_TILES for _ in range(MAP_TILES)]
    rows[12][20] = 1  # 遮挡丘陵（crater 前挡雷达 LOS）
    battle = BattleService(
        rng=_MissRng(1),
        elevation=main_module.MutableElevationGrid(rows),
        road_tiles=default_road_tiles(),  # 2.23 开启
        forest_tiles=frozenset({(15, 8)}),  # 2.22 开启
    )
    battle.add_mech(
        Mech(
            "px-01",
            Faction.PLAYER,
            *_tile_center((18, 10)),
            weapon=Weapon("lrm", 10, 400.0, 0.0, wtype=WeaponType.MISSILE),
        )
    )
    battle.add_mech(Mech("px-02", Faction.PLAYER, *_tile_center((16, 10)), weapon=Weapon("mlaser", 15, 380.0, 1.5)))
    battle.add_mech(Mech("ex-01", Faction.ENEMY, *_tile_center((21, 12)), weapon=Weapon("mlaser", 15, 360.0, 2.5)))
    battle.add_mech(Mech("ex-02", Faction.ENEMY, *_tile_center((21, 13)), weapon=Weapon("mlaser", 15, 360.0, 2.5)))
    battle.add_mech(Mech("ex-03", Faction.ENEMY, *_tile_center((30, 10)), weapon=Weapon("mlaser", 15, 360.0, 2.5)))
    for mech in battle.mechs.values():
        mech.fire_mode = FireMode.HOLD
    state = start_campaign()
    game = main_module.create_game(screen, service=battle, asset_pack=make_panel_pack(tmp_path), projection="isometric")
    game.renderer.sensor_radius_tiles = DEFAULT_SENSOR_RADIUS_TILES  # 2.28 开启
    game.renderer.fall_enabled = True  # 2.20 开启
    game.campaign = state
    _center_mouse()
    main_module.run_frame(game, FRAME_DT)

    # 雷达战前态（FR-B4）：ex-01 射线绕开丘陵 → 可视；ex-02 射线穿丘陵 (20,12)
    # 被挡 → 雷达态；ex-03 圈外 → 未知。三态同帧齐备。
    assert detect(battle) == {
        "ex-01": SensorState.VISIBLE,
        "ex-02": SensorState.RADAR,
        "ex-03": SensorState.UNKNOWN,
    }
    # 地形破坏：MISSILE 失弹弹着 (20,12)（I8 几何：射线绕行、弹着正中丘陵）
    # → crater -1 级 → LOS 重算（ex-02 雷达挡→通）
    px01 = battle.get("px-01")
    assert px01 is not None
    px01.fire_mode = FireMode.FREE  # 手动击发：HOLD 咽喉拒射（发后即回收静默）
    assert battle.fire_at("px-01", "ex-01") is True
    px01.fire_mode = FireMode.HOLD
    assert run_until(game, lambda: not battle.projectiles, max_frames=120)
    main_module.run_frame(game, FRAME_DT)
    assert battle.elevation.elevation_at((20, 12)) == 0
    assert detect(battle)["ex-02"] is SensorState.VISIBLE  # crater 打通 LOS（感知重算同帧一致）

    # Fall 链：击毁 → ≥1s 倒地收口 → 残骸终态（存档前完成）
    ex01 = battle.get("ex-01")
    assert ex01 is not None
    ex01.take_damage(10_000)
    ex01.begin_fall()
    assert ex01.falling is True
    for _ in range(int(FALL_DURATION_S / FRAME_DT) + 6):
        main_module.run_frame(game, FRAME_DT)
    assert ex01.alive is False and ex01.falling is False  # 残骸终态
    # 战利品：结算期收集入库存（注入 RNG 强制掉落；ex-01 底盘池单武器 mlaser）
    collect_loot(state, battle, _FixedRng(0.1))
    assert state.inventory == ["mlaser"]
    # 编队：Ctrl+2 创建（会话级字段）
    battle.selected_ids = ["px-01", "px-02"]
    _post_key(pygame.K_2, mod=pygame.KMOD_CTRL)
    main_module.run_frame(game, FRAME_DT)
    assert game.formations[2] == ["px-01", "px-02"]
    # 雷达终态：ex-01 已亡不入表；ex-02 可视 / ex-03 圈外未知
    assert detect(battle) == {"ex-02": SensorState.VISIBLE, "ex-03": SensorState.UNKNOWN}

    # 快存 → 快读（W4 槽位，monkeypatch 到 tmp_path）
    monkeypatch.setattr(main_module, "_SAVE_SERVICE", SaveService(root=tmp_path))
    _post_key(main_module.SAVE_KEY)
    main_module.run_frame(game, FRAME_DT)
    assert (tmp_path / "quicksave.json").exists()
    _post_key(main_module.LOAD_KEY)
    main_module.run_frame(game, FRAME_DT)
    restored = game.service
    assert restored is not battle  # 战局重建
    assert restored.combat_hook is not None  # W7 D5 读档重挂
    assert restored.terrain_changed_hook is not None  # 2.18 读档重挂
    # 2.23 道路集合重注（S5 勘漏修复：注入式集合不入存档，组合根读档后重注）
    assert restored.road_tiles == default_road_tiles()
    assert restored.road_tiles is not None and (10, 10) in restored.road_tiles
    # 高程破坏恢复：MutableElevationGrid + crater 结果随档
    grid = restored.elevation
    assert isinstance(grid, main_module.MutableElevationGrid)
    assert grid.elevation_at((12, 12)) == 0
    assert grid.rows == battle.elevation.rows
    # W9 目检返工（缺陷 2）：读档后 crater 渐变观感恢复——留痕随档回填
    # （renderer _apply_crater_overlays 留痕集合非空，径向渐变按留痕重算）
    assert grid.crater_tiles == battle.elevation.crater_tiles
    assert (20, 12) in grid.crater_tiles and grid.crater_centers  # 弹着 tile 留痕 + 落点记录
    # Fall 残骸终态（fall 不入档 → 读档即残骸）+ 存活渲染像素
    loaded_ex01 = restored.get("ex-01")
    assert loaded_ex01 is not None
    assert loaded_ex01.alive is False and loaded_ex01.falling is False
    wreck_x, wreck_y = game.renderer.world_to_screen(loaded_ex01.x, loaded_ex01.y, game.camera.x, game.camera.y)
    main_module.run_frame(game, FRAME_DT)
    # 采样位取残骸箱内远离中心角区（避火焰粒群与南侧存活 ex-02 机体箱）
    assert screen.get_at((wreck_x - 60, wreck_y - 40))[:3] == _WRECK_COLOR  # 残骸像素（iso world_to_screen 推导）
    # 战役库存恢复（inventory 随档）
    assert game.campaign is not None and game.campaign.inventory == ["mlaser"]
    # 编队召回（会话级保留 + 成员存活过滤）
    assert game.formations[2] == ["px-01", "px-02"]
    restored.selected_ids = []
    _post_key(pygame.K_2)
    main_module.run_frame(game, FRAME_DT)
    assert restored.selected_ids == ["px-01", "px-02"]
    # 雷达态：渲染开关保留 + 感知输出可用
    assert game.renderer.sensor_radius_tiles == DEFAULT_SENSOR_RADIUS_TILES
    assert detect(restored) == {"ex-02": SensorState.VISIBLE, "ex-03": SensorState.UNKNOWN}
    # 读档后战局继续推进零崩溃
    for _ in range(10):
        main_module.run_frame(game, FRAME_DT)
    assert restored.get("ex-02") is not None and restored.get("ex-02").alive  # type: ignore[union-attr]

    # 旧档兼容（FR-D3）：campaign 缺 inventory/mission_globals → 默认空表；战局快照缺
    # 新键（fall 不入档；crater 留痕缺键默认空）读档不炸。
    save = build_save(restored, game.campaign, restored._rng)
    data = save.to_dict()
    data["campaign"].pop("inventory")
    data["campaign"].pop("mission_globals")
    data["battle"].pop("crater_tiles")  # 缺陷 2 可选键：旧档缺键默认空
    data["battle"].pop("crater_centers")
    legacy_state = CampaignState.from_dict(data["campaign"])
    assert legacy_state.inventory == [] and legacy_state.mission_globals == {}
    legacy_battle = restore_battle(SaveGame.from_dict(data), random.Random(5))
    legacy_ex01 = legacy_battle.get("ex-01")
    assert legacy_ex01 is not None
    assert legacy_ex01.alive is False and legacy_ex01.falling is False  # 残骸终态（不炸）
    assert legacy_battle.elevation.crater_tiles == frozenset()  # 缺键默认空（W8 先例）
