"""campaign.fit 官方战役树解析器（B1）。

官方直源：LogisticsMissionInfo.cpp:77-261 ``init``（Data/Campaign/campaign.fit
逐键读取 + 缺省链）+ :263-340 ``readMissionInfo``（任务 fit [MissionSettings]
元数据）+ :785-868 ``setMissionComplete``（进组规则）。

- 组段 ``[Group{i}]``：NumberToComplete/MissionCount/OperationFile/Video/Tune/
  PreVideo/ABLScript；Video 组级必须有（:152 Assert），OperationFile 缺省
  "mcl_cm_opplayer.fit"（:168-172），ABLScript 缺省 "NONE"（:142-146）。
- 任务段 ``[Group{i}Mission{j}]``：FileName 必须（:187-191 Assert）；
  Mandatory/CompletePrevious/Hidden 布尔；PurchaseFile 缺省 "purchase_All"
  （:224-228）；PlayLogistics/PlaySalvage/PlayPilotPromotion/PlayPurchasing
  缺省 true（:232-245）；PlaySelection 缺省 false（:247-250）；
  VideoOverride → 任务级视频覆盖（:217-218）。
- 战役段 ``[Campaign]``：GroupCount 必须（:105-110）；CBills/FinalVideo/NameID。
- 进组规则（:832-857）：完成数 >= NumberToComplete 且全 Mandatory 完成 →
  currentStage++；否则解 Hidden 任务并用 VideoOverride 覆盖组视频。
- TextID 字符串表缺（资产实证 0 命中）：MissionNameUseResourceString=TRUE 时
  官方名不可直源，回退 FileName（mc2_01.fit:1604-1606 实证留痕）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from pymc2.infrastructure.mc2_assets import MC2AssetPack, parse_fit_sections

CAMPAIGN_FIT_RELPATH = Path("Campaign/campaign.fit")  # 相对 Data/（LogisticsMissionInfo.cpp:83 campaignName）
DEFAULT_OPERATION_FILE = "mcl_cm_opplayer.fit"  # LogisticsMissionInfo.cpp:171
DEFAULT_PURCHASE_FILE = "purchase_All"  # LogisticsMissionInfo.cpp:227
DEFAULT_DROP_WEIGHT = 300.0  # readMissionInfo :312-316（官方任务缺省投放吨位）
_DEFAULT_ABL_SCRIPT = "NONE"


@dataclass(frozen=True)
class MissionDef:
    """组内任务定义（[Group{i}Mission{j}]，LogisticsMissionInfo.cpp:179-255 直源）。"""

    file_name: str
    mandatory: bool
    purchase_file: str
    hidden: bool
    video_override: str
    play_logistics: bool
    play_salvage: bool
    play_pilot_promotion: bool
    play_purchasing: bool
    play_selection: bool


@dataclass(frozen=True)
class GroupDef:
    """战役组定义（[Group{i}]，LogisticsMissionInfo.cpp:128-173 直源）。"""

    number_to_complete: int
    mission_count: int
    operation_file: str
    video: str
    tune: int
    pre_video: str
    abl_script: str
    missions: list[MissionDef] = field(default_factory=list)


@dataclass(frozen=True)
class CampaignDef:
    """战役树定义（[Campaign] + 全组，LogisticsMissionInfo.cpp:85-122 直源）。"""

    name_id: int
    cbills: int
    final_video: str
    groups: list[GroupDef] = field(default_factory=list)


def parse_campaign_fit(text: str) -> CampaignDef | None:
    """campaign.fit 文本 → 战役树；[Campaign] 段缺失（非战役文件）→ None。

    组/任务段按 GroupCount/MissionCount 连续编号循环；段缺失与官方一致跳过
    （LogisticsMissionInfo.cpp:133-137/184-190 Assert 后 continue 语义）。
    """
    sections = parse_fit_sections(text)
    campaign = sections.get("Campaign")
    if campaign is None or "GroupCount" not in campaign:
        return None
    group_count = int(campaign["GroupCount"])
    groups: list[GroupDef] = []
    for i in range(group_count):
        group_section = sections.get(f"Group{i}")
        if group_section is None:
            continue  # 官方 :133-137 continue（组仍占位不阻断后续组）
        missions: list[MissionDef] = []
        mission_count = int(group_section.get("MissionCount", 0))
        for j in range(mission_count):
            mission_section = sections.get(f"Group{i}Mission{j}")
            if mission_section is None or "FileName" not in mission_section:
                continue  # 官方 :184-191 continue
            purchase = mission_section.get("PurchaseFile", "")
            missions.append(
                MissionDef(
                    file_name=str(mission_section["FileName"]),
                    mandatory=bool(mission_section.get("Mandatory", False)),
                    purchase_file=str(purchase) if purchase else DEFAULT_PURCHASE_FILE,
                    hidden=bool(mission_section.get("Hidden", False)),
                    video_override=str(mission_section.get("VideoOverride", "")),
                    play_logistics=bool(mission_section.get("PlayLogistics", True)),
                    play_salvage=bool(mission_section.get("PlaySalvage", True)),
                    play_pilot_promotion=bool(mission_section.get("PlayPilotPromotion", True)),
                    play_purchasing=bool(mission_section.get("PlayPurchasing", True)),
                    play_selection=bool(mission_section.get("PlaySelection", False)),
                )
            )
        groups.append(
            GroupDef(
                number_to_complete=int(group_section.get("NumberToComplete", -1)),
                mission_count=mission_count,
                operation_file=str(group_section.get("OperationFile", DEFAULT_OPERATION_FILE))
                or DEFAULT_OPERATION_FILE,
                video=str(group_section.get("Video", "")),
                tune=int(group_section.get("Tune", 0)),
                pre_video=str(group_section.get("PreVideo", "")),
                abl_script=str(group_section.get("ABLScript", _DEFAULT_ABL_SCRIPT)),
                missions=missions,
            )
        )
    return CampaignDef(
        name_id=int(campaign.get("NameID", 0)),
        cbills=int(campaign.get("CBills", 0)),
        final_video=str(campaign.get("FinalVideo", "")),
        groups=groups,
    )


@dataclass(frozen=True)
class MissionSettingsInfo:
    """任务元数据（任务 fit [MissionSettings]，readMissionInfo :263-340 直源）。"""

    mission_name: str  # ResourceString → FileName 回退（TextID 缺表留痕）
    resource_points: int
    additional_cbills: int
    drop_weight: float  # 官方缺省 300
    enable_air_strike: bool = True
    enable_mine_layer: bool = True
    enable_scout_copter: bool = True
    enable_salvage_craft: bool = True
    enable_sensor_strike: bool = True
    enable_repair_truck: bool = True
    enable_artillery_piece: bool = False  # 官方缺省 0（:338-339）


def read_mission_settings(fit_text: str, fallback_name: str = "") -> MissionSettingsInfo | None:
    """任务 fit 文本 → [MissionSettings] 元数据；段缺失 → None。

    MissionNameUseResourceString=TRUE 且无字符串表 → MissionName 原值（官方
    资产实为 FileName 同值）或 fallback_name 回退（TextID 缺表留痕）。
    """
    sections = parse_fit_sections(fit_text)
    settings = sections.get("MissionSettings")
    if settings is None:
        return None
    name = str(settings.get("MissionName", ""))
    if not name:
        name = fallback_name
    return MissionSettingsInfo(
        mission_name=name,
        resource_points=int(settings.get("ResourcePoints", 0)),
        additional_cbills=int(settings.get("AdditionalCBills", 0)),
        drop_weight=float(settings.get("DropWeightLimit", DEFAULT_DROP_WEIGHT)),
        enable_air_strike=bool(settings.get("AirStrikesEnabledDefault", True)),
        enable_mine_layer=bool(settings.get("MineLayersEnabledDefault", True)),
        enable_scout_copter=bool(settings.get("ScoutCoptersEnabledDefault", True)),
        enable_salvage_craft=bool(settings.get("SalvageCraftEnabledDefault", True)),
        enable_sensor_strike=bool(settings.get("SensorProbesEnabledDefault", True)),
        enable_repair_truck=bool(settings.get("RepairVehicleEnabledDefault", True)),
        enable_artillery_piece=bool(settings.get("ArtilleryPieceEnabledDefault", False)),
    )


def load_campaign_tree(pack: MC2AssetPack) -> CampaignDef | None:
    """资产包 Data/Campaign/campaign.fit → 官方战役树；无资产 → None（逐字节回退）。"""
    fit_path = pack.root / "Data" / CAMPAIGN_FIT_RELPATH
    if not fit_path.is_file():
        return None
    return parse_campaign_fit(fit_path.read_text(encoding="utf-8", errors="replace"))
