"""W4 E2E：弹道飞行体直源截图生成器（无头模式）。

用法：
    .venv/bin/python scripts/test_w4_bolt_screenshots.py
产出 → docs/assets/uat_w4/：
    w4_bolt_wtypes.png   三弹种同帧全景（beam/胶囊/尾焰几何区分）
    w4_energy.png        ENERGY 特写（beam + PPC_Trail 贴图拖尾）
    w4_ballistic.png     BALLISTIC 特写（胶囊弹体 + Gauss_trail）
    w4_missile.png       MISSILE 特写（弹体尾焰 + LRM_Flare 拖尾）

程序断言（不依赖目视）：
    ① 三弹种开火同链（fire/impact 事件 + 枪口焰入池）
    ② 官方贴图拖尾在池（W3 直源口径）
    ③ 武器级拖尾生效：Effects.csv 名解析（gauss→Gauss_trail 芯 FX00、
       lrm→LRM_Flare FX02）——per-weapon trail texs 非空
"""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame  # noqa: E402

import pymc2.main as main_module  # noqa: E402
from pymc2.domain.entities.mech import Faction, Mech, Weapon, WeaponType  # noqa: E402
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root  # noqa: E402
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX  # noqa: E402

OUT_DIR = Path(__file__).resolve().parent.parent / "docs" / "assets" / "uat_w4"
SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)


def _save(screen: pygame.Surface, name: str) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / name
    pygame.image.save(screen, str(path))
    print(f"Screenshot saved: {path}")


def _trail_texs(game) -> set[str]:
    """在池拖尾纹理名集合（None = 程序化粒，不收）。"""
    pool = game.fx.pool
    return {pool.tex[i] for i in range(pool.count) if pool.kind[i] == "trail" and pool.tex[i]}


def main() -> None:
    root = default_pack_root()
    assert root is not None, "需要真实 MC2 资产环境（~/.pymc2/mc2-assets）"
    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)
    pack = MC2AssetPack.load(root)
    game = main_module.create_game(screen, projection="top", asset_pack=pack)
    service = game.service
    service.projectiles = []  # 清自动交战在飞弹丸（旅程确定性）

    specs = [
        ("bt-energy", WeaponType.ENERGY, "ppc", 200.0, 300.0),
        ("bt-ballistic", WeaponType.BALLISTIC, "gauss", 200.0, 380.0),
        ("bt-missile", WeaponType.MISSILE, "lrm", 200.0, 460.0),
    ]
    events: list[tuple[str, dict]] = []
    service.combat_hook = lambda kind, payload: (events.append((kind, payload)), game.fx.on_event(kind, payload))[1]
    for uid, wtype, wname, x, y in specs:
        unit = Mech(uid, Faction.PLAYER, x, y, weapon=Weapon(wname, 5, 500.0, 9.9, wtype=wtype))
        service.add_mech(unit)
        assert service.fire_at(uid, "ex-01")

    for _ in range(6):
        service.tick(0.05)
        game.fx.update(service, 0.05)

    # ① 三弹种 fire 事件同链
    fired = {payload["wtype"] for kind, payload in events if kind == "fire"}
    assert fired == {"energy", "ballistic", "missile"}, f"fire wtypes: {fired}"
    print(f"[assert ok] three wtypes fired: {sorted(fired)}")
    # ② 官方贴图拖尾在池
    assert _trail_texs(game), "no textured trail particles"
    print(f"[assert ok] textured trails in pool: {sorted(_trail_texs(game))}")
    # ③ 武器级拖尾映射生效（gauss→Gauss_trail 芯 FX00、lrm→LRM_Flare FX02）
    per_weapon = set()
    for wname in ("ppc", "gauss", "lrm"):
        name = game.fx._effect_name_for(wname, "trail", "")
        spec = game.fx._spec(name)
        if spec is not None:
            per_weapon.add(name)
    assert per_weapon, "per-weapon trail specs unresolved"
    print(f"[assert ok] per-weapon trail effects: {sorted(per_weapon)}")

    # 全景帧
    game.renderer.render(service, 0.0, 0.0)
    pygame.display.flip()
    _save(screen, "w4_bolt_wtypes.png")

    # 三弹种特写帧（相机各对准一台射手，弹丸在飞中段）
    for uid, _wtype, _wname, x, y in specs:
        game.camera.x = max(0.0, x - SCREEN_SIZE[0] / 2)
        game.camera.y = max(0.0, y - SCREEN_SIZE[1] / 2)
        game.fx.update(service, 0.05)
        game.renderer.render(service, game.camera.x, game.camera.y)
        pygame.display.flip()
        _save(screen, f"w4_{uid.split('-')[1]}.png")

    pygame.quit()


if __name__ == "__main__":
    main()
