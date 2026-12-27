"""A3 受击/起身 gesture e2e（缺口弥补总方案 A3 波）。

真实资产环境（skipif 门控——CI 无资产跳过；本地全量取证）：create_game 注入
官方资产 → register_hit 轻击（Hit 四向踉跄帧）/重击（Fall 轨迹倒地）/起身
（GetUp 轨迹）三态渲染取景 → 截图留痕（docs/assets/uat_a3/）。三态帧命中 =
A3 验收口径（总方案 §2：受击踉跄姿态播报）。"""

from __future__ import annotations

import pathlib

import pygame
import pytest

import pymc2.main as main_module
from pymc2.domain.entities.mech import HIT_PULSE_S
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SHOT_DIR = "docs/assets/uat_a3"
_REAL_ROOT = default_pack_root()

pytestmark = pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")


def _shot(screen: pygame.Surface, name: str) -> None:
    pathlib.Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)
    pygame.image.save(screen, f"{SHOT_DIR}/{name}.png")
    assert pygame.image.load(f"{SHOT_DIR}/{name}.png").get_size() == SCREEN_SIZE


def test_hit_getup_gesture_journey() -> None:
    """gesture 旅程：轻击 HitFront 帧 → 重击 FallForward 轨迹倒地 → down 终态 →
    rising GetUpFront 帧 → 收口回站姿——四态截图留痕 + 帧命中断言。"""
    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)
    pack = MC2AssetPack.load(_REAL_ROOT)
    game = main_module.create_game(screen, projection="top", asset_pack=pack)
    service = game.service
    mech = service.get("px-01")
    assert mech is not None

    # 1) 轻击：hit_pulse 在场 + HitFront 帧命中（机甲朝北 + 攻击来自北 → front；
    # run_frame 会自动交战转向目标——重置 heading 保旅程确定性）
    mech.heading = 0
    mech.register_hit((mech.x, mech.y - 64.0), 10.0)
    assert mech.hit_pulse_s > 0.0 and mech.hit_dir == "front"
    assert mech.knockdown_progress is None
    progress = (HIT_PULSE_S - mech.hit_pulse_s) / HIT_PULSE_S
    assert pack.scaled_mech_gesture_sprite(mech.id, mech.heading, progress, 64, suffix="hitfront") is not None
    main_module.run_frame(game, 1 / 60)
    _shot(screen, "a3_hit_pulse")

    # 2) 重击：击倒 falling（battle 层掷骰成功后 begin_knockdown——W5 官方掷骰直源）
    # + tick 推进到 down 终态；front 来向 → fallbackward 轨迹（官方 mech.cpp:4825）
    mech.heading = 0
    mech.register_hit((mech.x, mech.y - 64.0), 999.0)
    mech.begin_knockdown()
    assert mech.knock_state == "falling" and mech.hit_dir == "front"
    main_module.run_frame(game, 1 / 60)
    _shot(screen, "a3_knock_falling")
    for _ in range(60):
        service.tick(1 / 60)
    assert mech.knock_state == "down"
    main_module.run_frame(game, 1 / 60)
    _shot(screen, "a3_knock_down")

    # 3) 起身：rising → GetUpFront 轨迹帧 → 收口回站姿
    # （时序：falling 0.5s → down 1.0s → rising 0.5s；0.75s 推进跨入 rising 段）
    for _ in range(45):
        service.tick(1 / 60)
    assert mech.knock_state == "rising" and mech.getup_active
    main_module.run_frame(game, 1 / 60)
    _shot(screen, "a3_getup_rising")
    for _ in range(120):
        service.tick(1 / 60)
    assert mech.knock_state == "none"
    main_module.run_frame(game, 1 / 60)
    _shot(screen, "a3_recovered")
