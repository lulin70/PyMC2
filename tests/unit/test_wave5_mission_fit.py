"""波5 官方任务 .fit 单测：mission_fit.py 解析（[Part N]/[MissionSettings]/
[Cameras] 直源）+ mission_chain 官方编制注入（Vehicle 分派/Damage 扣减/回退）。

合成 fixture（FITini 文本现场生成）零官方资产入库；真资产定向测试 skipif
门控（CI 无资产跳过）。"""

from __future__ import annotations

from pathlib import Path

import pytest

from pymc2.domain.entities.mech import Faction
from pymc2.domain.entities.vehicle import Vehicle
from pymc2.infrastructure.campaign_fit import CampaignDef, GroupDef
from pymc2.infrastructure.campaign_fit import MissionDef as CampaignMissionDef
from pymc2.infrastructure.mission_fit import MissionFitDef, parse_mission_fit
from pymc2.services.campaign_state import CampaignState
from pymc2.services.mission_chain import EnemyUnitSpec, MissionChain, MissionDef

_ENEMY_FACTION = Faction.ENEMY

_SYNTHETIC_FIT = """FITini
[MissionSettings]
st MissionName = "mc2_99"
l ResourcePoints = 22000
f DropWeightLimit = 190.000000
ul IsSinglePlayer = 1

[Cameras]
f LightDirPitch = 50.000000
f LightDirYaw = 11.000000
uc DayLightRed = 255
uc DayLightGreen = 255
uc DayLightBlue = 225
uc NightLightRed = 64
uc NightLightGreen = 64
uc NightLightBlue = 64
f DayToNightTime = -1.000000

[Part1]
ul ObjectNumber = 45
b PlayerPart = TRUE
c TeamID = 0
f PositionX = 2496.000244
f PositionY = -1941.333618
f Rotation = 180.000000
f Damage = 0.000000
st ObjectProfile = "PM207300"
st CSVFile = "Werewolf"

[Part2]
c TeamID = 1
f PositionX = 1000.000000
f PositionY = -4000.000000
f Rotation = 0.000000
f Damage = 0.250000
st ObjectProfile = "pv20500"
st CSVFile = "Centipede"

[Part3]
c TeamID = 1
f PositionX = 3000.000000
f PositionY = -1000.000000
f Rotation = 90.000000
f Damage = 0.000000
st ObjectProfile = "PM101100"
st CSVFile = "UrbanMech"
"""


@pytest.fixture()
def fit_path(tmp_path: Path) -> Path:
    path = tmp_path / "mc2_99.fit"
    path.write_text(_SYNTHETIC_FIT, encoding="ascii")
    return path


class TestParseMissionFit:
    """parse_mission_fit：编制/元数据/光照/坐标归一化直源。"""

    def test_roster_and_meta(self, fit_path: Path) -> None:
        """敌我分派（TeamID 0/1）+ 元数据（ResourcePoints/DropWeightLimit）。"""
        fit = parse_mission_fit(fit_path)
        assert fit is not None
        assert fit.name == "mc2_99"
        assert fit.resource_points == 22000
        assert fit.drop_weight_limit == 190.0
        assert len(fit.allies) == 1 and len(fit.enemies) == 2
        assert fit.allies[0].csv_name == "Werewolf"
        assert fit.enemies[0].csv_name == "Centipede" and fit.enemies[0].is_vehicle  # pv* → 载具
        assert fit.enemies[1].csv_name == "UrbanMech" and not fit.enemies[1].is_vehicle

    def test_tile_normalization(self, fit_path: Path) -> None:
        """bbox 线性归一化：极值落域边界（6/30），中间点按比例。"""
        fit = parse_mission_fit(fit_path)
        assert fit is not None
        tiles = [p.tile for p in fit.allies + fit.enemies]
        xs = [t[0] for t in tiles]
        assert min(xs) == 6 and max(xs) == 30  # bbox 端点钉边界
        assert all(6 <= t[1] <= 30 for t in tiles)

    def test_damage_ratio(self, fit_path: Path) -> None:
        """官方 Damage 比例直读（0.25 → hull 75 口径入链）。"""
        fit = parse_mission_fit(fit_path)
        assert fit is not None
        assert fit.enemies[0].damage == 0.25 and fit.enemies[1].damage == 0.0

    def test_lighting(self, fit_path: Path) -> None:
        """[Cameras] 光照直读（pitch/yaw/昼/夜 RGB——A5 同语义字段）。"""
        fit = parse_mission_fit(fit_path)
        assert fit is not None and fit.lighting is not None
        assert fit.lighting.light_pitch == 50.0 and fit.lighting.light_yaw == 11.0
        assert fit.lighting.day_rgb == (255, 255, 225)
        assert fit.lighting.night_rgb == (64, 64, 64)

    def test_missing_sections(self, tmp_path: Path) -> None:
        """缺 MissionSettings/Part 段 → None（回退程序化编制口径）。"""
        empty = tmp_path / "empty.fit"
        empty.write_text("FITini\n[Cameras]\nf LightDirPitch = 50.0\nFITend", encoding="ascii")
        assert parse_mission_fit(empty) is None
        assert parse_mission_fit(tmp_path / "missing.fit") is None


class _StubAssets:
    """mission_fit 注入桩（链路集成测试——零资产依赖）。"""

    def __init__(self, fit: MissionFitDef | None) -> None:
        self._fit = fit

    def mission_fit(self, mission_name: str) -> MissionFitDef | None:
        return self._fit


class TestMissionChainOfficialRoster:
    """mission_chain 官方编制注入：start_mission 敌方入场直读。"""

    def test_official_enemies_injection(self, fit_path: Path) -> None:
        """官方编制入场：敌方数/官方名 unit_id/Vehicle 分派/Damage→hull 扣减。"""
        fit = parse_mission_fit(fit_path)
        assert fit is not None
        tree = CampaignDef(
            name_id=1,
            cbills=80000,
            final_video="",
            groups=[
                GroupDef(
                    number_to_complete=1,
                    mission_count=1,
                    operation_file="mcl_cm_opplayer.fit",
                    video="",
                    tune=0,
                    pre_video="",
                    abl_script="NONE",
                    missions=[
                        CampaignMissionDef(
                            file_name="mc2_99",
                            mandatory=True,
                            purchase_file="purchase_All",
                            hidden=False,
                            video_override="",
                            play_logistics=False,
                            play_salvage=True,
                            play_pilot_promotion=True,
                            play_purchasing=True,
                            play_selection=False,
                        )
                    ],
                )
            ],
        )
        chain = MissionChain(tree=tree, assets=_StubAssets(fit))  # 缺省 MISSION_CHAIN（rp 基准档位源）
        state = CampaignState(campaign_id="wave5")
        state.roster = []  # 无名册（敌方编制取证单一面）
        service = chain.start_mission(state)
        enemies = [m for m in service.mechs.values() if m.faction is _ENEMY_FACTION]
        assert len(enemies) == 2
        ids = {m.id for m in enemies}
        assert "centipede-01" in ids and "urbanmech-02" in ids  # 官方 CSVFile 名显形
        vehicles = [m for m in enemies if isinstance(m, Vehicle)]
        assert len(vehicles) == 1 and vehicles[0].id == "centipede-01"
        assert vehicles[0].hp == 75.0  # Damage 0.25 → hull 75 扣减

    def test_fallback_without_assets(self) -> None:
        """无 assets/官方缺件 → 程序化编制回退（B2 口径逐字节）。"""
        missions = (MissionDef(mission_id="m1", title="t", rp_reward=25, enemies=(EnemyUnitSpec("ex-01", (18, 10)),)),)
        chain = MissionChain(missions=missions, assets=_StubAssets(None))
        state = CampaignState(campaign_id="wave5")
        state.roster = []
        service = chain.start_mission(state)
        enemies = [m for m in service.mechs.values() if m.faction is _ENEMY_FACTION]
        assert len(enemies) == 1 and enemies[0].id == "ex-01"  # 程序化回退
