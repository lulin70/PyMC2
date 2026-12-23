"""W7 镜头/特效/音频 e2e（W7_TEST_PLAN §4：E1-E5 + P2 Phase 2 切片，真实用户路径模拟）。

dummy 驱动真实 create_game 战局（无头）：边缘滚动/滚轮缩放/交战特效/音效对齐/
存量交互回归（E1-E5）+ hills 斜投影完整交战切片（P2）。输入经 pygame.event.post
与 pygame.mouse.set_pos 走真实链路（run_frame 读真实鼠标位）；截图存
docs/assets/uat_w7/。窗口 800×600 取镜头滚动余量（1280px 地图 → max_x=480/
max_y=680，平坦 iso 口径；存量 1280×720 全窗横纵均无滚动余量）。
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pygame
import pytest

import pymc2.main as main_module
from pymc2.domain.elevation import generate_hills
from pymc2.domain.entities.mech import TILE_SIZE_PX, Faction, FireMode, Mech, Weapon
from pymc2.presentation.audio import SFX_KINDS, AudioBus
from pymc2.presentation.camera_ctl import ZOOM_ALTITUDES_PX
from pymc2.presentation.particles import PARTICLE_LIMIT
from pymc2.presentation.renderer import Renderer
from pymc2.services.battle_service import BattleService, create_m2_battle
from pymc2.services.campaign_state import start_campaign
from pymc2.services.save_service import SaveService

SCREEN_SIZE = (800, 600)
SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "docs" / "assets" / "uat_w7"
FRAME_DT = 1 / 60
SCREEN_CENTER = (SCREEN_SIZE[0] // 2, SCREEN_SIZE[1] // 2)
EDGE_POS = 2  # 边缘滚动采样点（< EDGE_BAND_PX=8 带内）


class SequenceRng:
    """交替随机源（W6 切片同款）：开火恒命中、部位恒 CT、非致死，交战节奏确定。"""

    def __init__(self) -> None:
        self._values = (0.0, 0.5)
        self._index = 0

    def random(self) -> float:
        value = self._values[self._index % len(self._values)]
        self._index += 1
        return value

    def uniform(self, a: float, b: float) -> float:
        return (a + b) / 2


class RecordingSound:
    """fake mixer.Sound（U18/E4 口径）：仅记录 play 调用次数，零音频设备依赖。"""

    def __init__(self) -> None:
        self.calls = 0

    def play(self) -> None:
        self.calls += 1


def fake_audio_bus() -> AudioBus:
    """真实事件映射逻辑 + fake sink（跳过 mixer init，play 计数可断言）。"""
    bus = AudioBus()
    bus._checked = True  # 跳过真实 mixer（合成与混音解耦，D7）
    bus.enabled = True
    bus._sounds = {kind: RecordingSound() for kind in SFX_KINDS}
    return bus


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


def center_mouse() -> None:
    """dummy 真实鼠标位置回屏中（(0,0) 落边缘带会推镜头，钳制前先离开）。"""
    pygame.mouse.set_pos(SCREEN_CENTER)


def post_wheel(button: int) -> None:
    pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=SCREEN_CENTER, button=button))


def post_mouse(x: int, y: int, button: int) -> None:
    pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=(x, y), button=button))


def post_mouse_up(x: int, y: int, button: int) -> None:
    pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONUP, pos=(x, y), button=button))


def post_motion(x: int, y: int) -> None:
    pygame.event.post(pygame.event.Event(pygame.MOUSEMOTION, pos=(x, y)))


def post_key(key: int) -> None:
    pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=key))


def record_combat_events(game: main_module.Game) -> list[str]:
    """combat_hook 旁路记录（不改分发语义：FX/音频照常消费）。"""
    events: list[str] = []
    inner = game.service.combat_hook

    def _wrap(kind: str, payload: dict) -> None:
        events.append(kind)
        assert inner is not None
        inner(kind, payload)

    game.service.combat_hook = _wrap
    return events


def run_until(
    game: main_module.Game,
    predicate: Callable[[], bool],
    *,
    max_frames: int = 900,
    on_frame: Callable[[], None] | None = None,
) -> bool:
    """逐帧推进直至谓词满足（超帧返回 False——断言交由调用方表述）。"""
    for _ in range(max_frames):
        main_module.run_frame(game, FRAME_DT)
        if on_frame is not None:
            on_frame()
        if predicate():
            return True
    return predicate()


def edge_scroll(game: main_module.Game, mouse: tuple[int, int], frames: int) -> None:
    """真实用户路径边缘滚动：鼠标停边缘带 + run_frame 逐帧推进。"""
    pygame.mouse.set_pos(mouse)
    for _ in range(frames):
        main_module.run_frame(game, FRAME_DT)
    center_mouse()


def zoom_to(game: main_module.Game, target_index: int) -> None:
    """滚轮逐档切到目标档（越界 no-op，到档停）。"""
    while game.camera.zoom_index != target_index:
        post_wheel(4 if target_index < game.camera.zoom_index else 5)
        main_module.run_frame(game, FRAME_DT)


def test_e1_edge_scroll_four_directions_camera_free(screen: pygame.Surface) -> None:
    """E1：不选中 → 四边缘+斜角推进（方向/速率断言）→ 选中态不影响镜头（FR-1.1）。"""
    service = create_m2_battle(rng=SequenceRng())
    game = main_module.create_game(screen, service=service, projection="isometric")
    center_mouse()
    main_module.run_frame(game, FRAME_DT)
    assert (game.camera.x, game.camera.y) == (0.0, 0.0)

    # 依序推四边缘 + 斜角：位移 = 600px/s × dt × 帧数（FR-1.2，含钳制余量内）
    per_step = 600.0 * FRAME_DT * 10  # 10 帧 = 100px
    steps = (
        ("right", (SCREEN_SIZE[0] - 3, SCREEN_CENTER[1]), (200.0, 300.0), (+per_step, 0.0)),
        ("left", (EDGE_POS, SCREEN_CENTER[1]), (200.0, 300.0), (-per_step, 0.0)),
        ("down", (SCREEN_CENTER[0], SCREEN_SIZE[1] - 3), (300.0, 300.0), (0.0, +per_step)),
        ("up", (SCREEN_CENTER[0], EDGE_POS), (300.0, 300.0), (0.0, -per_step)),
        ("corner", (SCREEN_SIZE[0] - 3, SCREEN_SIZE[1] - 3), (300.0, 300.0), (+per_step, +per_step)),
    )
    for name, mouse, start, (ddx, ddy) in steps:
        game.camera.x, game.camera.y = start
        edge_scroll(game, mouse, 10)
        assert game.camera.x == pytest.approx(start[0] + ddx), name
        assert game.camera.y == pytest.approx(start[1] + ddy), name
        save_screenshot(game.screen, f"e1_scroll_{name}.png")

    # 松开即停（离开边缘带 → 零输入零位移）
    before = (game.camera.x, game.camera.y)
    for _ in range(20):
        main_module.run_frame(game, FRAME_DT)
    assert (game.camera.x, game.camera.y) == before

    # 选中 + 移动指令 → 镜头纹丝不动（硬跟随移除，FR-1.1/需求 E1 断言）
    assert service.select_at(208.0, 336.0)  # px-01 出生 tile (6,10) 中心
    px01 = service.get("px-01")
    assert px01 is not None
    assert service.move_mech("px-01", px01.x + 96.0, px01.y + 48.0)
    before = (game.camera.x, game.camera.y)
    for _ in range(30):
        main_module.run_frame(game, FRAME_DT)
    assert (game.camera.x, game.camera.y) == before
    save_screenshot(game.screen, "e1_selected_camera_free.png")


def test_e2_wheel_three_step_zoom_and_enemy_pick(screen: pygame.Surface) -> None:
    """E2：滚轮三档往返（alt 序列 140/300/351.8、到档停）→ 三档下敌机甲拾取命中。"""
    service = create_m2_battle(rng=SequenceRng())
    game = main_module.create_game(screen, service=service, projection="isometric")
    center_mouse()
    main_module.run_frame(game, FRAME_DT)
    enemy = service.get("ex-01")
    assert enemy is not None

    # 缺省档 2（351.8）→ ZoomOut 越档 no-op（到档停，FR-1.4）
    post_wheel(5)
    main_module.run_frame(game, FRAME_DT)
    assert game.camera.zoom_index == 2 and game.renderer.altitude == ZOOM_ALTITUDES_PX[2]

    # ZoomIn 两档：351.8 → 300 → 140；再滚上停 140
    shot_names = {0: "e2_zoomin_140.png", 1: "e2_zoom_normal_300.png", 2: "e2_zoomout_351.png"}
    alts: list[float] = [game.renderer.altitude]
    for target in (1, 0):
        post_wheel(4)
        main_module.run_frame(game, FRAME_DT)
        assert game.camera.zoom_index == target
        assert game.renderer.altitude == ZOOM_ALTITUDES_PX[target]
        alts.append(game.renderer.altitude)
        save_screenshot(game.screen, shot_names[target])
    post_wheel(4)
    main_module.run_frame(game, FRAME_DT)
    assert game.camera.zoom_index == 0  # 到档停
    alts.append(game.renderer.altitude)

    # ZoomOut 两档折返：140 → 300 → 351.8；再滚下停 351.8（往返序列断言）
    for target in (1, 2):
        post_wheel(5)
        main_module.run_frame(game, FRAME_DT)
        assert game.camera.zoom_index == target
        assert game.renderer.altitude == ZOOM_ALTITUDES_PX[target]
        alts.append(game.renderer.altitude)
    post_wheel(5)
    main_module.run_frame(game, FRAME_DT)
    assert game.camera.zoom_index == 2  # 到档停
    alts.append(game.renderer.altitude)
    assert tuple(round(a, 1) for a in alts) == (351.8, 300.0, 140.0, 140.0, 300.0, 351.8, 351.8)

    # 三档拾取命中（I1 同法往返 ≤1 tile + unit_at 命中敌机甲，FR-1.5）
    for index in (0, 1, 2):
        zoom_to(game, index)
        sx, sy = game.renderer.world_to_screen(enemy.x, enemy.y, game.camera.x, game.camera.y)
        assert 0 <= sx < SCREEN_SIZE[0] and 0 <= sy < SCREEN_SIZE[1], (index, sx, sy)
        wx, wy = game.renderer.screen_to_world(float(sx), float(sy), game.camera.x, game.camera.y)
        assert abs(wx - enemy.x) <= TILE_SIZE_PX, (index, wx, enemy.x)
        assert abs(wy - enemy.y) <= TILE_SIZE_PX, (index, wy, enemy.y)
        assert service.unit_at(wx, wy) is enemy  # 拾取命中敌机甲本体
        if index == 2:
            save_screenshot(game.screen, shot_names[2])
    zoom_to(game, 2)


def test_e3_combat_fx_trail_explosion_smoke(screen: pygame.Surface) -> None:
    """E3：iso 真实交战推进——拖尾随弹丸（像素差）、爆炸 ≥10 帧消散、受创冒烟。"""
    service = create_m2_battle(rng=SequenceRng())
    game = main_module.create_game(screen, service=service, projection="isometric")
    center_mouse()
    events = record_combat_events(game)
    main_module.run_frame(game, FRAME_DT)

    # 推进至首次开火 → 拖尾粒子随弹丸（池计数 + 同世界态像素差双证）
    assert run_until(game, lambda: "fire" in events)
    assert run_until(game, lambda: bool(service.projectiles))
    game.renderer.render(service, game.camera.x, game.camera.y)
    assert game.fx.pool.count_kind("trail") >= len(service.projectiles)
    with_trail = pygame.image.tobytes(game.screen, "RGB")
    save_screenshot(game.screen, "e3_trail.png")
    boxes = []
    for projectile in service.projectiles:
        sx, sy = game.renderer.world_to_screen(projectile.x, projectile.y, game.camera.x, game.camera.y)
        boxes.append((max(0, sx - 48), max(0, sy - 48), min(SCREEN_SIZE[0], sx + 48), min(SCREEN_SIZE[1], sy + 48)))
    game.fx.pool.clear()
    game.renderer.render(service, game.camera.x, game.camera.y)
    without_trail = pygame.image.tobytes(game.screen, "RGB")
    stride = SCREEN_SIZE[0] * 3
    hits = 0
    for y in range(SCREEN_SIZE[1]):
        row_a, row_b = with_trail[y * stride : (y + 1) * stride], without_trail[y * stride : (y + 1) * stride]
        if row_a == row_b:
            continue
        for x in range(SCREEN_SIZE[0]):
            if row_a[x * 3 : x * 3 + 3] != row_b[x * 3 : x * 3 + 3] and any(
                x0 <= x < x1 and y0 <= y < y1 for x0, y0, x1, y1 in boxes
            ):
                hits += 1
    assert hits > 0  # 弹道沿线出现拖尾粒子像素（FR-2.1）

    # 推进至首次命中 → 爆炸粒子 ≥10 帧未消 → 停火后 ≤0.65s 池空（FR-2.2）
    assert run_until(game, lambda: "impact" in events)
    assert game.fx.pool.count_kind("explosion") > 0
    for _ in range(10):
        main_module.run_frame(game, FRAME_DT)
    assert game.fx.pool.count_kind("explosion") > 0  # ≥10 帧仍在屏
    save_screenshot(game.screen, "e3_explosion.png")
    for unit_id in service.mechs:
        service.set_fire_mode(unit_id, FireMode.HOLD)
    assert run_until(game, lambda: not service.projectiles, max_frames=120)
    for _ in range(40):  # 爆炸寿命 ≤0.6s（36 帧）→ 40 帧后必消散
        main_module.run_frame(game, FRAME_DT)
    assert game.fx.pool.count_kind("explosion") == 0
    save_screenshot(game.screen, "e3_dissipated.png")

    # 受创机甲冒烟（hull_ratio ≤0.5 触发自持发射，FR-2.3）；victim 取视口内 ex-01
    # 优先（cam(0,0) 等效 iso 视界仅世界 x≈504-674——px 侧机甲在画外，截图需粒子可见）
    victim = next(unit for unit_id in ("ex-01", "px-02", "px-01") if (unit := service.get(unit_id)) and unit.alive)
    victim.take_damage(victim.hull * 0.55)  # 打至 hull_ratio ≈0.45 ≤ 阈值
    assert victim.alive and victim.hull_ratio <= 0.5
    for _ in range(12):  # 0.2s ≥ 0.15s 发射间隔
        main_module.run_frame(game, FRAME_DT)
    assert game.fx.pool.count_kind("smoke") >= 1
    save_screenshot(game.screen, "e3_smoke.png")


def test_e4_audio_event_alignment_and_mute(screen: pygame.Surface) -> None:
    """E4：同战局挂 fake bus——play 计数 == fire/impact 事件数；真实 bus 零异常；静音冻结。"""
    service = BattleService(rng=SequenceRng())
    # 重甲构局（hull=10000）：900+ 帧推进无人阵亡——事件流不断，静音冻结断言窗口稳定
    service.add_mech(Mech("px-01", Faction.PLAYER, 208.0, 336.0, hull=10000, weapon=Weapon("ppc", 25, 420.0, 2.0)))
    service.add_mech(Mech("px-02", Faction.PLAYER, 272.0, 336.0, hull=10000, weapon=Weapon("mlaser", 15, 380.0, 1.5)))
    service.add_mech(Mech("ex-01", Faction.ENEMY, 592.0, 336.0, hull=10000, weapon=Weapon("mlaser", 15, 360.0, 2.5)))
    game = main_module.create_game(screen, service=service, projection="isometric")
    center_mouse()
    events = record_combat_events(game)

    # 阶段 1：真实 AudioBus 全流程（dummy/无设备 → 静默降级；有设备 → 正常播放；均零异常）
    for _ in range(90):
        main_module.run_frame(game, FRAME_DT)
    assert game.frames >= 90
    assert events  # 交战已发生（fire/impact 事件触达 hook，真实 bus 消费无异常）

    # 阶段 2：fake sink 记录 play 序列 → 计数与事件一一对应（FR-3.2 同帧对齐）
    bus = fake_audio_bus()
    game.audio = bus
    sounds = bus._sounds
    assert all(isinstance(sound, RecordingSound) for sound in sounds.values())
    events_base = len(events)
    assert run_until(game, lambda: len(events) - events_base >= 6)
    fired = events[events_base:].count("fire")
    impacted = events[events_base:].count("impact")
    destroyed = events[events_base:].count("destroy")
    total_plays = sum(sound.calls for sound in sounds.values())
    assert sounds["fire"].calls == fired
    assert total_plays == fired + impacted + destroyed  # 每事件恰一 play（同帧对齐）

    # 阶段 3：M 键静音 → 事件继续、play 计数冻结（FR-3.4）
    post_key(pygame.K_m)
    main_module.run_frame(game, FRAME_DT)
    assert bus.muted is True
    frozen = sum(sound.calls for sound in sounds.values())
    events_base = len(events)
    assert run_until(game, lambda: len(events) - events_base >= 2)
    assert sum(sound.calls for sound in sounds.values()) == frozen


def test_e5_legacy_interactions_quicksave_quickload(
    screen: pygame.Surface, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """E5：top 模式框选→移动→F/Q/L→快存快读全链零崩溃；top 默认帧字节钉 diff=0（D8）。

    字节钉用全员 HOLD 静默战局（I3 同口径）：真实交战帧含拖尾/爆炸粒子层，基线
    renderer 无 FX 层——diff=0 的语义是「默认构造零耦合」，非「零交战」。"""
    service = create_m2_battle(rng=random.Random(5))
    for unit_id in service.mechs:
        service.set_fire_mode(unit_id, FireMode.HOLD)
    game = main_module.create_game(screen, service=service)
    game.campaign = start_campaign("uat-w7-e5")
    monkeypatch.setattr(main_module, "_SAVE_SERVICE", SaveService(root=tmp_path))
    center_mouse()
    main_module.run_frame(game, FRAME_DT)

    # D8 回归钉：top 默认帧（FX 注入 + hook 挂载）vs W6 前现状基线 renderer → diff=0
    baseline = Renderer(screen, elevation=service.elevation)
    main_module.run_frame(game, FRAME_DT)
    game_frame = pygame.image.tobytes(screen, "RGB")
    baseline.render(game.service, game.camera.x, game.camera.y)
    assert pygame.image.tobytes(screen, "RGB") == game_frame

    # 框选双机（存量 M1 路径：左键拖拽矩形）
    post_mouse(185, 320, button=1)
    main_module.run_frame(game, FRAME_DT)
    post_motion(295, 352)
    main_module.run_frame(game, FRAME_DT)
    post_mouse_up(295, 352, button=1)
    main_module.run_frame(game, FRAME_DT)
    assert game.service.selected_ids == ["px-01", "px-02"]

    # 右键移动指令 + F 火力姿态 + Q 托管开关 + L 装配编辑器进出（存量键位零破坏）
    # R4：右键指令改 UP 派发（拖拽=旋转、未拖=指令——真实点击 DOWN+UP 语义）。
    post_mouse(400, 300, button=3)
    post_mouse_up(400, 300, button=3)
    main_module.run_frame(game, FRAME_DT)
    for _ in range(10):
        main_module.run_frame(game, FRAME_DT)
    px01 = service.get("px-01")
    assert px01 is not None and px01.move_target is not None
    mode_before = px01.fire_mode
    post_key(pygame.K_f)
    main_module.run_frame(game, FRAME_DT)
    assert px01.fire_mode is not mode_before  # F 姿态循环生效（FREE↔HOLD）
    post_key(pygame.K_f)
    main_module.run_frame(game, FRAME_DT)
    assert px01.fire_mode is mode_before
    post_key(pygame.K_q)
    main_module.run_frame(game, FRAME_DT)
    assert game.player_commander is not None
    post_key(pygame.K_q)
    main_module.run_frame(game, FRAME_DT)
    assert game.player_commander is None
    post_key(pygame.K_l)
    main_module.run_frame(game, FRAME_DT)
    assert game.screen_state == "mech_lab"
    main_module.run_frame(game, FRAME_DT)
    post_key(pygame.K_l)
    main_module.run_frame(game, FRAME_DT)
    assert game.screen_state == "battle"

    # 快存 → 快读：战局恢复 + combat_hook 重挂（W7 D5）+ 相机不受扰动（W4 口径）
    victim = service.get("px-02")
    assert victim is not None
    victim.take_damage(30.0)
    game.camera.x, game.camera.y = 100.0, 200.0
    post_key(main_module.SAVE_KEY)
    main_module.run_frame(game, FRAME_DT)
    assert (tmp_path / "quicksave.json").exists()
    post_key(main_module.LOAD_KEY)
    main_module.run_frame(game, FRAME_DT)
    restored = game.service.get("px-02")
    assert restored is not None and restored.hull_ratio == pytest.approx(0.7)
    assert game.service.combat_hook is not None
    assert (game.camera.x, game.camera.y) == (100.0, 200.0)  # 读档仅钳制不位移
    for _ in range(10):  # 读档后战局继续推进零崩溃
        main_module.run_frame(game, FRAME_DT)
    save_screenshot(game.screen, "e5.png")


def test_p2_phase2_hills_isometric_full_slice(
    screen: pygame.Surface, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P2 Phase 2 切片（计划 §3）：hills 斜投影完整交战——滚到高地→三档缩放→交战
    特效音效齐发→存读档恢复。6 张截图 + 全流程零崩溃 + 事件齐备断言。"""
    service = create_m2_battle(rng=random.Random(7))
    service.elevation = generate_hills()  # --terrain hills 等价构局（main._apply_terrain 同款）
    game = main_module.create_game(screen, service=service, projection="isometric")
    game.campaign = start_campaign("uat-w7-p2")
    monkeypatch.setattr(main_module, "_SAVE_SERVICE", SaveService(root=tmp_path))
    game.audio = fake_audio_bus()
    sounds = game.audio._sounds
    center_mouse()
    events = record_combat_events(game)
    main_module.run_frame(game, FRAME_DT)

    # --- 滚动镜头到高地：右 → 下 → 斜角折返，最终高地（elev≥2）在视口内 ---
    grid = service.elevation
    edge_scroll(game, (SCREEN_SIZE[0] - 3, SCREEN_CENTER[1]), 20)  # 东移 200px
    edge_scroll(game, (SCREEN_CENTER[0], SCREEN_SIZE[1] - 3), 10)  # 南移 100px
    edge_scroll(game, (EDGE_POS, EDGE_POS), 30)  # 西北折返（钳制贴界）
    highland = None
    for tile_y in range(20):
        for tile_x in range(40):
            if grid.elevation_at((tile_x, tile_y)) >= 2:
                sx, sy = game.renderer.world_to_screen(
                    tile_x * TILE_SIZE_PX + 16.0, tile_y * TILE_SIZE_PX + 16.0, game.camera.x, game.camera.y
                )
                if 0 <= sx < SCREEN_SIZE[0] and 0 <= sy < SCREEN_SIZE[1]:
                    highland = (tile_x, tile_y, grid.elevation_at((tile_x, tile_y)))
                    break
        if highland is not None:
            break
    assert highland is not None, "滚动后视口内无高地 tile（hills seed 变更？）"
    save_screenshot(game.screen, "phase2_1_highland.png")

    # --- 三档缩放（hills 斜投影条带随 alt 重烘焙）---
    zoom_to(game, 0)
    save_screenshot(game.screen, "phase2_2_zoomin_140.png")
    zoom_to(game, 1)
    assert game.renderer.altitude == ZOOM_ALTITUDES_PX[1]
    save_screenshot(game.screen, "phase2_3_zoom_normal_300.png")
    zoom_to(game, 2)
    assert game.renderer.altitude == ZOOM_ALTITUDES_PX[2]
    save_screenshot(game.screen, "phase2_4_zoomout_351.png")

    # --- 回到战区（出生视野含交战三方）→ 选中 → 自动交战：特效/音效齐发 ---
    edge_scroll(game, (EDGE_POS, EDGE_POS), 60)  # 钳制回 (0,0)
    assert (game.camera.x, game.camera.y) == (0.0, 0.0)
    assert service.select_at(208.0, 336.0)  # px-01：信息窗口/护甲图入镜
    assert game.service.selected is not None
    events_base = len(events)
    saw_explosion = False

    def _track() -> None:
        nonlocal saw_explosion
        saw_explosion = saw_explosion or game.fx.pool.count_kind("explosion") > 0

    assert run_until(
        game,
        lambda: "impact" in events[events_base:] and saw_explosion,
        on_frame=_track,
    )
    assert saw_explosion  # 命中爆炸粒子（hills 地形 + 透视缩放渲染）
    assert sounds["fire"].calls >= 1  # 开火音效
    assert sum(sound.calls for sound in sounds.values()) == len(events)  # 事件↔play 对齐
    save_screenshot(game.screen, "phase2_5_combat_fx.png")

    # --- 存档读档恢复：战局/高程/hook/相机缩放全恢复，链路零崩溃 ---
    post_key(main_module.SAVE_KEY)
    main_module.run_frame(game, FRAME_DT)
    assert (tmp_path / "quicksave.json").exists()
    post_key(main_module.LOAD_KEY)
    main_module.run_frame(game, FRAME_DT)
    assert game.service.combat_hook is not None
    assert game.service.elevation.rows == grid.rows  # hills 高程随档恢复
    assert len(game.service.mechs) == 3
    assert (game.camera.x, game.camera.y) == (0.0, 0.0) and game.camera.zoom_index == 2
    for _ in range(10):
        main_module.run_frame(game, FRAME_DT)
    assert sum(sound.calls for sound in sounds.values()) == len(events)  # 读档后仍对齐
    save_screenshot(game.screen, "phase2_6_after_load.png")


def test_i6_frame_budget_recheck_40_units_full_fx(screen: pygame.Surface) -> None:
    """帧预算复测（I6 同法口径，FR-4.3）：40 单位交战 + FX 满载 run_frame P95 ≤33ms。

    实测值打印留痕并回写测试计划 §6 执行记录（S5 验收硬门证据）。"""

    def battle40() -> BattleService:
        unit_service = BattleService(rng=random.Random(7))
        for index in range(20):
            unit_service.add_mech(
                Mech(
                    f"pp-{index:02d}",
                    Faction.PLAYER,
                    150.0 + (index % 5) * 24.0,
                    120.0 + (index // 5) * 96.0,
                    hull=120,
                    weapon=Weapon("gun", 4, 600.0, 0.12),
                )
            )
            unit_service.add_mech(
                Mech(
                    f"ee-{index:02d}",
                    Faction.ENEMY,
                    550.0 + (index % 5) * 24.0,
                    120.0 + (index // 5) * 96.0,
                    hull=120,
                    weapon=Weapon("gun", 4, 600.0, 0.12),
                )
            )
        return unit_service

    game = main_module.create_game(screen, service=battle40(), projection="isometric")
    pool = game.fx.pool
    samples: list[float] = []
    for round_index in range(155):  # 前 5 帧预热（一次性烘焙不入样）
        for i in range(PARTICLE_LIMIT):  # FX 满载（512 粒）
            pool.spawn("explosion", 200.0 + (i % 40) * 22.0, 100.0 + (i // 40) * 40.0, 12.0, 8.0, 9.9, 5.0)
        if round_index < 5:
            main_module.run_frame(game, FRAME_DT)
            continue
        start = time.perf_counter()
        main_module.run_frame(game, FRAME_DT)
        samples.append((time.perf_counter() - start) * 1000.0)
    samples.sort()
    average_ms = sum(samples) / len(samples)
    p95_ms = samples[int(0.95 * len(samples))]
    print(f"\n[frame-budget] 40 units + full FX: avg={average_ms:.3f}ms P95={p95_ms:.3f}ms (budget 33ms)")
    assert p95_ms <= 33.0, f"P95={p95_ms:.2f}ms > 33ms（FR-4.3）"
