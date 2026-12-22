"""A4 屏切换过渡 e2e 用户旅程（缺口弥补总方案 A4 波）。

真实旅程复演（dummy 驱动 + 真事件泵）：L 进装配 Lab → out-anim 期旧屏仍在 +
输入屏蔽 + 黑罩渐显 → out 收口切 lab → in-anim 滑入 + 渐亮 → idle 归位；
无资产游戏直切回归钉；截图留痕（docs/assets/uat_a4/——截图子门禁）。"""

from __future__ import annotations

import pygame
import pytest

from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.main import create_game, run_frame
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SHOT_DIR = "docs/assets/uat_a4"
_REAL_ROOT = default_pack_root()


@pytest.fixture()
def screen() -> pygame.Surface:
    pygame.init()
    surface = pygame.display.set_mode(SCREEN_SIZE)
    pygame.display.set_caption("PyMC2 A4 UAT")
    yield surface
    pygame.quit()


def test_no_asset_direct_switch_regression(screen: pygame.Surface) -> None:
    """无资产回归钉：transition None → 切屏立即生效（逐字节回退口径）。"""
    game = create_game(screen, projection="top", asset_pack=None)
    assert game.screen_transition is None
    run_frame(game, 0.016)
    pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_l))
    run_frame(game, 0.016)
    assert game.screen_state == "mech_lab"  # 无资产直切（不延迟）


@pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")
def test_transition_out_switch_in_journey(screen: pygame.Surface) -> None:
    """真资产过渡旅程：L → out（旧屏在场+屏蔽+渐暗）→ 切 lab → in 滑入 → idle。"""
    assert _REAL_ROOT is not None
    pack = MC2AssetPack.load(_REAL_ROOT)
    game = create_game(screen, projection="top", asset_pack=pack)
    transition = game.screen_transition
    assert transition is not None and transition.has_clips  # mcl_mm.fit 剪辑注入
    run_frame(game, 0.016)  # 基线帧
    pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_l))
    run_frame(game, 0.016)  # 触发 out-anim
    assert transition.active and transition.phase == "out"
    assert game.screen_state == "battle"  # 旧屏未切（mainmenu.cpp:479 时序）
    run_frame(game, 0.15)  # out 中段
    assert transition.dim_alpha() > 0  # 黑罩渐显在场
    assert transition.offset()[1] < 0.0  # 屏内容上滑位移在场（out PosY 0→-550）
    pygame.image.save(game.screen, f"{SHOT_DIR}/a4_out_mid.png")  # 旧屏滑出+渐暗（uat 目检面）
    pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_l))
    run_frame(game, 0.016)  # 过渡期输入屏蔽（官方 isAnimating 语义）
    assert game.screen_state == "battle"
    # out 收口 → 切 lab（0.3s 总时长，0.15 已过）
    switched = False
    for _ in range(40):
        run_frame(game, 0.016)
        if game.screen_state == "mech_lab":
            switched = True
            break
    assert switched, "out 收口未切屏"
    # in-anim 滑入中段截图（黑罩渐显 + 位移在场——uat 目检面）
    if transition.active and transition.phase == "in":
        run_frame(game, 0.1)
        pygame.image.save(game.screen, f"{SHOT_DIR}/a4_in_mid.png")
        assert transition.dim_alpha() > 0
    # in 收口（0.66s）→ idle 归位
    for _ in range(60):
        run_frame(game, 0.016)
        if not transition.active:
            break
    assert not transition.active and game.screen_state == "mech_lab"
    assert transition.dim_alpha() == 0 and transition.offset() == (0.0, 0.0)
    pygame.image.save(game.screen, f"{SHOT_DIR}/a4_settled.png")
