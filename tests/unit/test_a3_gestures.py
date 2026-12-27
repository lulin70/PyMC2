"""A3 受击/起身 gesture 单测（缺口弥补总方案 A3 波）。

官方口径：gesture 全表（mech.h:97-122——WALK_HIT_B/F、WALK_FALL_B/F、GETUP、
FALLEN_F/B）+ 资产命名实证（MadcatHitFront/Back/Left/Right、FallForward/Backward、
GetUpFront/Back.ase）；register_hit hit_dir 四象限（F-D）→ 轨迹后缀映射。"""

from __future__ import annotations

import pygame
import pytest

from pymc2.domain.entities.mech import HIT_PULSE_S, Faction, Mech, MechLocation
from pymc2.infrastructure.mc2_assets import (
    ASE_FALL_BACKWARD_SUFFIX,
    ASE_FALL_FORWARD_SUFFIX,
    ASE_FALL_SUFFIX_BY_DIR,
    ASE_GETUP_SUFFIX_BY_DIR,
    ASE_HIT_SUFFIX_BY_DIR,
    MC2AssetPack,
    default_pack_root,
)

_REAL_ROOT = default_pack_root()


def _mech() -> Mech:
    return Mech("px-01", Faction.PLAYER, 200.0, 200.0, weapon=None)


class TestGestureSpriteMapping:
    def test_hit_suffix_by_dir(self) -> None:
        """四象限 hit_dir → Hit 轨迹后缀直源（资产命名实证口径）。"""
        assert ASE_HIT_SUFFIX_BY_DIR == {
            "front": "hitfront",
            "back": "hitback",
            "left": "hitleft",
            "right": "hitright",
        }
        # W5 官方 fall 方向直源（mech.cpp:4822-4825）：被背面打 → fallforward
        # （被推前倒）、被正面打 → fallbackward；GETUP 链随 fall 对齐（mech.h:120）。
        assert ASE_FALL_SUFFIX_BY_DIR["back"] == ASE_FALL_FORWARD_SUFFIX
        assert ASE_GETUP_SUFFIX_BY_DIR["back"] == "getupfront"
        assert ASE_FALL_SUFFIX_BY_DIR["front"] == ASE_FALL_BACKWARD_SUFFIX

    @pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")
    def test_real_gesture_frames_hit(self) -> None:
        """真资产 Hit 四向帧命中（64px 缩放画布非空——stem 链 px-01→madcat 实证）。"""
        pygame.init()
        try:
            pygame.display.set_mode((1, 1))
            pack = MC2AssetPack.load(_REAL_ROOT)
            for suffix in ASE_HIT_SUFFIX_BY_DIR.values():
                frame = pack.scaled_mech_gesture_sprite("px-01", 0, 0.5, 64, suffix=suffix)
                assert frame is not None, f"Hit 轨迹未命中: {suffix}"
                assert frame.get_size() == (64, 64)
        finally:
            pygame.quit()

    @pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")
    def test_real_gesture_frames_fall_getup(self) -> None:
        """真资产 Fall 双向 + GetUp 双向帧命中；fall 委托与泛化管线同帧恒等。"""
        pygame.init()
        try:
            pygame.display.set_mode((1, 1))
            pack = MC2AssetPack.load(_REAL_ROOT)
            for suffix in set(ASE_FALL_SUFFIX_BY_DIR.values()) | set(ASE_GETUP_SUFFIX_BY_DIR.values()):
                frame = pack.scaled_mech_gesture_sprite("px-01", 0, 0.5, 64, suffix=suffix)
                assert frame is not None, f"gesture 轨迹未命中: {suffix}"
            fall_delegate = pack.scaled_mech_fall_sprite("px-01", 0, 0.5, 64)
            fall_generic = pack.scaled_mech_gesture_sprite("px-01", 0, 0.5, 64, suffix=ASE_FALL_FORWARD_SUFFIX)
            assert fall_delegate is not None and fall_delegate is fall_generic  # 同缓存同对象
        finally:
            pygame.quit()

    def test_invalid_progress_none(self) -> None:
        """progress 越界/空 kind → None（防御口径）。"""
        pygame.init()
        try:
            pygame.display.set_mode((1, 1))
            pack = MC2AssetPack.load(_REAL_ROOT) if _REAL_ROOT else None
            if pack is None:
                pytest.skip("无资产环境")
            assert pack.scaled_mech_gesture_sprite("px-01", 0, -0.1, 64, suffix="hitfront") is None
            assert pack.scaled_mech_gesture_sprite("px-01", 0, 1.1, 64, suffix="hitfront") is None
        finally:
            pygame.quit()


class TestGestureRenderBranch:
    @pytest.fixture()
    def screen(self) -> pygame.Surface:
        pygame.init()
        return pygame.display.set_mode((320, 240))

    def test_hit_pulse_and_knock_render_safe(self, screen: pygame.Surface) -> None:
        """轻击/击倒/起身三态渲染分支安全（无资产回退站姿——不抛异常）。"""
        from pymc2.main import create_game

        game = create_game(screen, projection="top", asset_pack=None)
        service = game.service
        mech = service.get("px-01")
        assert mech is not None
        mech.register_hit((mech.x, mech.y - 64.0), 10.0)  # 轻击（pulse）
        assert mech.hit_pulse_s > 0.0 and mech.knockdown_progress is None
        game.renderer.render(service, 0.0, 0.0)
        mech.register_hit((mech.x, mech.y - 64.0), 999.0)  # 重击（battle 层掷骰后击倒）
        mech.begin_knockdown()
        assert mech.knock_state == "falling"
        game.renderer.render(service, 0.0, 0.0)
        mech.knock_state = "rising"  # 起身段直接置位（时序推进由 tick 语义管）
        game.renderer.render(service, 0.0, 0.0)

    def test_dead_mech_wreck_not_shadowed_by_pulse(self, screen: pygame.Surface) -> None:
        """A3 缺陷回归钉：register_hit 先置脉冲再判存活——阵亡机体带残余 hit_pulse
        时 gesture 分支不得遮蔽残骸分支（残骸色中心像素在场）。"""
        from pymc2.main import create_game
        from pymc2.presentation.renderer import _WRECK_COLOR

        game = create_game(screen, projection="top", asset_pack=None)
        service = game.service
        mech = service.get("px-01")
        assert mech is not None
        mech.x, mech.y = 220.0, 60.0  # 屏内非 HUD 区采样点（默认出生点超 320×240 屏界，
        # 左下角落战术小地图覆盖区——像素钉采样须避开 UI 层）
        mech.register_hit((mech.x, mech.y - 64.0), 10.0)  # 轻击置脉冲
        assert mech.hit_pulse_s > 0.0
        mech.apply_damage(MechLocation.HEAD, 9999)  # 击毁（脉冲残余 > 0 + alive=False）
        assert not mech.alive and mech.hit_pulse_s > 0.0
        game.renderer.render(service, 0.0, 0.0)
        sx, sy = game.renderer.world_to_screen(mech.x, mech.y, 0.0, 0.0)
        # 采样点避开中心（对角裂纹线过中心，中心恒为描边色）与 HUD 层。
        assert game.screen.get_at((sx + 6, sy))[:3] == _WRECK_COLOR  # 残骸像素未被跳过

    @pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")
    def test_hit_gesture_frame_drawn(self, screen: pygame.Surface) -> None:
        """真资产轻击帧实际 blit（Hit 踉跄帧替代站姿——A3 验收口径）。"""
        from pymc2.main import create_game

        pack = MC2AssetPack.load(_REAL_ROOT)
        game = create_game(screen, projection="top", asset_pack=pack)
        service = game.service
        mech = service.get("px-01")
        assert mech is not None
        mech.register_hit((mech.x, mech.y - 64.0), 10.0)
        assert mech.hit_dir == "front"  # 攻击来自北方（机甲默认朝北）→ HitFront
        progress = (HIT_PULSE_S - mech.hit_pulse_s) / HIT_PULSE_S
        frame = pack.scaled_mech_gesture_sprite(mech.id, mech.heading, progress, 64, suffix="hitfront")
        assert frame is not None  # 帧命中（渲染分支消费同链）
        game.renderer.render(service, 0.0, 0.0)
