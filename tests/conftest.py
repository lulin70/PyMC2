"""PyMC2 测试配置：SDL dummy 驱动必须在任何 pygame 导入之前设置。

W11 键位单例隔离：keymap.BINDINGS 是原地更新单例（重绑即时生效语义）——
test_main_smoke 等 e2e 调 main() 读真档（用户自定义键位合法态）会污染同
进程后续测试 → autouse 每测试前重置缺省（快照/查表消费全部回到现行口径）。"""

from __future__ import annotations

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("SDL_JOYSTICK_DRIVER", "dummy")

import pytest

from pymc2.infrastructure.keymap import BINDINGS, DEFAULT_BINDINGS


@pytest.fixture(autouse=True)
def _reset_key_bindings() -> None:
    BINDINGS.clear()
    BINDINGS.update(DEFAULT_BINDINGS)
    yield
    BINDINGS.clear()
    BINDINGS.update(DEFAULT_BINDINGS)
