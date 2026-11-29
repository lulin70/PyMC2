"""W4 存档服务单测：原子写盘 + 白名单 + 大小限制 + 错误枚举（FR-4/6.4）。"""

from __future__ import annotations

import json
import random
from pathlib import Path

import pytest

from pymc2.domain.entities.mech import Faction, Mech
from pymc2.domain.save_game import build_save
from pymc2.services.battle_service import BattleService
from pymc2.services.campaign_state import start_campaign
from pymc2.services.save_service import SaveError, SaveService


@pytest.fixture()
def service(tmp_path: Path) -> tuple[SaveService, BattleService]:
    svc = SaveService(root=tmp_path / "saves")
    battle = BattleService(rng=random.Random(3))
    battle.add_mech(Mech("px-01", Faction.PLAYER, 100.0, 100.0))
    return svc, battle


class TestSaveLoad:
    def test_roundtrip(self, service: tuple[SaveService, BattleService]) -> None:
        """save→load 跨实例 roundtrip 逐字段一致（FR-4.3）。"""
        svc, battle = service
        save = build_save(battle, start_campaign(), battle._rng)
        path = svc.save(save)
        assert path.exists()
        loaded = svc.load()
        # JSON 归一比较（rng_state 含嵌套 tuple/list 形态差异）。
        assert json.dumps(loaded.to_dict()) == json.dumps(save.to_dict())

    def test_atomic_write_leaves_no_tmp(self, service: tuple[SaveService, BattleService]) -> None:
        svc, battle = service
        svc.save(build_save(battle, start_campaign(), battle._rng))
        assert not list(svc.root.glob("*.tmp"))

    def test_bad_name_rejected(self, service: tuple[SaveService, BattleService]) -> None:
        """文件名白名单拒绝路径穿越（FR-6.4 / W2 同款）。"""
        svc, battle = service
        save = build_save(battle, start_campaign(), battle._rng)
        with pytest.raises(SaveError) as exc:
            svc.save(save, "../evil")
        assert exc.value.code == "BAD_NAME"

    def test_load_missing_not_found(self, service: tuple[SaveService, BattleService]) -> None:
        svc, _ = service
        with pytest.raises(SaveError) as exc:
            svc.load()
        assert exc.value.code == "NOT_FOUND"

    def test_corrupt_json_enumerated(self, service: tuple[SaveService, BattleService]) -> None:
        """损坏 3 用例：截断/空文件/类型错 → BAD_JSON 枚举码（FR-3.3）。"""
        svc, _ = service
        svc.root.mkdir(parents=True, exist_ok=True)
        (svc.root / "quicksave.json").write_text('{"version": 1, "cam', encoding="utf-8")
        with pytest.raises(SaveError) as exc:
            svc.load()
        assert exc.value.code == "BAD_JSON"
        (svc.root / "quicksave.json").write_text("", encoding="utf-8")
        with pytest.raises(SaveError):
            svc.load()
        (svc.root / "quicksave.json").write_text("[]", encoding="utf-8")
        with pytest.raises(SaveError):
            svc.load()

    def test_bad_schema_enumerated(self, service: tuple[SaveService, BattleService], tmp_path: Path) -> None:
        """schema 版本不符 → BAD_SCHEMA。"""
        svc, _ = service
        svc.root.mkdir(parents=True, exist_ok=True)
        (svc.root / "quicksave.json").write_text(json.dumps({"version": 99}), encoding="utf-8")
        with pytest.raises(SaveError) as exc:
            svc.load()
        assert exc.value.code == "BAD_SCHEMA"

    def test_oversize_rejected(
        self, service: tuple[SaveService, BattleService], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """>5MB 拒绝（FR-6.4，monkeypatch 限额模拟）。"""
        import pymc2.services.save_service as mod

        svc, battle = service
        monkeypatch.setattr(mod, "_MAX_JSON_BYTES", 10)
        save = build_save(battle, start_campaign(), battle._rng)
        with pytest.raises(SaveError) as exc:
            svc.save(save)
        assert exc.value.code == "TOO_LARGE"
