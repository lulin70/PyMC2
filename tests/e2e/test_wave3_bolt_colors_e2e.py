"""波3 官方弹色 e2e（真实资产环境——skipif 门控，CI 无资产跳过）。

旅程：lrm 导弹齐射（弹体灰 #5C6263 + 尾焰红橙 #F45000 官方 lrm.fit 直源）
+ autocannon 拉长弹体（黄 front #FFFF00 / 暗 back #AEAE00 ac10 直源）→
开火→飞行→渲染取景帧 → 屏面弹色像素取证 + 截图留痕（docs/assets/uat_wave3/）。
无映射武器（ppc 激光系调色板挂起）回退 A2 程序化青系（对照口径）。"""

from __future__ import annotations

import pathlib

import pygame
import pytest

import pymc2.main as main_module
from pymc2.domain.entities.mech import Faction, Mech, Weapon, WeaponType
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SHOT_DIR = "docs/assets/uat_wave3"
_REAL_ROOT = default_pack_root()

pytestmark = pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")

LRM_BODY = (0x5C, 0x62, 0x63)  # lrm.fit FrontRGB（BGR→RGB）
LRM_FLAME = (0xF4, 0x50, 0x00)  # lrm.fit BackRGB
AC_FRONT = (255, 255, 0)  # ac10.fit FrontRGB
AC_BACK = (174, 174, 0)  # ac10.fit BackRGB


def _color_pixel_count(screen: pygame.Surface, color: tuple[int, int, int]) -> int:
    """屏面弹色像素计数（弹体/尾焰显形取证——直绘无抗锯齿混合，精确匹配）。"""
    w, h = screen.get_size()
    raw = pygame.image.tobytes(screen, "RGB")
    target = bytes(color)
    stride = w * 3
    count = 0
    for row in range(h):
        base = row * stride
        col = 0
        while True:
            col = raw.find(target, base + col, base + stride)
            if col < 0:
                break
            count += 1
            col += 3
    return count


def test_official_bolt_colors_journey() -> None:
    """官方弹色旅程：lrm 齐射 + autocannon 弹体 → 四段色像素取证 + 截图。"""
    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)
    pack = MC2AssetPack.load(_REAL_ROOT)
    assert pack is not None
    # 直源真值钉死（lrm/ac10.fit 实证）
    lrm_colors = pack.weapon_bolt_colors("lrm")
    ac_colors = pack.weapon_bolt_colors("autocannon")
    assert lrm_colors is not None and lrm_colors.front == LRM_BODY and lrm_colors.back == LRM_FLAME
    assert ac_colors is not None and ac_colors.front == AC_FRONT and ac_colors.back == AC_BACK

    game = main_module.create_game(screen, projection="top", asset_pack=pack)
    service = game.service
    service.projectiles = []  # 清自动交战在飞弹丸（旅程确定性）
    units = [
        Mech("mx-lrm", Faction.PLAYER, 200.0, 300.0, weapon=Weapon("lrm", 5, 500.0, 9.9, wtype=WeaponType.MISSILE)),
        Mech(
            "mx-ac",
            Faction.PLAYER,
            200.0,
            380.0,
            weapon=Weapon("autocannon", 5, 500.0, 9.9, wtype=WeaponType.BALLISTIC),
        ),
        Mech("mx-ppc", Faction.PLAYER, 200.0, 460.0, weapon=Weapon("ppc", 5, 500.0, 9.9, wtype=WeaponType.ENERGY)),
    ]
    for unit in units:
        service.add_mech(unit)
        assert service.fire_at(unit.id, "ex-01")
    for _ in range(6):  # 弹丸在飞（导弹弹体/弹体胶囊/beam 展开显形）
        service.tick(0.05)
        game.fx.update(service, 0.05)
    game.renderer.render(service, 0.0, 0.0)
    assert _color_pixel_count(screen, LRM_BODY) > 0  # lrm 灰弹头官方色显形
    assert _color_pixel_count(screen, LRM_FLAME) > 0  # lrm 红橙尾焰官方色显形
    assert _color_pixel_count(screen, AC_FRONT) > 0  # autocannon 黄弹头官方色显形
    pathlib.Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)
    pygame.image.save(screen, f"{SHOT_DIR}/wave3_official_bolt_colors.png")
    assert pygame.image.load(f"{SHOT_DIR}/wave3_official_bolt_colors.png").get_size() == SCREEN_SIZE
