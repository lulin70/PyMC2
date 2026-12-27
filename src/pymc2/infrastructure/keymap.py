"""W11 键位重映射（prefs 持久化 + 选项屏热键页消费）。

官方对照（prefs.cpp）：官方键位为源码内固定常量（KEY_S/M/A/D 武姿等
keydefinitions.h 语义），无用户重绑档——本模块为 Mac 适配增补（roadmap
W11 用户全选项），prefs JSON 存 "KeyBindings" 节（~/.pymc2/prefs.json 同
文件并存，音量/视图预设零扰动）。可重绑动作 6 个（main.py 现行缺省直源）：
WASD 四向移动 + F 开火模式 + Q 托管；箭头键组固定保留（官方双绑定同构，
防误绑方向键后失联）。武姿 S/M/A/D、暂停 SPACE 等官方固定语义不开放重绑。

安全口径（prefs.py 同款）：损坏/非 dict/键缺失逐项回缺省不炸；同名键冲突
拒绝（set_binding 返回冲突动作，调用方提示）。BINDINGS 单例原地更新——
main.py 查表消费即时生效（无需重启）。"""

from __future__ import annotations

import json
from pathlib import Path

import pygame

from pymc2.infrastructure.prefs import PREFS_PATH

# 可重绑动作（缺省 = main.py 现行常量直源——142-150/202-211 行同值）。
DEFAULT_BINDINGS: dict[str, int] = {
    "move_up": pygame.K_w,
    "move_down": pygame.K_s,
    "move_left": pygame.K_a,
    "move_right": pygame.K_d,
    "fire_mode": pygame.K_f,
    "auto_command": pygame.K_q,
}
REBINDABLE_ACTIONS: tuple[str, ...] = tuple(DEFAULT_BINDINGS)
ARROW_KEYS: frozenset[int] = frozenset({pygame.K_UP, pygame.K_DOWN, pygame.K_LEFT, pygame.K_RIGHT})
ACTION_LABELS: dict[str, str] = {
    "move_up": "上移",
    "move_down": "下移",
    "move_left": "左移",
    "move_right": "右移",
    "fire_mode": "开火模式",
    "auto_command": "托管开关",
}

# 绑定单例（导入即缺省；load_key_bindings 读档 merge；set_binding 原地更新
# ——main.py MOVE_KEY_DIRECTIONS 派生与 fire/auto 查表消费同一 dict）。
BINDINGS: dict[str, int] = dict(DEFAULT_BINDINGS)

_KEY_NAME_PREFIX = "K_"


def key_name(key: int) -> str:
    """pygame 键常量 → 存档名（"K_w"/"K_f"；pygame.key.name 语义名对齐）。"""
    return f"{_KEY_NAME_PREFIX}{pygame.key.name(key).replace(' ', '_')}"


def key_by_name(name: str) -> int | None:
    """存档名 → 键常量（未知名 → None 跳过——档容错口径）。"""
    if not name.startswith(_KEY_NAME_PREFIX):
        return None
    target = name[len(_KEY_NAME_PREFIX) :].replace("_", " ").lower()
    for value in range(pygame.K_a, pygame.K_z + 1):
        if pygame.key.name(value).lower() == target:
            return value
    return None  # 字母域外（F 键/数字/符号）不开放重绑——热键页只列字母域


def key_label(key: int) -> str:
    """键常量 → 显示名（选项屏热键页；pygame.key.name 原文大写化）。"""
    return pygame.key.name(key).upper()


def load_key_bindings(path: Path | None = None) -> None:
    """读 prefs "KeyBindings" 节 merge 进 BINDINGS（未知动作/未知键名/非字母
    域逐项跳过——档容错）。main() 入口调用一次；缺档 → 缺省零改动。"""
    target = path or PREFS_PATH
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if not isinstance(data, dict):
        return
    bindings = data.get("KeyBindings")
    if not isinstance(bindings, dict):
        return
    for action in REBINDABLE_ACTIONS:
        key = key_by_name(str(bindings.get(action, "")))
        if key is not None:
            BINDINGS[action] = key


def set_binding(action: str, key: int, path: Path | None = None) -> str | None:
    """重绑动作键：冲突检测（新键已被其他动作/固定箭头组占用 → 返回冲突方
    标签不落盘）；成功 → BINDINGS 原地更新 + 落盘（音量/视图键并存）。
    返回 None = 成功。"""
    if action not in REBINDABLE_ACTIONS:
        return "invalid"
    if key in ARROW_KEYS:
        return "arrow"  # 箭头组固定保留（先于字母域检查——方向键不在字母域）
    if key not in range(pygame.K_a, pygame.K_z + 1):
        return "invalid"
    for other, bound in BINDINGS.items():
        if other != action and bound == key:
            return other
    BINDINGS[action] = key
    target = path or PREFS_PATH
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            payload = {}
    except (OSError, ValueError):
        payload = {}
    payload["KeyBindings"] = {name: key_name(BINDINGS[name]) for name in REBINDABLE_ACTIONS}
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return None
