"""W9 M5 表现扩展单测（W9_TEST_PLAN §2.4：U24-U30，7 例）。

2.21 16 朝向（16 桶均匀/相邻桶回退/W5 DOD 复测）+ 2.20 Fall 倒地（时序状态机/
双路径）+ 2.30 载具炮塔朝向（8 向梯形/炮塔条独立/资产回退）+ U30 UV 重心采样
（2.34 三角判别 + 基线对照）。真 .ase/TGA 零入库——fixture 走 helpers.ase_fixture。
40 单位帧预算复测由 e2e W5 E3（行走帧管线）+ 集成 I7（批 C 满载）分摊（FR-D2）。
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from pathlib import Path

import pygame
import pytest

from helpers.ase_fixture import (
    STATIC_CARD_COLOR,
    write_arrow_ase,
    write_arrow_texture,
    write_static_card,
    write_walk_ase,
)
from pymc2.domain.entities.mech import (
    FALL_DURATION_S,
    FALL_ROTATION_DEG,
    FALL_SINK_PX,
    HEADING_STEPS,
    Faction,
    Mech,
    Weapon,
    heading_bucket,
)
from pymc2.domain.entities.turret import Turret
from pymc2.domain.entities.vehicle import VEHICLE_HEADING_STEPS, Vehicle
from pymc2.infrastructure.mc2_assets import MC2AssetPack
from pymc2.infrastructure.mesh_render import (
    UV_MODE_BARYCENTRIC,
    UV_MODE_SINGLE,
    _face_color,
    nearest_heading_frame,
    uv_mode,
)
from pymc2.presentation.renderer import (
    WINDOW_HEIGHT_PX,
    WINDOW_WIDTH_PX,
    Renderer,
    turret_barrel_end,
    vehicle_body_polygon,
)
from pymc2.services.battle_service import BattleService


class StaticRng:
    """固定随机源（恒命中）：击毁链路确定性可回归。"""

    def __init__(self, value: float) -> None:
        self.value = value

    def random(self) -> float:
        return self.value

    def uniform(self, a: float, b: float) -> float:
        return (a + b) / 2


@pytest.fixture()
def screen() -> Iterator[pygame.Surface]:
    pygame.init()
    try:
        yield pygame.display.set_mode((WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX))
    finally:
        pygame.quit()


def _kill_service() -> tuple[BattleService, Mech]:
    """击毁战局：px-01 恒命中击毁 ex-01（射程内直射，部位结算确定性）。"""
    service = BattleService(rng=StaticRng(0.0))
    service.add_mech(Mech("px-01", Faction.PLAYER, 300.0, 336.0, weapon=Weapon("ppc", 500, 400.0, 0.0)))
    enemy = Mech("ex-01", Faction.ENEMY, 592.0, 336.0, weapon=Weapon("mlaser", 15, 360.0, 2.5))
    service.add_mech(enemy)
    return service, enemy


class TestHeadingSixteenBuckets:
    """U24：16 桶均匀 + 相邻桶回退（2.21 DOD 无跳帧口径）。"""

    def test_u24_sixteen_buckets_uniform_distribution(self) -> None:
        """360° → 16 桶均匀分布：22.5° 扇区逐一命中，全桶覆盖无空洞。"""
        assert HEADING_STEPS == 16
        hits: set[int] = set()
        for deg in range(0, 360):
            rad = math.radians(deg)
            bucket = heading_bucket(math.sin(rad), -math.cos(rad))
            hits.add(bucket)
            expected = int(math.floor((deg + 11.25) / 22.5)) % 16
            assert bucket == expected  # 等分扇区量化
        assert hits == set(range(16))  # 16 桶全覆盖（均匀无跳帧）

    def test_u24_missing_bucket_nearest_neighbor_fallback(self) -> None:
        """官方帧缺失桶 → 环形最近可用桶回退；空帧集 None；全量帧集与取模等价。"""
        frames = tuple(pygame.Surface((1, 1)) for _ in range(8))  # 部分帧集（防御路径）
        assert nearest_heading_frame(frames, 0) is frames[0]  # 精确桶直取
        assert nearest_heading_frame(frames, 8) is frames[7]  # 环形左邻先试
        assert nearest_heading_frame(frames, 15) is frames[0]  # 右邻回绕 0
        assert nearest_heading_frame((), 3) is None  # 空帧集 → 调用方回退静态卡
        full = tuple(pygame.Surface((1, 1)) for _ in range(HEADING_STEPS))
        assert all(nearest_heading_frame(full, heading) is full[heading] for heading in range(HEADING_STEPS))


class TestW5DodRecheck:
    """U25：W5 DOD 复测——静止恒等（回归钉）+ 相位烘焙桶数同步。"""

    @pytest.fixture()
    def walk_pack(self, tmp_path: Path) -> MC2AssetPack:
        root = tmp_path / "u25"
        write_walk_ase(root / "Data" / "TGL" / "MadcatWalk.ase")
        write_arrow_ase(root / "Data" / "TGL" / "MadCat.ase")
        write_arrow_texture(root / "Data" / "TGL" / "128" / "MadcatRGB.tga")
        pack = MC2AssetPack.load(root)
        assert pack is not None
        return pack

    def test_u25_walk_phase_bake_bucket_sync(self, walk_pack: MC2AssetPack) -> None:
        """相位烘焙桶数同步：walk 相位组 × 16 桶帧全量；16 桶选帧全命中可辨。"""
        assert walk_pack.scaled_mech_walk_sprite("px-04", 0, 0, 32) is not None  # lazy bake 暖机（px→madcat 回退）
        phases = walk_pack._ase_walk_phases["madcatwalk"]
        assert phases is not None
        assert len(phases) == 8  # WALK_PHASE_COUNT（stem 缓存口径不变）
        assert all(len(frames) == HEADING_STEPS for frames in phases)  # 桶数同步 16
        seen = {
            pygame.image.tobytes(walk_pack.scaled_mech_walk_sprite("px-04", heading, 0, 32), "RGBA")
            for heading in range(HEADING_STEPS)
        }
        assert None not in seen and len(seen) >= 4  # 16 桶全命中（fixture 4 可辨相位组）

    def test_u25_static_identity_with_walk_pack(
        self, tmp_path: Path, walk_pack: MC2AssetPack, screen: pygame.Surface
    ) -> None:
        """静止恒等（W5 回归钉 16 桶复测）：walk 资产在场，静止渲染与无 Walk 包逐字节一致
        （top/isometric 双投影）。40 单位预算由 e2e W5 E3 分摊。"""

        def render(pack: MC2AssetPack, projection: str) -> bytes:
            surface = pygame.Surface(screen.get_size())
            service = BattleService()
            mech = Mech("px-01", Faction.PLAYER, 300.0, 300.0, weapon=Weapon("ppc", 25, 420.0, 2.0))
            service.add_mech(mech)
            Renderer(surface, asset_pack=pack, projection=projection).render(service, 0.0, 0.0)
            return pygame.image.tobytes(surface, "RGB")

        static_root = tmp_path / "u25-static"
        write_arrow_ase(static_root / "Data" / "TGL" / "MadCat.ase")
        write_arrow_texture(static_root / "Data" / "TGL" / "128" / "MadcatRGB.tga")
        static_pack = MC2AssetPack.load(static_root)
        assert static_pack is not None
        for projection in ("top", "isometric"):
            assert render(walk_pack, projection) == render(static_pack, projection)  # 静止不进行走帧分支


class TestFallDeathAnimation:
    """U26：Fall 时序状态机（击毁 → ≥1s → 残骸+火焰链路）。"""

    def test_u26_fall_state_machine_duration_and_close(self) -> None:
        """击毁 → falling ≥1s（0.5s 中点推进、1.0s 收口）→ 残骸终态。"""
        assert FALL_DURATION_S == 1.0  # DOD ≥1s
        service, enemy = _kill_service()
        assert service.fire_at("px-01", "ex-01") is True
        assert service.projectiles  # 弹丸在飞（击毁在弹着帧结算）
        for _ in range(40):
            service.tick(0.05)
            if not service.projectiles:
                break
        assert enemy.alive is False and enemy.falling is True  # destroy 咽喉置位
        enemy.tick(0.5)
        assert enemy.falling is True and enemy.fall_progress == pytest.approx(0.5)
        enemy.tick(0.5)
        assert enemy.falling is False and enemy.fall_progress is None  # ≥1s 收口 → 残骸
        enemy.tick(0.5)  # 收口后 tick 幂等（残骸终态）
        assert enemy.falling is False

    def test_u26_fall_render_toggle_wreck_identity(self, screen: pygame.Surface) -> None:
        """渲染开关（注入式激活）：默认关 → 击毁即残骸（存量像素恒等）；开启 → 倒地渲染。"""

        def pixel_at(fall_enabled: bool, advance: float) -> tuple[int, int, int]:
            service, enemy = _kill_service()
            service.fire_at("px-01", "ex-01")
            for _ in range(40):
                service.tick(0.05)
                if not service.projectiles:
                    break
            service.tick(advance)
            renderer = Renderer(screen)
            renderer.fall_enabled = fall_enabled
            renderer.render(service, 0.0, 0.0)
            return screen.get_at((588, 330))[:3]  # 残骸中心右偏上（避开 X 裂纹对角线，m3 同款）

        assert pixel_at(False, 0.0) == (60, 60, 66)  # 默认关：击毁即残骸（W7 钉口径）
        assert pixel_at(True, 0.0) == (210, 70, 60)  # 开启：倒地机体（阵营色程序化）
        assert pixel_at(True, 1.0) == (60, 60, 66)  # ≥1s 收口 → 残骸（链路零改动）


class TestFallDualPath:
    """U27：mesh_render/精灵路径（资产命中）与程序化路径（缺失）各自正确。"""

    @staticmethod
    def _fall_render(screen: pygame.Surface, pack: MC2AssetPack | None, progress: float) -> pygame.Surface:
        service = BattleService()
        mech = Mech("px-04", Faction.PLAYER, 300.0, 300.0, weapon=Weapon("ppc", 25, 420.0, 2.0))
        mech.take_damage(10_000)
        mech.begin_fall()
        mech.fall_elapsed_s = FALL_DURATION_S * progress  # 直接注入进度（不收口）
        service.add_mech(mech)
        renderer = Renderer(screen, asset_pack=pack)
        renderer.fall_enabled = True
        renderer.render(service, 0.0, 0.0)
        return screen

    def test_u27_sprite_path_with_asset(self, tmp_path: Path, screen: pygame.Surface) -> None:
        """资产命中（静态卡）：旋转 45° 菱形角越过存活矩形顶缘（旋转+沉降可测）。"""
        root = tmp_path / "u27"
        write_static_card(root / "Data" / "TGL" / "128" / "MadCat.tga")
        pack = MC2AssetPack.load(root)
        assert pack is not None
        surface = self._fall_render(screen, pack, 0.5)  # angle 45° / sink 6px
        # 存活精灵顶缘 sy−32=268；45° 旋转角点纵向外扩 √2·32≈45 → sy−39≈261 处见卡色
        column = [surface.get_at((300, y))[:3] for y in range(258, 266)]
        assert any(pixel == STATIC_CARD_COLOR[:3] for pixel in column)
        assert surface.get_at((300, 300))[:3] == STATIC_CARD_COLOR[:3]  # 精灵路径（非残骸色）

    def test_u27_procedural_path_without_assets(self, screen: pygame.Surface) -> None:
        """无资产：阵营色方块绕底部角点倾倒（W9 D4 返工——中心旋转对方块因对称
        不可辨，退役）。0.5 进度：旋转后机体中心可辨且越出站位左缘；1.0 进度：
        躺倒于角点西侧地面（站位中心已空，倾倒观感成立）。"""
        surface = self._fall_render(screen, None, 0.5)  # angle 45° / sink 6px
        # 枢轴 = 底右角点 (312, 318)；45° 旋转后机体中心 ≈ (295, 318)
        assert surface.get_at((295, 318))[:3] == (70, 130, 230)  # 阵营色（程序化路径）
        column = [surface.get_at((282, y))[:3] for y in range(306, 330)]
        assert any(pixel == (70, 130, 230) for pixel in column)  # 倾倒越出站位左缘（288）
        lying = self._fall_render(screen, None, 1.0)  # angle 90° / sink 12px
        assert lying.get_at((300, 336))[:3] == (70, 130, 230)  # 躺倒于枢轴西侧地面
        assert lying.get_at((300, 300))[:3] != (70, 130, 230)  # 站位中心已空（倒地可辨）

    def test_u27_fall_constants(self) -> None:
        """程序化口径常量：旋转 90° + 沉降幅度（设计 M5）。"""
        assert FALL_ROTATION_DEG == 90.0 and FALL_SINK_PX == 12.0


class TestVehicleTurretHeading:
    """U28：车体 8 向方位标识均匀 + 炮塔条独立于车体。"""

    def test_u28_body_polygon_eight_directions_uniform(self) -> None:
        """车体梯形 8 向均匀：相邻向互异、对向鼻尖符号翻转（45°/步）。"""
        assert VEHICLE_HEADING_STEPS == 8
        shapes = {
            heading: tuple(round(v, 6) for point in vehicle_body_polygon(12, heading) for v in point)
            for heading in range(VEHICLE_HEADING_STEPS)
        }
        assert len(set(shapes.values())) == 8  # 8 向均匀互异
        north = vehicle_body_polygon(12, 0)
        south = vehicle_body_polygon(12, 4)
        assert north[0][1] < 0 < south[0][1]  # 鼻尖 −y（北）↔ +y（南）对向翻转
        east = vehicle_body_polygon(12, 2)
        assert east[0][0] > 0  # 东向鼻尖 +x

    def test_u28_turret_barrel_independent_of_body(self) -> None:
        """炮塔条 16 桶独立：车体朝东、炮塔条朝北（两端点方向互异）。"""
        vehicle = Vehicle("ev-01", Faction.PLAYER, 0.0, 0.0)
        vehicle.heading = 2  # 车体东
        vehicle.turret_heading = 0  # 炮塔条北
        body_east = vehicle_body_polygon(12, vehicle.heading)
        barrel_north = turret_barrel_end(12, vehicle.turret_heading)
        assert body_east[0][0] > 0 and barrel_north[0] == pytest.approx(0.0, abs=1e-6)
        assert barrel_north[1] < 0  # 条端点指北（−y），与车体方向独立
        assert turret_barrel_end(12, 4)[0] > 0  # 条 16 桶独立量化（东 = +x）

    def test_u28_battle_updates_vehicle_and_turret_headings(self) -> None:
        """战斗层接线：静止攻击 → 载具车体 8 桶（//2 折算）+ 炮塔条 16 桶；
        炮塔实体仅炮塔条转动（车体固定不消费）。"""
        service = BattleService(rng=StaticRng(0.0))
        vehicle = Vehicle("ev-01", Faction.PLAYER, 0.0, 0.0, weapon=Weapon("ac", 10, 400.0, 0.0))
        turret = Turret("et-01", Faction.ENEMY, 200.0, 0.0, weapon=Weapon("ac", 10, 400.0, 0.0))
        service.add_mech(vehicle)
        service.add_mech(turret)
        vehicle.attack_target_id = "et-01"
        turret.attack_target_id = "ev-01"
        service.tick(0.05)
        assert vehicle.heading == heading_bucket(200.0, 0.0) // (HEADING_STEPS // VEHICLE_HEADING_STEPS) == 2
        assert vehicle.turret_heading == heading_bucket(200.0, 0.0) == 4
        assert turret.turret_heading == heading_bucket(-200.0, 0.0) % HEADING_STEPS == 12  # 西
        assert turret.heading == 0  # 固定工事车体不转


class TestVehicleAssetFallback:
    """U29：官方 TGA 命中 blit / 缺失程序化梯形（D6 降级口径）。"""

    def test_u29_tga_hit_blits_sprite(self, tmp_path: Path, screen: pygame.Surface) -> None:
        """TGA 命中：_unit_sprite 返回缩放帧，blit 覆盖程序化梯形（存量链零改动）。"""
        root = tmp_path / "u29-hit"
        write_static_card(root / "Data" / "TGL" / "128" / "Storm.tga", (90, 110, 130))
        pack = MC2AssetPack.load(root)
        assert pack is not None
        service = BattleService()
        service.add_mech(Vehicle("ev-01", Faction.ENEMY, 300.0, 300.0))
        renderer = Renderer(screen, asset_pack=pack)
        assert renderer._unit_sprite(service.mechs["ev-01"]) is not None
        renderer.render(service, 0.0, 0.0)
        assert screen.get_at((300, 300))[:3] == (90, 110, 130)  # TGA blit（非阵营梯形色）

    def test_u29_missing_falls_back_to_trapezoid(self, screen: pygame.Surface) -> None:
        """缺失：程序化 8 向梯形（阵营色 + 方位可辨——车体朝向改渲染互异）。"""
        service = BattleService()
        vehicle = Vehicle("ev-01", Faction.PLAYER, 300.0, 300.0)
        service.add_mech(vehicle)
        renderer = Renderer(screen)
        renderer.render(service, 0.0, 0.0)
        assert screen.get_at((300, 308))[:3] == (70, 130, 230)  # 梯形车尾（中心为炮塔条枢轴）
        vehicle.heading = 2  # 东向
        renderer.render(service, 0.0, 0.0)
        east = pygame.image.tobytes(screen, "RGB")
        vehicle.heading = 0
        renderer.render(service, 0.0, 0.0)
        assert east != pygame.image.tobytes(screen, "RGB")  # 方位标识随朝向可辨


class TestUvBarycentricSampling:
    """U30：UV 三角判别 + 重心插值 + 开关基线对照（2.34）。"""

    TEXTURE_COLORS = {
        (0, 0): (255, 0, 0),  # 红：v=0.75 顶（uv 翻转 py=int((1−v)·2)）
        (1, 0): (255, 255, 255),  # 白
        (0, 1): (0, 0, 255),  # 蓝
        (1, 1): (255, 255, 255),
    }

    @pytest.fixture()
    def texture(self) -> pygame.Surface:
        pygame.init()
        surface = pygame.Surface((2, 2), pygame.SRCALPHA)
        for (px, py), color in self.TEXTURE_COLORS.items():
            surface.set_at((px, py), (*color, 255))
        return surface

    def test_u30_barycentric_differs_from_single_baseline(self, texture: pygame.Surface) -> None:
        """三角 UV 重心插值（默认）vs 单点均值基线：同面三色可测像素差（7 点可预算）。"""
        uvs = ((0.25, 0.25), (0.25, 0.75), (0.75, 0.25))  # 三顶点采样 → 蓝/红/白
        bary = _face_color(uvs, texture, (), 0, 1.0, mode=UV_MODE_BARYCENTRIC)
        single = _face_color(uvs, texture, (), 0, 1.0, mode=UV_MODE_SINGLE)
        assert bary == (146, 109, 219)  # 7 点不透明样本均值（3 蓝 + 1 红 + 3 白）
        assert single == (0, 0, 255)  # 均值 UV 单点 → 蓝（基线）
        assert bary != single  # 像素差可测（2.34 DOD）

    def test_u30_non_triangle_faces_fall_to_single(self, texture: pygame.Surface) -> None:
        """三角判别：非三 UV 面（退化数据）回退单点均值路径（双路径语义）。"""
        uvs = ((0.25, 0.25), (0.25, 0.75), (0.75, 0.25), (0.75, 0.75))
        assert _face_color(uvs, texture, (), 0, 1.0, mode=UV_MODE_BARYCENTRIC) == _face_color(
            uvs, texture, (), 0, 1.0, mode=UV_MODE_SINGLE
        )

    def test_u30_uv_mode_switch(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """开关：缺省 barycentric；env single/barycentric/非法值三态。"""
        assert uv_mode() == UV_MODE_BARYCENTRIC
        monkeypatch.setenv("PYMC2_UV_MODE", "single")
        assert uv_mode() == UV_MODE_SINGLE
        monkeypatch.setenv("PYMC2_UV_MODE", "barycentric")
        assert uv_mode() == UV_MODE_BARYCENTRIC
        monkeypatch.setenv("PYMC2_UV_MODE", "bogus")
        assert uv_mode() == UV_MODE_BARYCENTRIC  # 非法回退缺省
