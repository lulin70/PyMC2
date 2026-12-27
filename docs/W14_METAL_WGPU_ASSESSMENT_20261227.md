# W14 Metal/wgpu 评估报告（2026-12-27）

> 波次：roadmap P2-W14（提升项，用户裁决全选）。本波 = 评估 spike：wgpu-py
> 在 macOS（Metal）可行性 + 迁移面盘点 → 裁决实施或留痕推迟。规范：ASD-STE100。

## §1 生态现状（2026-12-27 检索实证）

| 项 | 现状 | 证据 |
|---|---|---|
| wgpu-py | 0.33.0（2026-11-06 发布）——活跃维护，wgpu-native 包装 | PyPI |
| macOS Metal | 10.13+ 即 Metal 后端可用（wgpu-native 内建） | pygfx docs |
| 高层引擎 | pygfx 0.18.0 / rendercanvas 3.1.2——同期活跃 | pygfx.org |
| GUI canvas | glfw/qt/wx/jupyter 官方——**无 pygame 后端** | wgpu-py docs |
| API 稳定性 | 官方明示「WebGPU 标准未冻结，升级需看 changelog」 | PyPI 0.22.1 页 |

## §2 本仓迁移面盘点（直源实测）

| 项 | 数量 | 说明 |
|---|---|---|
| GLSL shader | **17 个**（#version 330，scene3d.py 内联） | 地形/深度图/decor/物影/水面/贴花/flat/HUD/post×5 |
| GL 管线代码 | scene3d 2107 行 + renderer3d 935 行 ≈ 3000 行 | 顶点布局/FBO 链/状态切换全 moderngl 语义 |
| readback 消费 | 9 处（read_pixels 链） | R3 架构呈现路径 |
| 像素钉测依赖 | **52 个测试文件**消费 read_pixels | 回归防线全建在 moderngl readback 上 |

## §3 收益/成本/风险

**收益（实质项仅一）**：MSAA 与 post 链互斥解除（W12 留痕——moderngl 5.13
无 Framebuffer.blit，ms 纹理无 resolve 路径）。WebGPU 原生 resolve 流程
（render pass resolve target）天然解此锁。

**成本**：17 shader WGSL 全翻译 + 管线/资源/FBO 链重写（≈3000 行）+ 52 测试
文件 readback 面回归 + CI 双栈验证（Linux runner 需 lavapipe/Vulkan 软驱——
wgpu-native 无 GL 软渲等价物，CI 基建改造）。

**风险**：API 未冻结（官方明示升级可能破坏）；无 pygame canvas（离屏路径
可行但呈现链自建）；迁移期双栈并存维护成本（经典 2D + moderngl 3D + wgpu
三线）。

## §4 裁决：推迟实施（留痕 reopening 条件）

**裁决 = 推迟**。依据：

1. 观感收益已由 P2 三波覆盖——Retina 清晰度（W11 SCALED）、后处理
   （W12 moderngl 完成）、高帧率（W13 固定步长+插值完成）。「2001 原版
   水准之上」目标当前栈已达。
2. 性能余量：W13 基准（软渲参考）60Hz 预算占比 96.7%——真机 Metal 转译
   （OpenGL 4.1 上限内 API）余量充足；W14 迁移无性能赤字需偿还。
3. 唯一实质收益（MSAA 互斥）影响面 = MSAA 开启路径（缺省关）——推迟损失
   有界。

**Reopening 条件**（满足其一即重启评估）：

- R1：MSAA/后处理观感实测不达预期（用户实机反馈）；
- R2：wgpu-py API 冻结（WebGPU 标准 1.0 定稿 + wgpu-py 1.0）；
- R3：moderngl 在新 macOS 版本弃用信号（Apple OpenGL 4.1 上限退化）；
- R4：需要 shader 特性超出 GL 4.1 域（compute shader 粒子/屏幕空间效果）。

**W14 收口形态**：本报告 + roadmap 状态更新（W14 标记推迟留痕）+ 零代码
改动（同 W7/W10 跳过波口径——如实记录非跳过，是**评估后推迟裁决**）。
