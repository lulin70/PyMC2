"""R12 平衡修复钉测（用户裁决 C 双修——「战役始终失败」根因）：

- A 起始名册官方 3 台直源（mc2_01.fit ``b PlayerPart = TRUE`` ×3 + compbas.csv
  武器表——Werewolf=Large Laser / Bushwacker=PPC、AC10；PyMC2 刻度 PPC 25 基准
  × 官方 dmg 比例）；
- B 敌方 ABL 分波激活（``ul SquadNum`` 透传链 mission_fit → EnemyUnitSpec →
  AiCommander.squad_map——同组任一接触 → 整组激活 latch，跨组独立；官方
  patrol1/2/3 触发器分组语义）。
"""

from __future__ import annotations

from pathlib import Path

from pymc2.domain.entities.mech import Faction, Mech, Weapon
from pymc2.infrastructure.mc2_assets import CHASSIS_SPRITE_NAMES
from pymc2.infrastructure.mission_fit import parse_mission_fit
from pymc2.infrastructure.mission_pak import load_mission_fit
from pymc2.services.ai_commander import AiCommander
from pymc2.services.battle_service import BattleService
from pymc2.services.campaign_state import PLAYER_AC10, PLAYER_LLASER, PLAYER_PPC, start_campaign
from pymc2.services.mission_chain import EnemyUnitSpec, MissionChain

# ------------------------------------------------------------------ R12-A 名册直源


class TestRosterOfficialThree:
    """起始名册 = 官方 mc2_01.fit 玩家 lance（Werewolf + Bushwacker×2）。"""

    def test_start_campaign_has_three_mechs(self) -> None:
        state = start_campaign()
        assert [m.id for m in state.roster] == ["px-01", "px-02", "px-03"]
        assert all(m.pilot is not None for m in state.roster)

    def test_weapon_specs_match_compbas_scale(self) -> None:
        """武器数值直源：llaser14/ppc25/ac10（PPC 25 基准 × compbas dmg 比例）。"""
        assert PLAYER_LLASER == ("llaser", 14, 420.0, 1.8)  # 官方 dmg 4/7 比例
        assert PLAYER_PPC == ("ppc", 25, 420.0, 2.0)  # 官方 dmg 7/7 基准
        assert PLAYER_AC10 == ("ac10", 21, 400.0, 2.5)  # 官方 dmg 6/7 比例

    def test_roster_weapons_assigned(self) -> None:
        state = start_campaign()
        assert state.roster[0].weapon.name == "llaser"  # Werewolf = Large Laser
        assert state.roster[1].weapon.name == "ppc"  # Bushwacker = PPC
        assert state.roster[2].weapon.name == "ac10"  # Bushwacker = AC10
        for mech, spec in zip(state.roster, (PLAYER_LLASER, PLAYER_PPC, PLAYER_AC10), strict=False):
            assert (mech.weapon.damage, mech.weapon.range_px, mech.weapon.cooldown_s) == (
                spec[1],
                spec[2],
                spec[3],
            )

    def test_chassis_sprite_mapping_official(self) -> None:
        """渲染映射官方口径：px-01→werewolf、px-02/03→bushwacker、hire 回退 madcat。"""
        assert CHASSIS_SPRITE_NAMES["px-01"] == "werewolf"
        assert CHASSIS_SPRITE_NAMES["px-02"] == "bushwacker"
        assert CHASSIS_SPRITE_NAMES["px-03"] == "bushwacker"
        assert CHASSIS_SPRITE_NAMES["px"] == "madcat"


# ------------------------------------------------------------------ R12-B SquadNum 透传


_FIT_TEXT = """[MissionSettings]
st MissionName = test
[Part1]
ul ObjectNumber = 2
c TeamID = 1
st CSVFile = Hunchback
f PositionX = 1000.0
f PositionY = 2000.0
ul SquadNum = 8
[Part2]
ul ObjectNumber = 2
c TeamID = 1
st CSVFile = Urbanmech
f PositionX = 3000.0
f PositionY = 4000.0
[Part3]
ul ObjectNumber = 2
c TeamID = 0
b PlayerPart = TRUE
f PositionX = 500.0
f PositionY = 500.0
ul SquadNum = 2
"""


class TestSquadNumPassthrough:
    """``ul SquadNum`` 直源透传：mission_fit / mission_pak 双解析器 + 编制规格。"""

    def test_mission_fit_parses_squad(self, tmp_path: Path) -> None:
        fit = tmp_path / "mc2_x1.fit"
        fit.write_text(_FIT_TEXT, encoding="ascii")
        parsed = parse_mission_fit(fit)
        assert parsed is not None
        squads = {part.csv_name: part.squad for part in (*parsed.allies, *parsed.enemies)}
        assert squads["Hunchback"] == 8  # 敌方编组
        assert squads["Urbanmech"] == 0  # 未编组（单机独立激活）
        assert squads["unit-3"] == 2  # 玩家组号照读（官方 Part1 SquadNum=2 实证）

    def test_mission_pak_fit_parses_squad_num(self, tmp_path: Path) -> None:
        fit = tmp_path / "mission.fit"
        fit.write_text(_FIT_TEXT, encoding="ascii")
        parts = load_mission_fit(fit)
        by_index = {part.part_index: part.squad_num for part in parts}
        assert by_index[1] == 8 and by_index[2] == 0 and by_index[3] == 2

    def test_enemy_unit_spec_squad_default_zero(self) -> None:
        assert EnemyUnitSpec("ex-01", (10, 10)).squad == 0

    def test_official_enemies_carry_wave(self, tmp_path: Path) -> None:
        """MissionChain._official_enemies 分波 = 官方世界坐标聚类波次号（R13-A——
        官方 SquadNum 每台唯一无分组信息，mc2_01 实测；abl patrol 区域触发近似）。"""
        fit = tmp_path / "mc2_x1.fit"
        fit.write_text(_FIT_TEXT, encoding="ascii")
        parsed = parse_mission_fit(fit)
        assert parsed is not None

        class _StubAssets:
            root = None  # 无 Objects 档案 → profile 回退缺省口径

            def mission_fit(self, _name: str) -> object:
                return parsed

        specs = MissionChain(assets=_StubAssets())._official_enemies("mc2_x1")
        assert specs is not None
        # 两台敌方坐标 (1000,2000)/(3000,4000) 距离 2828 > 1024 → 两簇
        assert [spec.squad for spec in specs] == [1, 2]


# ------------------------------------------------------------------ R12-B 组级激活 latch


def _squad_battle() -> BattleService:
    """三敌（组 8×2 + 组 9×1）+ 单玩家战局（接触半径 300px 兜底——武器短射程）。"""
    service = BattleService()
    for unit_id, _squad, x, y in (
        ("e1", 8, 300.0, 0.0),  # 与玩家距离 300 ≤ 接触半径 → 触点
        ("e2", 8, 450.0, 450.0),  # 同组未接触（636px）
        ("e3", 9, 900.0, 900.0),  # 跨组未接触（1273px）
    ):
        mech = Mech(unit_id, Faction.ENEMY, x, y, weapon=Weapon("mg", 2, 100.0, 0.5))
        service.add_mech(mech)
    service.add_mech(Mech("px-01", Faction.PLAYER, 0.0, 0.0, weapon=Weapon("llaser", 14, 420.0, 1.8)))
    return service


class TestSquadGroupActivation:
    """组级共享 latch：同组任一接触 → 整组激活；跨组独立；未编组单机独立。"""

    def test_contact_activates_whole_squad(self) -> None:
        battle = _squad_battle()
        commander = AiCommander(Faction.ENEMY, defensive=True)
        commander.squad_map = {"e1": 8, "e2": 8, "e3": 9}
        ordered = {order.unit_ids[0] for order in commander.propose(battle)}
        assert ordered == {"e1", "e2"}  # 组 8 整组激活；组 9 未接触不激活

    def test_group_latch_persists_after_contact_breaks(self) -> None:
        battle = _squad_battle()
        commander = AiCommander(Faction.ENEMY, defensive=True)
        commander.squad_map = {"e1": 8, "e2": 8, "e3": 9}
        assert commander.propose(battle)  # 首触激活
        player = battle.mechs["px-01"]
        player.x, player.y = 2000.0, 2000.0  # 全员脱离接触
        ordered = {order.unit_ids[0] for order in commander.propose(battle)}
        assert ordered == {"e1", "e2"}  # latch：激活不回退

    def test_cross_group_independent(self) -> None:
        battle = _squad_battle()
        commander = AiCommander(Faction.ENEMY, defensive=True)
        commander.squad_map = {"e1": 8, "e2": 8, "e3": 9}
        commander._is_activated(battle.mechs["e1"], battle)
        assert commander._is_activated(battle.mechs["e2"], battle) is True  # 同组共享
        assert commander._is_activated(battle.mechs["e3"], battle) is False  # 跨组独立

    def test_unsquashed_unit_activates_alone(self) -> None:
        battle = _squad_battle()
        commander = AiCommander(Faction.ENEMY, defensive=True)  # squad_map 空 = R7 存量口径
        ordered = {order.unit_ids[0] for order in commander.propose(battle)}
        assert ordered == {"e1"}  # 仅触点单位激活

    def test_empty_squad_map_matches_r7_behavior(self) -> None:
        """squad_map 缺省空表 → 未编组路径逐字节等价 R7（回归红线）。"""
        battle = _squad_battle()
        commander = AiCommander(Faction.ENEMY, defensive=True)
        assert commander.squad_map == {}
        assert commander._is_activated(battle.mechs["e1"], battle) is True
        assert commander._is_activated(battle.mechs["e2"], battle) is False


def test_squad_map_latch_key_never_regresses() -> None:
    """组键 latch 与单机键不串：激活记录按组号聚合（防同 id 多组语义漂移）。"""
    battle = _squad_battle()
    commander = AiCommander(Faction.ENEMY, defensive=True)
    commander.squad_map = {"e1": 8, "e2": 8, "e3": 9}
    commander.propose(battle)
    assert commander._activated == {"squad:8"}  # 仅触发的组 8 入 latch
