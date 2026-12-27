"""A2 弹道飞行体 e2e（缺口弥补总方案 A2 波）。

真实资产环境（skipif 门控——CI 无资产跳过；本地全量取证）：create_game 注入
直源库 → 三弹种（ENERGY beam/BALLISTIC 拉长弹体/MISSILE 弹体尾焰）开火→
飞行→渲染取景帧 → 截图留痕（docs/assets/uat_a2/）；fire 枪口焰 + 拖尾分色
经 combat_hook 同链断言。三弹种观感区分 = A2 验收口径（总方案 §2）。"""

from __future__ import annotations

import pathlib

import pygame
import pytest

import pymc2.main as main_module
from pymc2.domain.entities.mech import Faction, Mech, Weapon, WeaponType
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.presentation.particles import MUZZLE_FLARE_COUNT
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SHOT_DIR = "docs/assets/uat_a2"
_REAL_ROOT = default_pack_root()

pytestmark = pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")


def test_three_wtype_bolt_journey() -> None:
    """三弹种旅程：三台武器机甲对敌开火 → fire/impact 同链（枪口焰+拖尾分色）
    → 推进数帧弹丸在飞 → 渲染取景 → 截图留痕（beam/胶囊/尾焰目检区分）。"""
    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)
    pack = MC2AssetPack.load(_REAL_ROOT)
    game = main_module.create_game(screen, projection="top", asset_pack=pack)
    service = game.service
    service.projectiles = []  # 清自动交战在飞弹丸（旅程确定性）
    # 三弹种武器机甲一字排开，对同一敌点开火（射程内直射）
    specs = [
        ("bt-energy", WeaponType.ENERGY, 200.0, 300.0),
        ("bt-ballistic", WeaponType.BALLISTIC, 200.0, 380.0),
        ("bt-missile", WeaponType.MISSILE, 200.0, 460.0),
    ]
    events: list[tuple[str, dict]] = []
    service.combat_hook = lambda kind, payload: (events.append((kind, payload)), game.fx.on_event(kind, payload))[1]
    for uid, wtype, x, y in specs:
        unit = Mech(uid, Faction.PLAYER, x, y, weapon=Weapon(f"w-{wtype.value.lower()}", 5, 500.0, 9.9, wtype=wtype))
        service.add_mech(unit)
        assert service.fire_at(uid, "ex-01")
    assert len(service.projectiles) == 5  # ENERGY 1 + BALLISTIC 1 + MISSILE 齐射 3
    fired = [payload for kind, payload in events if kind == "fire"]
    assert {payload["wtype"] for payload in fired} == {"energy", "ballistic", "missile"}
    assert game.fx.pool.count >= 3 * MUZZLE_FLARE_COUNT  # 三次枪口焰入池

    # 推进数帧（弹丸在飞：beam 存续/尾焰展开/拖尾显形；service.tick 同链结算）
    for _ in range(6):
        service.tick(0.05)
        game.fx.update(service, 0.05)
    game.renderer.render(service, 0.0, 0.0)
    # W3 官方拖尾直源：真资产下拖尾走 mc2.fx Trail 特效贴图粒（color=None），
    # 程序化分色（TRAIL_COLOR_BY_WTYPE）为无资产回退口径——本断言升级为贴图在池。
    trail_texs = {game.fx.pool.tex[i] for i in range(game.fx.pool.count) if game.fx.pool.kind[i] == "trail"}
    assert any(tex is not None for tex in trail_texs)  # 官方贴图拖尾显形
    pathlib.Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)
    pygame.image.save(screen, f"{SHOT_DIR}/a2_bolt_wtypes.png")
    assert pygame.image.load(f"{SHOT_DIR}/a2_bolt_wtypes.png").get_size() == SCREEN_SIZE
