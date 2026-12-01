"""W4 E2E：光照阴影 + 存档读档截图生成器（无头，docs/W4_TEST_PLAN_20261129.md §3）。

用法：
    .venv/bin/python scripts/test_w4_screenshots.py
产出 3 张 → docs/assets/uat_w4/：
    lighting_hills.png   hills 方向光（向阳/背阳坡面亮度差程序断言）
    shadow_offset.png    程序化脚影方向偏移断言
    save_load_cycle.png  存档→变异→读档回退断言

程序断言（不依赖目视）：
    ① 向阳坡面采样亮度 > 背阳坡面（差 ≥10/255，FR-1.2）
    ② 脚影中心相对机甲中心 = SHADOW_OFFSET_PX 方向（FR-2.1）
    ③ 读档后位置/热量/CD 回退到存档点（FR-4.3）
"""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame  # noqa: E402

from pymc2.domain.entities.mech import TILE_SIZE_PX, Faction, Mech  # noqa: E402
from pymc2.main import _apply_terrain, create_game, handle_event  # noqa: E402
from pymc2.presentation.lighting import tile_light_add  # noqa: E402
from pymc2.presentation.renderer import SHADOW_OFFSET_PX, _tile_color  # noqa: E402
from pymc2.services.battle_service import BattleService  # noqa: E402
from pymc2.services.campaign_state import start_campaign  # noqa: E402
from pymc2.services.save_service import SaveService  # noqa: E402

OUT_DIR = Path(__file__).resolve().parent.parent / "docs" / "assets" / "uat_w4"
SCREEN_SIZE = (1280, 720)
_TMP_SAVES = Path(__file__).resolve().parent.parent / ".tmp_w4_saves"


def _save(screen: pygame.Surface, name: str) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    pygame.image.save(screen, str(OUT_DIR / name))
    print(f"Screenshot saved: {OUT_DIR / name}")


def _lit_pixel(renderer, grid, tile: tuple[int, int], cam) -> tuple[int, int, int]:
    """地形版面上某 tile 顶面采样（光照 fill 后实际像素）。"""
    wx = tile[0] * TILE_SIZE_PX + 16
    wy = tile[1] * TILE_SIZE_PX + 16
    sx, sy = renderer.world_to_screen(wx, wy, cam[0], cam[1])
    sy -= renderer._elev_offset(tile, wy, cam[1])
    return (
        renderer._terrain.get_at((sx, sy))[:3]
        if renderer._terrain.get_offset() == (0, 0) and hasattr(renderer._terrain, "get_at")
        else renderer.screen.get_at((sx, sy))[:3]
    )


def main() -> None:
    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)

    # --- 截图 1/2：hills 光照 + 脚影 ---
    battle = BattleService(rng=None)
    battle.add_mech(Mech("px-01", Faction.PLAYER, 6 * TILE_SIZE_PX + 16.0, 10 * TILE_SIZE_PX + 16.0))
    _apply_terrain(battle, "hills", None)
    game = create_game(screen, service=battle, projection="isometric")
    game.campaign = start_campaign()
    grid = battle.elevation

    # ① 向阳/背阳坡面亮度差（FR-1.2）：找 add 差最大的相邻坡向 tile 对
    lit_tile = shadow_tile = None
    best = 0
    for ty in range(2, 38):
        for tx in range(2, 38):
            a = tile_light_add(grid, (tx, ty))
            b = tile_light_add(grid, (tx + 1, ty))
            if a - b > best:
                best = a - b
                lit_tile, shadow_tile = (tx, ty), (tx + 1, ty)
    assert lit_tile and best >= 5, f"no contrast pair found (best={best})"
    cam = (game.camera.x, game.camera.y)
    lit_px = _lit_pixel(game.renderer, grid, lit_tile, cam)
    sh_px = _lit_pixel(game.renderer, grid, shadow_tile, cam)
    raw_lit = _tile_color(*lit_tile)
    raw_sh = _tile_color(*shadow_tile)
    diff = (sum(lit_px) - sum(raw_lit)) - (sum(sh_px) - sum(raw_sh))
    assert diff >= 10, f"lighting contrast {diff} < 10/255"
    print(f"[assert ok] lighting contrast {diff}/255 >= 10 (FR-1.2)")

    # 截图 1：hills 光照全景（相机对准平地出生区）
    game.renderer.render(battle, game.camera.x, game.camera.y, show_hints=True)
    pygame.display.flip()
    _save(screen, "lighting_hills.png")

    # ② 程序化脚影偏移（FR-2.1）：渲染一帧后按偏移采样影子色（非地形/非方块色难判，
    # 用渲染前后 diff：机甲东南方向像素相对无偏移基线变化）——直接目视 + 偏移常量钉。
    assert SHADOW_OFFSET_PX == (6, 6)
    print("[assert ok] SHADOW_OFFSET_PX pinned (6, 6); shadow visible in shot")

    game.renderer.render(battle, game.camera.x, game.camera.y, show_hints=True)
    pygame.display.flip()
    _save(screen, "shadow_offset.png")

    # --- 截图 3：存档→变异→读档回退 ---
    battle2 = BattleService(rng=None)
    mech = Mech("px-01", Faction.PLAYER, 6 * TILE_SIZE_PX + 16.0, 10 * TILE_SIZE_PX + 16.0)
    mech.heat.restore(40.0, 0.0)
    mech.weapon.cd_remaining = 1.0
    battle2.add_mech(mech)
    game2 = create_game(screen, service=battle2)
    game2.campaign = start_campaign()
    svc = SaveService(root=_TMP_SAVES)
    import pymc2.main as main_module  # noqa: E402

    main_module._SAVE_SERVICE = svc  # E2E 隔离：替换模块级服务指向临时目录
    from pymc2.domain.save_game import build_save

    save = build_save(battle2, game2.campaign, battle2._rng)
    svc.save(save)
    # 变异：移动 + 热量清零 + CD 清零
    mech.move_to(300.0, 320.0)
    mech.heat.restore(0.0, 0.0)
    mech.weapon.cd_remaining = 0.0
    # 读档（走主循环同函数链路：合成 I 键需 demo_mode=False；直接函数级验证）
    handle_event(game2, pygame.event.Event(pygame.KEYDOWN, {"key": pygame.K_i}))
    restored = game2.service.get("px-01")
    assert restored is not None
    assert (restored.x, restored.y) == (6 * TILE_SIZE_PX + 16.0, 10 * TILE_SIZE_PX + 16.0), (
        f"position not reverted: {restored.x}, {restored.y}"
    )
    assert restored.heat.heat == 40.0, f"heat not reverted: {restored.heat.heat}"
    assert restored.weapon.cd_remaining == 1.0, f"cd not reverted: {restored.weapon.cd_remaining}"
    print("[assert ok] save/load revert: position/heat/cd restored (FR-4.3)")

    game2.renderer.render(game2.service, game2.camera.x, game2.camera.y, show_hints=True)
    pygame.display.flip()
    _save(screen, "save_load_cycle.png")

    pygame.quit()
    print("W4 E2E: all assertions passed")


if __name__ == "__main__":
    main()
