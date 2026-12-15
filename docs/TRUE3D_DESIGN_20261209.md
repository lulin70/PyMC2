# PyMC2 真 3D 渲染设计（T3 波）—— 2026-12-09

> 状态：设计定稿，待用户批准后进入实施（DevSquad P2/P3 产物）。
> 用户裁决：2026-12-09 选定路径 A（真 3D 全场景重写），取代此前 2.5D 深化方案（B-S/B-R）。
> 规范：官方资产零入库；ASD-STE100；四门禁全绿；文档先行万事留痕。

## 1. 目标与范围

以 OpenGL（moderngl）重写表现层场景渲染，对齐 MC2 原版渲染本质：

| 项  | 现状（2.5D）                       | 真 3D 目标                                 |
| -- | ------------------------------ | --------------------------------------- |
| 地形 | 行带透视 + tile 级 terrace 位移（坡面离散） | 顶点级连续高程网格（坡面天然连续，观察 ② 根治）               |
| 相机 | yaw 固定 0 解析透视                  | 完整 yaw/pitch/alt/FOV 矩阵管线，连续旋转（观察 ① 根治） |
| 机甲 | ASE 网格预烘焙精灵 blit               | ASE 网格直绘（实时朝向/相位）                       |
| 水面 | 半透明叠加近似                        | 全局 waterElevation 平面（原版语义，观察 ③ 根治）      |

非目标：光照阴影系统首版从简（方向光 + 环境光）；改动不涉及 domain/services 逻辑层。

## 2. 源码考证依据（官方源码本地实证，\~/.pymc2/mc2-assets）

* **相机**：`MCLib/Camera.h/.cpp`——`worldToCameraMatrix` + `worldToClip` 完整矩阵管线；
  `projectionAngle=30`、`cameraRotation` 连续任意角（±180 归一）、`rotateLeft/Right(rotationInc)`
  （键位 `SHIFT+←/→` + 鼠标边缘连续，`Code/missiongui.cpp` L236/L2585）；`usePerspective`
  运行时切换透视/平行（CTRL+ALT+P）；`tiltUp/Down` pitch 可调；`cameraAltitude` 缩放语义。
* **地形**：`MCLib/Terrain.h`——顶点级网格（`vertexList`、`worldUnitsPerVertex=128`、
  `setVertexHeight/getVertexHeight`、20×20 顶点 block 分块）；`MLR_Terrain2` 渲染库；
  `waterElevation` 全局水面平面；3 级 LOD。
* **数据源**：官方 pak 地形包 32B/顶点（f32 高程）——[mission\_pak.py](../PyMC2/src/pymc2/infrastructure/mission_pak.py)
  已解析顶点级高程（41×41），渲染端现降级为 tile 级 int，本波恢复顶点语义。
* **机甲网格**：[ase\_parser.py](../PyMC2/src/pymc2/infrastructure/ase_parser.py) 已产出
  `AseMeshNode(vertices/faces/uvs/face_uvs)` + `AseAnimation`（CONTROL 轨迹）+
  `material_diffuses`；**无 `*BITMAP` 解析** → 贴图沿用 `stem+"rgb"` 约定（W5/P4 实证口径）。

## 3. 技术选型

* **moderngl + numpy**（新增依赖，pyproject 收编）：场景层 GPU 渲染。
* **pygame-ce 保留**：窗口（`OPENGL` flag）、事件/输入、AudioBus、时钟。
* **HUD 策略**：2D HUD 离屏 Surface → 每帧/脏区上传纹理 → GL 正交叠加（v1 全量上传
  3.5MB/帧 @60fps ≈ 210MB/s 可接受；v2 优化脏区）。
* **macOS 兼容**：M1 上限 OpenGL 4.1（Metal 转译）——moderngl modern API 在 4.1 内可用；
  不引入 4.2+ 特性。CI（ubuntu）用 mesa llvmpipe 软渲染（T3-0 前置验证，不可行则渲染
  测试 skipif、CI 只跑逻辑层）。

## 4. 架构分层（回归安全核心）

```
presentation/
  renderer.py      # 经典 2.5D 渲染器：零改动保留（1158 回归钉锚定）
  renderer3d.py    # 新增：真 3D 渲染器（同 Renderer 协议接口：render/world_to_screen/
                   #   screen_to_world/双投影参数），scene3d 子模块承接网格/纹理/管线
main.py            # create_game 增 projection="true3d"（或渲染器注入参数）——默认值
                   #   保持 "top"/"isometric" 全量恒等
domain/services/   # 零改动（逻辑/物理/AI/存档与渲染解耦——设计 §1 依赖方向不变式）
```

* **双渲染器并存**：经典 2.5D 永久保留（低配/回归基线/对照），真 3D 为可选模式。
* **接口对齐**：renderer3d 实现 Renderer 同名公开接口，`main.py` 组合根按 projection
  分派——战斗逻辑层对渲染实现无感知。
* **相机**：`presentation/camera3d.py` 复刻 MC2 Camera 语义（源码对照实现：矩阵管线、
  连续 yaw、tilt、zoom=alt、perspective/parallel 双模式）；CameraController 语义扩展。

## 5. 分阶段实施（每阶段四门禁 + 目检 + 留痕 + 提交）

| 阶段       | 内容                                                                                                                                                                                                                             | DOD                                                               | 量级     |
| -------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ----------------------------------------------------------------- | ------ |
| **T3-0** | 依赖安装（moderngl/numpy）；GL 上下文骨架（pygame OPENGL + moderngl）；clear 色渲染；CI 软渲染验证                                                                                                                                                     | 空场景 60fps；CI 决策留痕（mesa 可行/skipif）                                 | 0.5 天  |
| **T3-1** | 相机（Camera 语义复刻）+ 顶点级高程地形网格（41×41，pak f32/tile 级派生）+ 官方地面纹理图集 + 连续坡面                                                                                                                                                            | 同布局 2D/3D 并排截图目检；framebuffer readback 断言；slope 连续断言（相邻 tile 顶点共享） | 2-3 天  |
| **T3-2** | 机甲 ASE 网格直绘（stem+rgb 贴图）、16 朝向实时旋转、walk 相位（CONTROL 轨迹采样）、Fall 姿态                                                                                                                                                               | 与预烘焙帧并排对照目检；朝向 16 桶断言                                             | 3-4 天  |
| **T3-3** | 效果层：crater Scorch decal、弹丸/粒子 billboard、waterElevation 水面平面、光标/标记 decal（已完成 2026-12-10：水面 pass + 贴花 + billboard；光标 marker 移交 T3-4——源码实证无 3D 光标 decal）                                                                          | T-C3/T-C4 观感 3D 版目检；水域平面与地形相交断言（uat\_t33 双帧截图 + 像素钉）              | 2-3 天  |
| **T3-4** | HUD 纹理叠加 + 输入（SHIFT+←/→ 旋转、tilt、zoom、minimap 视锥）（已完成 2026-12-10：键位表/HUD 叠加/官方光标；**minimap 取消——源码实证无此组件**）                                                                                                                      | 全键位 E2E；HUD 面板像素钉（uat\_t34 同框截图 + 键位取景对比）                         | 1-2 天  |
| **T3-5** | 验收波：3D 全特性同框（对照 acceptance E2E 同构战局）+ 2D/3D 并排 + 用户人工终审（已完成 2026-12-10：键位补全滚轮/拖拽/预设 + uat\_t35 全特性同框 + 2D/3D 并排；main.py true3d 集成推迟留痕——见 §8）                                                                                   | 终审清单逐项通过（uat\_t35 三图 + 人工终审清单）                                    | 1 天    |
| **T4-1** | main.py true3d 集成：renderer3d 适配器（Renderer 同协议——3D 世界经 GLScene + 2D 叠加经 NDC HUD pass 合成）+ create\_game projection 分派 + 相机键位接线                                                                                                   | create\_game true3d E2E（run\_frame 截图 + 点击→世界往返 + walk/idle 两态目检） | 2-3 天  |
| **T4-2** | pak 原生地形纹理：**资产缺失裁决留痕**——sparse checkout `Data/terrain` 无纹理库（仅 4 张缩略图）、`Data/Textures` 仅 11 张基础 TGA + `.txm` 编译产物；TerrTxm.cpp 链已考证（lst/FIT/tga/mask 四级 mip + Overlays）                                                         | 待资产补齐后接 TerrTxm 同链（结构已知）                                          | —      |
| **T4-3** | 光照对齐：源码 = vertexNormal·lightDirection Lambert（quad.cpp:786 同构）+ shadow 字节（物体地形影，强度钳 0.2——需物影投射链）+ 天气光（rain/lightening）                                                                                                         | shadow 投射链留后续波（现行校准 Lambert 保持）                                   | —      |
| **T4-4** | 动画集补全：walk/idle 两态（官方 stems GetupBack/Front、HitBack/Front/Left/Right、Idle、Jump 均在库）；getup/hit 接线需 domain 事件状态 → 留痕                                                                                                             | uat\_t41 截图目检                                                     | 随 T4-1 |
| **T4-5** | 水面细节：alphaDepth 三档渐变（quad.cpp:2069-2105：elevation ≥ waterElev−alphaDepth → alphaEdge 0x3f、≤ −3×alphaDepth → alphaDeep 0xff、其余 alphaMiddle 0xaf；fit AlphaShallow/Middle/Deep 可读）+ wAlpha = ±frameCosAlpha 波向位（quad.cpp:479-486） | uat\_t42 岸线截图（浅水透/深水实）+ 像素钉                                       | 1 天    |

合计 ≈ 2.5-3 周（串行；T3-1 与 T3-2 可部分并行）。

## 6. 回归策略

1. **经典模式零改动**：renderer.py 及其 1158 测试全量保留——任何阶段四门禁不绿即回退。
2. **3D 测试独立**：新测试文件（unit/e2e 分离），像素探针改为 framebuffer readback
   （`moderngl` fbo read → pygame Surface → 既有断言风格沿用）。
3. **对照验收**：同构战局 2D/3D 并排截图（布局确定性相同），目检 + 用户终审。
4. **CI（T3-0 裁决已定）**：mesa 软渲染全量跑——GitHub ubuntu 安装 libegl1/libgl1/
   libosmesa6 后 GL 渲染测试实跑通过（2026-12-09 CI 实证：GL 3 例 passed，skip 数
   40→37 恰为存量真资产项）。

## 7. 风险与对策

| 风险                   | 对策                                                  |
| -------------------- | --------------------------------------------------- |
| CI 无 GPU             | mesa llvmpipe 前置验证（T3-0）；不可行 → 渲染断言 skipif + 本地取证留痕 |
| ase\_parser 无 BITMAP | 沿用 stem+rgb 贴图约定（W5/P4 实证）；远期池：`*BITMAP` 解析         |
| HUD 每帧上传带宽           | v1 全量（预算内）；v2 脏区/纹理缓存                               |
| OpenGL 4.1 上限        | 仅用 4.1 内 API；不依赖 compute shader 等 4.2+ 特性           |
| walk 相位轨迹语义          | CONTROL 轨迹采样先 PoC（W5 bake 实证 8 相位先例）；失配回退现有相位口径     |
| 量级失控                 | 每阶段独立可交付可回退；任一阶段卡死 → 该阶段产物留痕，不影响经典模式                |

## 8. 变更记录

* 2026-12-09 初版：用户裁决路径 A；源码考证（Camera/Terrain/pak 顶点高程）+ 技术选型 +
  分阶段计划定稿。
* 2026-12-09 T3-0 收口：moderngl 5.13 + numpy 落地；GLScene 三级降级上下文（实测坑留痕：
  glcontext 不容忍 backend='default'/None——无参 standalone 首选 + egl/osmesa 具名链；
  moderngl 5.13 无 clear\_color 属性与 Framebuffer.blit）；CI mesa 软渲染裁决成立
  （GL 3 例实跑通过）；基线 1161（1158 经典 + 3 GL）。
* 2026-12-09 T3-1 收口：Camera3D（yaw 连续 ±180 归一/pitch 钳制 15..80/zoom=alt
  钳制/水平 FOV 40°锚定；up = right×look 叉积——首版 -sin\_y·sin\_p 写法 up·look≠0
  非正交，投影 y 偏出屏，留痕）+ TerrainMesh 顶点级高程网格（十字核平滑 + 角点
  均值与 2D 渲染器同式；height\_at 双线性）+ 官方纹理（biome grass 裁块 + cement\_1
  道路，双纹理分批 draw 规避图集 REPEAT/CLAMP 冲突）+ Lambert 方向光（0.55/0.45）。
  实测坑留痕：moderngl 5.13 `vertex_array` kwarg 为 `index_buffer` 且 numpy 数组
  不自动包装 Buffer（顶点/索引须显式 `ctx.buffer`）；0-tile 子集空 Buffer 报错
  （跳过建 VAO）；部分 backend 默认态剔除开启（`disable(CULL_FACE|DEPTH_TEST)`
  显式状态）；**索引 corner 块步长 bug**（tiles² 步长 × 子集分块 = 越界错配，乱
  三角形铺屏成条带——POINTS/纯色纹理/UV 编码纹理/法线上色四步二分定位，步长改
  子集 count 修复 + 单测回归钉）；纹理 mipmap + GL\_LINEAR\_MIPMAP\_LINEAR（掠射角
  缩小采样）。E2E：uat\_t31 3D 地形截图 + 2D/3D 同布局并排（丘陵/道路/台地位置
  一致；2D 土黄 vs 3D 草绿色调差异留痕观察）。基线 1176（1158 经典 + 18 T3 系），
  四门禁全绿。
* 2026-12-10 源码一致性 review（用户指令：实现多参考源码）：Camera.cpp:108-122/2439-2501/
  2617-2678/2916-2943 逐行对照，修正 5 项偏差——AltitudeMinimum 200→560、海拔上界
  2400 固定→testMax=1500+100×anglePercent 动态（pitch 相关 1500..1600）、zoom 乘法
  因子→ZoomIn/ZoomOut 线性 ±amount×1500、pitch 钳制 15..80→MIN/MAX\_PERSPECTIVE
  10..88、补 tiltNormal=35/rotateNormal=-170 复位语义（camera3d.py 常量全部带源码
  行号留痕）。留痕不修：FOV=40 一致（源码 sphereClip 常数为球面裁剪用途，非投影
  矩阵本体；标准针孔投影为 GL 等价）；高程 16px/级像素口径 vs worldUnitsPerVertex=128
  （观感对齐 2D 的设计决策）；键位映射 SHIFT+↑→eye->tiltDown（T3-4 输入集成对齐）。
  基线 1177（新增 test\_reset\_semantics），四门禁全绿。
* 2026-12-10 T3-2 收口：presentation/mech3d.py（MechMesh3D 按面展开 V=3F——ASE 顶点/
  UV 独立索引防错贴图；flat 面法线；杂项节点排除同 2D 口径；ASE\_TO\_PX=0.8 观感换算，
  Madcat 足迹 40 单位 → 1 tile；WalkPhaseClock currentFrame 语义 fps×dt 循环回绕）+
  GLScene.upload\_mech/render\_mech（model matrix rotZ(−heading) 实时任意角——mech3d.cpp
  2503 EulerAngles 语义；heading 约定与 2D bucket 同式；复用地形 Lambert program）。
  walk 相位组/Fall 姿态复用 bake\_walk\_mesh\_phases 8 相位（每相位独立 VAO，顶点零重传）。
  E2E：uat\_t32 四朝向同框（0/90/180/270 形态清晰可辨、贴图生效）+ walk 相位 0/4 分帧
  * FallForward 末相位。留痕观察：Fall 末相位形态待 T3-5 人工终审裁决（bake 末相位
    未见明显倒地姿态）。基线 1192（1158 经典 + 34 T3 系），四门禁全绿。
* 2026-12-10 二次 review（用户质询"4 项留痕不修的理由/截图是否复刻 MC2"）：
  * 4 项复核：FOV 留痕**升级为源码实证**（Camera.cpp:1899-1905 setOrthogonal 透视
    \= 标准针孔，与 proj\_matrix 同构——原推断成立）；键位映射属排期未到（非拒绝）；
    rotateLeft 已一致；**高程 16px/级留痕撤回**——pak 实测 elevation 是连续 f32
    0..374（非整级），源码 quad 顶点 z 直读 → 修；
  * 观感偏差修正 4 项：**ASE\_TO\_PX 0.8→0.25**（tgl.cpp:788 直读无缩放，机甲比原版
    大 3.2 倍历史 bug）；**MC2.x = −ASE.x 镜像**（tgl.cpp:788，法线叉积交换顺序
    补偿绕向反转）；**相机海拔常量 ×0.25**（alt 1200wu→300px、Min 560→140、
    MaxLo/Hi 1500/1600→375/400、ZoomRate 1500→375——首版直接沿用 wu 值当 px，
    视野 27 tile ≠ 原版 6.8 tile，观感缩 4 倍）；near/far 对齐（-400/61555wu →
    100/15389px）；
  * **TerrainMesh.from\_world\_heights**：连续 f32 顶点高直读入口（×0.25px，无量化
    无平滑）——整级量化保留为 2D 逻辑层决策，3D 渲染不经过；
  * 轴映射复核结论：MUNGA UP\_AXIS=Y（Stuff/Vector3D.hpp:50）+ MadCat.ase 实测
    z-up（脚部顶点第三列贴地）+ tgl.cpp 映射组合 → 直通 (x,y,z) 且 x 取负成立；
  * E2E：uat\_t32 新增真实 pak（mc2\_m02a）连续高程地形 + 机甲贴地截图；T3-1 覆盖
    判据修（alt=300 后 mipmap 混合抹平绿斑，改非清屏覆盖计数）。基线 1196，
    四门禁全绿。
* 2026-12-10 T3-2 源码考证（mech3d.cpp/ase\_parser 资产链实证）：
  * **实时任意角旋转**（mech3d.cpp:2503 等 `effectRot = EulerAngles(0, rotation×DEG2RAD, 0)`；
    rotation ±180 归一 L1854-1858）——"16 朝向"是 2D 预烘焙口径，3D 直绘用连续 model matrix；
  * **多部件骨架**：`SetNodeRotation("joint_torso")` 躯干/双臂独立旋转（L715-838/3139-3144）；
    ASE 顶点已烘焙节点变换（ase\_parser 单静态帧语义），v1 整体单 mesh（部件动画 T3-3+）；
  * **Gesture 表**（mech3d.cpp:108-171）：Walk=4 循环、FallForward=15/FallBackward=14、
    FallenForward/Backward 单帧；毁坏姿态用独立 `<stem>FallForwardDam.ase`（L344-350）；
    帧推进 `currentFrame += gestureFrameRate×dt`（默认 30fps L1298；循环回绕 L4077-4118，
    过渡钳末帧）；
  * **贴地**：`position.z = land->getTerrainElevation(...)`（L2012）→ 我们 height\_at 双线性；
  * **单位**：worldUnitsPerMeter=5.01（Terrain.cpp:63）、worldUnitsPerVertex=128（Terrain.cpp:76）；
    tile 128 世界单位 = 32px → ASE 米 → px 换算 ×5.01/4 ≈ 1.2525（实现时以真实 Madcat 顶点
    范围实测校准）；
  * **灯光**：方向光 `EulerAngles(lightPitch, lightYaw+135)`（L2910，lightPitch 钳 ≥5）；
  * **资产链复用**：ase\_parser（AseScene/CONTROL 轨迹）+ bake\_walk\_mesh\_phases（8 相位）
    * `_sprites[stem+"rgb"]` 贴图（mc2\_assets.py:753-758 walk 贴图回退先例）——3D 直绘
      相位组 = 每相位合并顶点 → VAO，绘制时相位选择（不重传顶点）。
* 2026-12-10 T3-3 收口（效果层，源码考证先行）：
  * **water 位源码级修正**（quad.cpp:454 `pVertex->water & 1`）：calcWater
    （mapdata.cpp:277-298）在 0x40/0x80 写入随机波向 marker 位——旧口径 `!= 0`
    把干地误判水域（m02a pak 实测字节分布 {0,64,128,192} 全 dry，误报 75% 水域）；
    tile 水域 = 4 角顶点 bit0 任一（quad.cpp:454-457 任一角触发水面 pass）。
    mc2\_01 取证锁重取证：水旗 tile 100% 落 tt=2（7830/7830，修正前 9144/9233）；
  * **fit \[Water] 参数直源**（Terrain.cpp:1343-1365）：load\_mission\_water 解析
    Elevation/Frequency/Ampliture（原版拼写留痕）；缺省 = Terrain.cpp:107-115 静态
    默认（0/4.0/10.0）；m04 实测 50/9/2；
  * **水面 pass**（quad.cpp:453-457/459/488）：水面独立于地形纹理的半透明 pass——
    固定 waterElevation 平面 + 全局 frameCos 波动（mapdata.cpp:703-708
    frameAngle += freq×dt、cos×amp）；帧池纹理循环（与 2D ground\_pool("water")
    同源）；GLScene.\_build\_water\_batch/render\_water（u\_wave\_z 顶点注波）；
  * **Scorch 贴花**（crater.cpp:202-267 口径）：4 角点各自 height\_at 贴地弯折 +
    OppRotate 旋转 + alpha blend + 环队 64（MAX\_FOOTPRINTS 口径）；贴图复用
    64Overlays/Scorch\*.tga——原版 crater feet\*.tga 真实包缺失（资产替换留痕）；
    SCORCHMARKS 调用在 mech.cpp:5324 #if 0 死代码——原版实装 = 脚印/弹坑；
  * **粒子 billboard**（txmmgr MC2\_ISEFFECTS bucket 口径）：CPU 相机 right/up 基
    构造面向 quad + alpha blend（弹丸 tracer 首版纯色，Camera3D.basis() public 化）；
  * **光标 marker 移交 T3-4**：源码实证无 3D 光标 decal（missiongui.cpp:3979+
    GUI 2D overlay + appearance tint）；
  * 实测坑留痕：numpy 切片 `data[:, 0:3]` 非 C-contiguous（Buffer 拒收——
    ascontiguousarray）；水面/decal/billboard 像素断言取样点须取 quad 投影内部
    （边缘像素误判）；alt=300 透视 \~5.4 屏 px/world px；
  * E2E：uat\_t33 mc2\_m04 真实包水面（fit 参数 + pak water 子集 + 波动双帧）+
    贴花/billboard 同框截图目检（水面蓝相 + 水纹质感 + 岸线 + 深色烙印 + tracer）。
    留痕观察：岸线硬边（alphaDepth 渐变未实装）；贴花绘制于水面之后（水下地形
    贴花可见——原版语义待 T3-5 终审）。基线 1208（1158 经典 + 50 T3 系），四门禁全绿。
* 2026-12-10 T3-4 收口（HUD 叠加 + 输入键位，源码考证先行）：
  * **键位表直源**（missiongui.cpp:197-307 commands 表）：方向键（无修饰）= scroll
    （moveUp/Down/Left/Right）、SHIFT+←/→ = rotateLeft/Right（realRotation 累进
    degPerSecRot，达 rotationInc=11.25°=360/32 步进+清零）、SHIFT+↑/↓ = tiltUp/
    tiltDown——**源码 GUI 名反转实证**（tiltUp() 调 eye->tiltDown，:2603-2616）、
    +/=/-/\_ = zoomIn/zoomOut（zoomInc×frameFactor×scaleFactor）；
  * **CameraData fit 直源**（missionscrn.fit:3-14）：RotationDegPerSec=6000/
    RotationIncrement=11.25/ZoomIncrement=10/ScrollIncrement=5000wu/BaseFrameLength=15；
  * **量纲校准留痕**：源码 frameLength 传秒（0.0167s）而 BaseFrameLength=15——
    frameFactor≈0.0011 给出原版合理速率（旋转 \~6.7°/帧、scroll \~2.3px/帧、zoom
    满量程 \~2s）；frameLength 传 ms 则 scroll 一步 3.6 屏（非原版观感）；
  * **Camera3D 增量**：scale\_factor()（1−(alt−Min)/testMax，Camera.cpp:2447 同式）
    * move\_up/down/left/right（OppRotate 方向向量 × target 平移）——**透视分支
      moveLeft/Right 方向向量与正交分支相反**（moveLeft=+x 东，Camera.cpp:2753 实证）；
  * **HUD 正交叠加**（GLScene.upload\_hud/render\_hud）：屏幕空间全幅 2D 纹理
    （设计 §3 v1 全量上传口径）——实测坑：flipud 纹理 UV 轴向反配 = 垂直镜像
    （v=1=表面顶行=NDC 顶，UV 反向指派修复+单测钉）；
  * **光标 sprite**（upload\_cursor/render\_cursor）：复用 T-C4 官方 walk 光标链
    （cursors.fit Cursor0 + Cursors 图集色键 move\_cursor\_frame）+ 热点居中口径 +
    NDC Buffer 逐帧重写（免逐帧重建 Buffer 对象）；
  * **minimap 取消（勘误）**：MC2 源码全库 grep 无 minimap/radar 组件——设计 §5
    T3-4 的 minimap 项为设计期假设，源码实证不存在，取消留痕（2D bake\_minimap 为
    项目自研简报缩略图，非原版组件）；
  * 滚轮 zoomChoiceIn/Out（×5）与右键拖拽 rotate/tilt 留 T3-5（键盘口径先行）；
    main.py create\_game true3d 集成随 T3-5 验收波（main 零改动回归安全）；
  * E2E：uat\_t34 mc2\_m04 真实包 3D 视图 + HUD 底板 + 官方 walk 光标同框截图 +
    键位驱动取景对比（SHIFT+← 6 帧累进 → yaw 33.75° 三步进 + scroll 平移，岸线
    位置/角度显著变化）。基线 1223（1158 经典 + 65 T3 系），四门禁全绿。
* 2026-12-10 T3-5 收口（验收波：键位补全 + 全特性同框 + 2D/3D 并排，源码考证先行）：
  * **滚轮 zoomChoiceIn/Out**（missiongui.cpp:3412-3419 直源）：ZoomIn/Out ×5 档距
    （zoomInc×frameFactor×5×scaleFactor）——`CameraKeys.zoom_choice_in/out`；
  * **右键拖拽 rotate/tilt**（missiongui.cpp:3373-3403 cameraClicked 分支直源）：
    actualRot/Tilt = rotationInc×0.1×|delta|——dx>0 → rotateRight（yaw −，与
    camera3d.rotate 语义合并为 `rotate(−inc×0.1×dx)`）、dy>0 鼠标下拉 → tiltDown
    俯视增强；零位移不消费（返回 False）；`CameraKeys.handle_camera_drag`；
  * **视图预设 camera\_view\_preset**（Camera.cpp:2419-2426 setCameraView =
    zoomValue+tiltValue 直设 altitude/pitch + clamp；MechCmd2.cpp:1359-1389 缺省槽
    1200wu→300px/35°）：F2-F5 取槽、CTRL+F2-F5 赋槽（saved=(alt\_px, pitch\_deg)
    参数化；**prefs 持久化留后续波**——T3 验收以 E2E 证据链为准）；
  * **main.py 集成推迟裁决**：设计 §4 renderer3d 注入属后续波——main.py 多处
    `game.renderer.render(...)` 调用点 + Renderer 大协议 = 全协议适配器大工程，
    本波不做（main 零改动回归安全；true3d 入口随后续波接入）；
  * **实测坑（E2E 取证）**：(a) 固定屏偏窗失准——地形高程移动透视投影心
    （±30 world 摆位实测 y 偏 ~80px）→ 改 `camera.world_to_screen` 动态期望位；
    (b) lookAt 锚 z=0 平面而地表 z≈50——billboard dz>12 投影出屏顶（dz=6 收口）；
    (c) 岸线取景条件：摆位 4 对角陆 tile + 前方 3×5 窗 ≥8 水 tile（侧后方水域
    不入画、单邻水仅屏缘一角——两版留痕）；
  * E2E：uat\_t35 三图——全特性同框（岸线水陆同框 + Madcat walk 相位 0/4 ×2 +
    Scorch 贴花 + tracer billboard + HUD 底板 + 官方 walk 光标，机甲差分 + 各
    特性像素钉）+ 新交互链（滚轮 ×5 拉近 + 拖拽旋转 + 预设直设，三截图取景
    对比）+ 2D/3D 同布局并排（t31 手法：2D isometric 侧 + 3D 侧同纹理源）。
    单测 +12（滚轮 ×5 步距/钳制、拖拽方向量合并、预设钳制）。基线 1238
    （1158 经典 + 80 T3 系），四门禁全绿。
* 2026-12-10 终审轮（用户 6 项终审清单裁决 + 源码复核，修 3 处复刻偏差）：
  * **W5 动画解析双 bug 实锤**（终审项 1 Fall 末相位根因）：
    (a) [ase\_parser.py](../../src/pymc2/infrastructure/ase_parser.py) `_parse_animation`
    轨迹归属用 `re .search(text, 0, start)` 左most 语义 = **全文首个 NODE\_NAME**
    （官方 walk/fall 首节点恒 joint\_root）→ 全部轨迹误归 → bake 恒等空转、
    walk/Fall 相位零位移（W5 起真实资产动画从未生效——合成 fixture 单节点无此
    症状）；修 = finditer 预扫 + bisect 最近前驱（注释语义本就如此）；
    (b) 官方文件动画挂 joint\_\* 骨架、蒙皮网格经 NODE\_PARENT 挂接（同名配对
    永远打不中）→ 新增 AseScene.joints（NODE\_NAME/NODE\_PARENT/静态 NODE\_TM）
    * bake 链式世界矩阵 W(node,t)=W(parent,t)×L(t)（轨迹=父相对；缺维用 rel0
      父相对绑定补齐；delta=W(t)·W(t₀)⁻¹ 右乘世界绑定顶点）。修后 walk 相位
      迈步分化 \~20px、Fall 0vs7 差 24px；
  * **Fall 末相位锚定语义**（mech.h:121 MECH\_GESTURE\_FALLEN\_F「单帧贴地」）：
    修后末相位 48% 顶点低于地平面——原版由地形 z-buffer 遮蔽呈现贴地 →
    渲染状态改造：地形/机甲 = 深度写入 pass、水面/贴花/billboard = 深度测试
    开 + 不写深度（quad.cpp:753 MC2\_DRAWALPHA 半透明 pass 口径）；沉入部分
    被地形遮挡 = 贴地观感；
  * **贴花绘制序裁决**（终审项 3）：quad.cpp:290-299 贴花属地形 pass（:753
    水面才提交）→ 原版水下贴花被水面覆盖；旧实现贴花后画于水面之上 = 误复刻
    → 全部 e2e 改序（地形 → 贴花 → 水面 → 机甲 → 特效），t33 深水贴花旧位
    正确变不可见（改贴干岸取景）；
  * **色调差裁决**（终审项 4）：实测 2D 平地 ≈ 纹理原生 ×1.9-2.3（M2 六轮
    观感校准链 = 原版观感代理），3D Lambert 0.55/0.45 flat 仅 ×0.90 →
    校准 TERRAIN\_AMBIENT=1.1/TERRAIN\_DIFFUSE=0.9（flat ≈ ×1.81；坡面域
    \[1.1, 2.0]）——并排图两侧色调整齐（2D 土黄 vs 3D 草绿消除）；光照像素钉
    单测改常量同源推导；
  * 终审项 2（岸线硬边）：源码实证水面为几何相交硬边 + wAlpha 逐顶点波浪
    调制（quad.cpp:479-486 water&64/128 → ±frameCosAlpha）——硬边与原版一致，
    波浪 alpha 调制留后续；终审项 5（光照）= 本次校准收敛；终审项 6（水面
    入画）：uat\_t35 岸线取景水陆同框 + waterElevation 平面语义与原版一致；
  * 深度语义连带修正：GL 单测水面 plane\_z=2 过深度（z-fight 规避）、贴花/
    billboard 改平地 tile（尖峰 tile 整面遮挡实证）、HUD 混合期望值常量同源、
    t31 道路灰判据上界放开（cement 120×1.81≈217 钳出旧界）；机甲 e2e 贴地
    +0.5 防脚底 z-fight；
  * 基线 1239（+U9 轨迹归属钉），四门禁全绿；uat\_t31..t35 全量重生成
    （提亮/深度语义变更连带）。
* 2026-12-11 T4 收口（用户指令「明确未复刻的 5 个差距，参照源码赶上，要有 3D」——
  T4-1 main true3d 集成 + T4-5 水面三档 alpha + T4-4 walk/idle 两态实装；T4-2/T4-3
  资产缺失/shadow 链留痕见 §5 表）：
  * **Renderer3D 适配器**（presentation/renderer3d.py，Renderer 同协议）：GL 世界
    （GLScene 地形/水面/机甲/粒子/billboard）+ 2D 叠加 NDC HUD pass（HUD 底板/
    选中环/拖框/提示/结算遮罩 draw\_settlement\_overlay——GL 窗口面不接纳 blit）；
    程序化回退保底（GLScene.create None → 清屏 + 方块，永不抛错）；
  * **main.py 组合根分派**：create\_game projection="true3d" → Renderer3D（Game.renderer
    联合类型注解）；交互链 true3d 分派——滚轮（button 4/5 → handle\_wheel）、
    SHIFT+方向键 rotate/tilt 与 +/− zoom（先于 2D 语义消费；无 SHIFT 方向键保持
    2D 队形移动——键位共存）；camera\_ctl.\_zoom/clamp\_camera isinstance 窄化
    （true3d 滚轮已在 handle\_event 消费并 return，\_zoom 不达）；
  * **相机口径映射（实测坑 ×2）**：(a) 2D cam = 视口左上世界像素 → 3D target =
    cam + 屏半宽（视口中心）；(b) clamp\_camera true3d 分支 = 钳 target 在逻辑窗内
    （cam 可为负）——旧口径 cam.x 钳死 0 → 3D 视场 \~±96 世界 px（透视窄视场，
    MC2 默认 zoom 观感同源）无法平移到 x>736 的部署群，机甲永不入画；
  * **pak 裁剪窗对齐（实测坑 3）**：逻辑层 = 裁剪窗 40×40 tile，pak 网格全图
    （m04 119 tiles）→ Renderer3D.mission\_crop 切片（crop\_origin 起 41×41 顶点 +
    水域 tile 平移进窗坐标系）；不切则机甲 z=-37 沉底、地形/单位跨坐标系错位；
  * **bake 候选链**：mc2\_assets.mech\_ase\_stem（chassis id → ASE stem；id 实例
    后缀剥除回退——raven-01 → raven 命中 Raven.ase）；Renderer3D.\_mech\_meshes
    负缓存 + walk stem 组 bake（T4-4 两态：moving=move\_target 非空 → 相位时钟；
    静止 → 静态网格）；draw\_settlement\_overlay 联合类型窄化配套实装；
  * **T4-5 水面三档 alpha**（quad.cpp:2069-2105 直源）：\_WATER shader in\_alpha
    逐顶点（u\_alpha×v\_alpha）；TerrainMesh.water\_alphas（edge=plane−depth → 0x3f、
    deep=plane−3×depth → 0xff 后写覆盖、余 0xaf；depth≤0 退化全 1.0=旧口径恒等）；
    WaterParams 四键 AlphaDepth/Shallow/Middle/Deep（fit 浮点文本 "48.0" →
    \_as\_int float 回退坑）；renderer3d \_water\_plane\_z/\_upload\_terrain 透传；
  * **联动修复**：handle\_event shift 读取 getattr(event,"mod",0)（存量 e2e Event
    无 mod 属性——11 例回归）；camera\_ctl/main 联合类型 mypy 窄化全落；
  * E2E：uat\_t41 三图——mc2\_m04 真实包 create\_game(projection="true3d") 全链
    run\_frame（Raven/Catapult/LaoHu 真实 ASE 模型 + 官方贴图入画目检）+ 点击选中
    （world\_to\_screen → MOUSEBUTTONDOWN → selected\_ids 命中）+ SHIFT 旋转/滚轮
    zoom + walk/idle 两态截图；单测 +18（true3d 分派/逆变换往返/键位路由/相机
    平移让位 2D 队形/water\_alphas 三档数值钉/fit 四键/负缓存）。基线 1262
    （1239 经典基线 + 23 T4 系），四门禁全绿。
* 2026-12-11 T4 原版画面对比（用户质询「有没有 websearch 找 MC2 画面对比」——
  T4 波缺失此项，补做）：Sarna.net 官方 BattleTech wiki 截图存档 5 张
  （busy\_scene/beach/water\_battle/land\_bridge/furball，PRE-ALPHA 水印）下载至
  `~/.pymc2/mc2-reference/`（**版权资产零入库**——同官方资产裁决）；并排对比图
  `compare/t41_vs_original.png`（beach/busy\_scene × uat\_t41 两图，仅本地）。
  逐项差异清单（按观感权重排序）：
  1. **地形纹理连续性（最大差距）**：原版 = 大区块连续纹理，无 tile 边界感；
     我方 = 每 tile UV 0..1 平铺 grass 裁块 → 明显网格拼缝。源码口径：quad 顶点
     UV 来自 TerrTxm 编译图集坐标取样（textureData 索引 → .txm 大图内偏移），
     非 per-tile 平铺——T4-2 资产缺失 + UV 链改造（依赖 terrain 纹理资产补齐）；
  2. **机甲投影阴影**：原版机甲/物体在地形上有清晰投影（quad.cpp shadow 字节 +
     物影投射链——T4-3 留痕项的可见形态）；我方无——**T5-2 已收敛**（2026-12-12
     shadow\@30 顶点光照钳制链落地，uat\_t52 A/B 目检；物影投射链 = 哪些 tile 烘
     shadow 的编辑器逻辑，静态 pak 已含烘焙结果，无需实时投射）；
  3. **场景对象**：原版画面树/建筑/帐篷/载具密集（pak packet 1 静态对象表已解析）
     ——3D 侧 decorations/billboard 未实装（存储即接口）——**树 + 建筑链 T5-3/
     T5-3b 已收敛**（2026-12-12/13 官方 ASE mesh + TGL alpha/diffuse 纹理、
     多材质分批、实例朝向；uat\_t53 两张目检；**载具/炮塔 T5-4 已收敛**
     （2026-12-13 kind stem 分派 + ASE BITMAP 纹理回退，uat\_t54 目检）；
     帐篷散件后续波）；
     3b. **colormap 路线 T5-5 裁定关闭 → T5-11 勘误重开并收敛**（2026-12-15
     burnin jpg 内容实证 = TerrainColorMap::burnInShadows 阴影烧入的地形
     全图 colormap（非简报图——T5-5「简报图」判定勘误）；base pass 换
     burnin 真源 + 全图 UV，uat\_t511 目检；详见 §8 T5-11）；undefined.tga
     零售版同款洋红占位（原版即如此——差异考证项关闭）；
  4. **色调**：原版暖褐/沙色饱和；我方 grass 裁块偏灰绿（部分 = 取景 biome 差异，
     部分 = 贴图源差异，随 1 收敛）——**T5-8 已收敛**（2026-12-15 Data/Cameras/
     Cameras.fit 官方标定直源：Light 0xff/Ambient 0x1f/方向 pitch 22.5° yaw
     −61.25°——平地亮度 0.48 替换旧 1.81 观感代理系数，uat\_t58 目检 muted
     暖灰 + 低角度长影子 = 官方观感）；
  5. **水面**：原版浅水白泡沫 → 深水蓝渐变（与 T4-5 三档 alpha 实装同语义）——
     **T5-9 已收敛**（2026-12-15 岸线终审：packed dword alpha 归一化缺陷修复，
     uat\_t59 两档 zoom 截图浅透深实渐变可见；详见 §8 T5-9）；
     尺度注：原版宣传图 zoom 档与机甲屏占比均与我方 alt=300 缺省不同（同 zoom
     对比 = uat\_t59 far 帧滚轮拉远已目检；MC2\_VIEW 预设/持久化后续波）。行动：差异 1-3 立项
     T5 波候选（依赖链：terrain 纹理资产 → UV 图集链 → 阴影 → 对象 billboard）。
* 2026-12-11 T5-1 收口（用户指令「按方案开始 T5 波，先补齐 terrain 资产」）：
  * **txm 链全面考证（W1 判定勘误）**：textureData u32 **不是** RGBA 颜色——
    低 16 位 = Base TXM 索引（quad.cpp:110-114 getTextureHandle 直源）、高 16 位
    \= Overlay TXM 索引（Vertex.h:43-46；0xFFFF = 无 overlay）；Base 索引 →
    任务纹理清单 `Data/Textures/<mission>.lst`（null 分隔序列，m04 = 283 项）
    第 N 项；`.txm` = `%08d.%08d.txm`（baseHandle.overlayIdx）= **LZW 变体
    压缩的 64×64 RGBA8888 无头像素图**（16384 B；lzdecomp.cpp x86 asm 直源移植：
    9 位码起步、freeIndex 达 maxIndex 且宽 <12 时宽 +1、CLEAR=256 重置后下一
    code 为字面量、EOF=257、KwKwK 串 = oldChain 串 + oldSuffix）——
    infrastructure/txm.py（lz\_decomp/parse\_txm/load\_texture\_list/decode\_tile/
    base\_index/overlay\_index + pixels\_to\_surface）；
  * **资产现状全网裁决（用户裁决：双轨并行）**：m04 引用 283 txm，Shared Source
    release 仅 100（m04 命中 3 个且零使用）、alariq/mc2srcdata 复刻 repo 同源
    （757 文件中 txm 100）、myabandonware/archive.org/moddb 需人工下载——
    **base tile 纹理公开渠道不可自动补齐**；MC2AssetPack.load\_terrain\_txm 真链
    钩子已落（覆盖判定 len(tiles)/len(lst)，完整 ISO 到位即启用）；
  * **T5-1b biome 整图连续 UV（立即生效）**：TerrainMesh.quad\_uvs continuous
    口径（全局 UV = tile 坐标 × 0.125——每 8 tile 重复一次 sheet；相邻 tile
    共享边界 UV + REPEAT 平铺）+ renderer3d grass 源 = biome sheet 整图
    （1024px 连续源）——**tile 拼缝从 tiles² 量级（1600 处）降到 5 处**，uat\_t41
    重生成目检 = 大区块连续纹理、观感对齐原版（对比报告差异 1 收敛）；
    道路保持 per-tile 平铺（cement 单块纹理）；
  * 单测 +8（txm）：合成 LZW 位流钉（CLEAR+字面量/宽度增长/截断）+ 真资产钉
    （16384 B/lst 283/索引取 tile/位分解）——fixture pack\_codes 宽度状态机同步
    解码器（首版固定 9 位打包 → 10 位切换后错位，实测坑留痕）；get\_code 边界
    \= 源码 end−3 语义（末 3 字节内允许 dword 越界读，Python ljust 补 0）。
    基线 1270（1262 + 8），四门禁全绿；T5-2 阴影 / T5-3 对象 billboard 留
    下一步。
* 2026-12-11 T5-1c 资产突破（用户质询「不是已经下载了吗？」→ 复检 \~/Downloads）：
  * **RIP zip 残片 = FastFile 归档**（magic 0xCADDECAF；格式实证破译：8 B 头
    magic+numFiles + N×266 B entry{offset, csize, usize, crc, name\[250]}，
    entry 内 zlib 流；5 个下载残片全缺 central directory，逐 local header
    扫描提取）：art.fst / misc.fst / mission.fst 完整 + textures.fst 恢复
    58,282,888 B / 90,228,307 B——**5351 项全部提取成功、零失败**；
  * **纹理资产全景落地**（\~/.pymc2/mc2-assets/Data/Textures，零入库）：
    **txm 4055 个**（全部 16384 B 完整）+ lst 35 个 + Textures 根 tga 575 +
    64/ 11 tga + 64mask/ 126 + 64overlays/ 475 + Defaults/ 27 + Random\_Maps/
    5 jpg；mission.fst 提取 mc2\_m04.fit（93,755 B）+ mc2\_m04.pak（420,057 B）
    → Data/Missions/；
  * **lst 全景勘误（纠正 T5-1 考证）**：35 lst = mc2\_01..24.lst **共享库分卷**
    （100..617 项）+ **mc2\_m01..m10.lst 任务库** + tut\_03/05.lst；此前把共享
    mc2\_04.lst（283 项）误当 m04 任务清单——真任务清单 = **mc2\_m04.lst（54 项）**；
  * **解码器真资产验证**：35 lst 全量 5,937 tile 解码 **0 失败**；mc2\_m04.lst
    54 tile 蒙太奇目检 = 城镇水泥砖 + 道路覆盖（弯道/直道/十字，alpha 形状
    蒙版完好）——观感正确；
  * **pak 实测索引**（mc2\_m04.pak terrain textureData）：高频 base = 18
    （0xFFFF0012，13,080 tile）、34、233+overlay 270、237+overlay 271、
    2755（低频）；textures.fit（textures.fst 内）= 纹理集定义（MaxTerrain-
    Textures=3000 / Types=255 / Overlays=17 / Details=2 / Transitions=2000；
    TerrainType0 = water\_ocean、Type10 = cement\_1）；官方加载链：Terrain.cpp:405
    init("textures", pakFileStem) → textures.fit TerrainType 序 initTexture
    （Data/Textures/64/<TerrainName>.tga × 4 mip 各占 1 槽，TerrainId 同
    Type0 的走 16×16 空槽）→ Overlay/Detail 续编 → transitions 运行时
    combineTxm（2755 落 transitions 区，583 进）；
  * **待解**（T5-1c 接线前最后一次考证）：base 18/34/233/237 按官方序模拟落
    Undefined 类型（无 TGA）——texconv.cpp txmToTileLookup 表提示 txm 命名
    第一段可能为 hash/槽位复合值，索引→txm 文件映射未闭合；下段会话用
    mc2\_m04.lst 54 项文件名第一段数值与 pak base 索引做数值取证收口；
  * 官方链考证新证据留痕：TerrTxm.cpp:77 lst 仅作 quickLoad 存在性检查
    （magic list）；mcTextureManager::loadTexture（txmmgr.cpp:1189）按
    TGA 全路径直载 + 节点缓存；数据区块文件表结构写进本节备移植 fst.py。
* 2026-12-11 T5-1c-2 per-quad 真链纹理接线（用户指令「继续推进源码资源使用，
  再次用截图验证」）：
  * **索引语义最终收口（决定性源码）**：txm 文件名 = `%08d.%08d.txm` %
    **(typeInfo, overlayInfo)**（TerrTxm.cpp:1116/1318 createTransition 直源）；
    typeInfo = quad 四角 terrainType 打包 u32（mapdata.cpp:228-231 calcTransitions：
    v1 + v2<<8 + v3<<16 + v4<<24）；overlay = textureData 高 16 位。pak 里
    textureData 低 16 位（18/34/233…）= 官方 calcTransitions 运行后的 textures\[]
    槽位号，**不可反推源纹理；正确键 = (typeInfo, overlay)**。m04 数值取证：
    quad typeInfo 34/35 直接命中 mc2\_m04.lst 文件名第一段（唯一 miss =
    0x02020202 纯 Undefined 纯色 → 官方走 64/undefined.tga 路径不生成 txm）；
  * **官方渲染分路（quad.cpp:248+ terrainTextures2 新路径直源）**：野外 quad =
    colormap 大图单 pass（≈T5-1b biome 连续 UV，本波继续当底图）；纯 cement
    同型 quad = `<typeInfo>.00065535.txm` / `64/<TerrainName>.tga` SOLID
    单纹理；cement+overlay quad = 底图 + txm **alpha 叠加双 pass**
    （quad.cpp:275-291）。txm = 官方预编译完整合成（createTransition：
    combineTxm 地形 mask 混合 + combineOverlayTxm overlay 烘进，
    textureFromMemoryAlpha → alpha0 区 = 野外）；
  * **实现**（mc2\_assets.mission\_terrain\_atlas + renderer3d 双 pass）：
    TerrainAtlas（surface + uv\_by\_key + overlay\_tiles，64px 网格拼图 + 半纹素
    内缩 UV）；atlas 键 = cement∪overlay quad（纯野外键排除——底图职责）；
    renderer3d.\_ensure\_mesh 先建 atlas → overlay tile 集平移进裁剪窗（**mesh
    子集约定 = (col, row)**——转置 bug 实测留痕：水域/道路集错位）；
    scene3d.upload\_terrain 加 atlas\_surface/uv\_rects/road\_alpha；render\_terrain
    overlay pass = blend + depth\_mask off + **LEQUAL**（同深度草地共面叠加，
    默认 LESS 整块剔除——实测留痕）+ 原色直出（u\_ambient=1/diffuse=0——沿用
    草地 1.8× 系数会把浅灰水泥砖 clamp 成白块，实测留痕）；
    TerrainMesh.base\_covers\_all（底图铺满全部 tile——否则 txm 透明区透清屏色）；
  * **坑三连（全实测）**：① Shared Source undefined.tga = 洋红占位图
    （\_is\_magenta\_placeholder → biome 草地帧兜底）；② txm 像素 dword = GOS
    原生 **BGRA**（x86 LE）——按 RGBA 解读会 R/B 互换 + alpha 错位
    （frombytes "BGRA" 直源）；③ 地形 shader alpha 恒 1 → 透传纹理 alpha。
    RIP 版 64/undefined.tga 在 textures.fst 截断区未获取（真 undefined 内容
    待完整 ISO）；
  * 单测 +9（test\_terrain\_atlas：txm 文件名钉/洋红检测/合成 pack 全链——
    LZW 位流回写 txm + 键筛选 + 严格回退 + 真资产 56 键全命中钉）；
    e2e +2（test\_t51\_true3d\_txm\_e2e：atlas 旗标 + 城镇非草地像素断言 +
    水面共存；截图 uat\_t51 人工终审 = 草地 + 官方水泥平台/道路纹理）。
* 2026-12-12 T5-2 收口（官方机甲投影阴影链，DevSquad 五步）：
  * **源码考证（quad.cpp:786-796 直源）**：PostcompVertex.shadow = BYTE\@30
    （Vertex.h:52 布局直源：vertexNormal 3f\@0 / elevation f\@12 / textureData\@16 /
    localRGBLight\@20（官方预烘焙顶点光，prelight 未接留痕）/ terrainType\@24 /
    selected\@28 / water\@29 / shadow\@30 / highlighted\@31）；渲染公式
    `lightIntensity = vertexNormal·lightDirection; if (shadow && intensity > 0.2f)
    intensity = 0.2f` → 顶点 RGB 变暗；**单顶点语义**：quad.cpp 只查 vertices\[0]
    （quad 主顶点 = 左上）——无 4 角归并（编辑器烘焙的树/建筑投影，非实时 shadow map）；
  * **数据链**（mission\_pak）：\_SHADOW\_FLAG\_OFFSET=30 解析 → TerrainTile.shadow；
    tile 归并 water 分支保留 shadow、shadow 分支独立成 tile（单顶点语义，无扩散）；
    pak 实测 shadow 旗标顶点：m05=4297（最密）→ 510 主顶点 tile（m04=512/m01=1069/
    m03=1349/m06=916/m10=674）；m05 裁剪窗 (0,0) 全含 351 tile（目检用例选型依据）；
  * **渲染链**（scene3d/renderer3d）：TerrainMesh.shadow\_tiles（(col,row) 约定同
    road\_tiles）→ quad\_shadows()（子集 tile 序 4× 重复 per-vertex）→ shader
    `in_shadow`/`v_shadow` 钳制 `lambert = mix(lambert, min(lambert, 0.2), v_shadow)`
    （quad.cpp:788-792 直源）；机甲/贴花 VAO 补零 buffer 对齐 attribute 数（单
    program 双用途，不分裂 shader）；renderer3d.\_ensure\_mesh pak 分支平移裁剪窗
    shadow 集进 mesh；**理论亮度比**：shadow lambert 0.2 vs 正常 0.78 →
    (1.1+0.9×0.2)/(1.1+0.9×0.78) ≈ 0.71；实测全窗 A/B = 0.807（水面 + HUD 稀释）；
  * **测试坑留痕**：① quad\_shadows grass 全子集 = tiles²×4（非 tile 数×4——
    2×2 网格 = 16 corner，首版断言 (8,) 误算）；② road 子集测试须显式传
    road\_tiles（None → 空 mask → 空 flags）；③ 测试改 mesh.shadow\_tiles 后
    `r._upload_terrain()` 只重传 VAO 即生效（\_ensure\_mesh 会从 pak 数据重建
    覆盖手动改动——A/B 对照正确姿势）；④ overlay pass（road\_alpha：u\_diffuse=0）
    下 shadow 钳制自然无效化（lambert×0），overlay 原色直出为 T5-1c-2 既定裁决，
    阴影暗化由 grass 底图 pass 承载——双 pass 架构与官方单 pass 顶点光照的
    结构差异留痕；
  * 单测 +4（test\_mission\_pak：shadow\@30 解析 + 单顶点无扩散 + water 保留；
    test\_terrain\_atlas：quad\_shadows 序钉 + road 子集一致）；e2e +2
    （test\_t52\_true3d\_shadow\_e2e：m05 A/B 亮度 on\<off + pak 直源 tile 数钉 +
    截图 uat\_t52 人工终审 = A/B 并排目检 on 有 tile 对齐方形暗簇、off 无）。
    基线 1286（1280 + 6），四门禁全绿。
* 2026-12-12 T5-3 收口（场景静态对象 3D 渲染——pak packet 1 消费，DevSquad 五步）：
  * **源码考证（S1 直源实证）**：官方树外观链 = TGL ini（Data/TGL/TC1\_1.ini：
    \[TGLData] FileName0=tc1\_1 Distance0=0 / FileName1=tc1\_1L1 Distance1=1000（LOD
    远景）/ ShadowName=tc1\_1X；\[Bounds] ±20）+ **ASE 交叉 quad mesh**（TC1\_1.ase
    实测 25 顶点 15 面、z 高 0..119.5——固定几何非相机朝向 billboard，经典
    cross-billboard 双 quad）+ alpha 纹理（\*BITMAP =
    \aas1\mc2\Art\MC2\_Trees\TreeClump1\A\_TreeClump1.tga → Data/TGL/128/ 真实
    存在 128×128 alpha 通道）；外观实现类（TreeAppearance/BldgAppearance）仅头
    文件在 Shared Source（warrior.h 前向声明）——渲染语义从资产结构反推直源；
  * **类型链**：pak packet 1 ObjPlacement.obj\_type\_num → object2.pak
    ObjectTypeDef（object\_class==0 树——m05 实测 4161 棵：tc1\_1..4 × \~1000/类
    * 16 栋建筑 class=1）→ appearance\_name → Data/TGL/<name>.ase（大小写不敏感
      匹配——TGL 文件名大小写混乱实测 TC1\_1.ase/tc1\_2.ini 混排）；
  * **实现**（decor3d.py 新模块 + scene3d/renderer3d 接线）：
    build\_decoration\_batches（裁剪窗过滤：wu×0.25→全图 px→减 crop 原点；贴地
    z = mesh.height\_at——mech3d.cpp:2012 getTerrainElevation 同式；per 纹理静态
    合批——窗内实例平移合并 + 索引 per\_instance 偏移，437 棵 4 批 \~6.5k 面 =
    4 draw）；\_DECOR\_FRAGMENT\_SHADER = alpha<0.5 discard（alpha test 口径——
    无混合排序问题、深度写入正确遮挡）+ 原色直出（u\_ambient=1，官方 sprite
    预烘焙光照）；渲染序 = 水面后机甲前（深度缓冲自然遮挡；留痕：树入水下半
    段不被水面染色——水面不写深度，量小后审）；rebuild\_terrain 随地形重烘重建
    （贴地 z 依赖 mesh）；
  * **实测坑**：① ASE \*BITMAP = Windows 构建机绝对路径——POSIX Path.name 不切
    '\\'（replace→rsplit 切 basename）；② \_bake\_type None 静默剔除（ase/纹理
    缺一降级——m05 88 树类型中 84 无 ase 资产，全靠窗内 4 类型命中）；
  * **留痕不修**：建筑（m05 16 栋 class=1 全 mesh 多纹理链）→ T5-3b；TGL LOD
    （Distance1=1000 远景 <stem>L1）→ v1 近景 LOD0；\[TGLDamage] 毁坏换桩纹理
    → 接 damage 态时做；placement z（wu 旁路值）不消费——height\_at 直源；
  * 单测 +6（test\_decor3d：BITMAP basename 两态钉、合批裁剪窗/贴地/索引偏移/
    非树类剔除——monkeypatch 烘焙 CI 可跑；真资产钉 TC1\_1 烘焙 15 面 + m05
    437 棵 4 批）；e2e +2（test\_t53\_true3d\_decor\_e2e：批构建 + GL 上传 4 批 +
    对焦树簇截图 uat\_t53 人工终审 = 树冠树干成片、alpha 镂空干净、贴地无悬浮）。
    基线 1296（1286 + 10），四门禁全绿。
* 2026-12-13 T5-3b 收口（建筑渲染——decor 管线多材质扩展，DevSquad 五步）：
  * **源码考证（S1）**：m05 16 栋建筑 7 外观（RPBuilding/Greenhouse/GeodesicDome/
    GenericMilitary/ProcessingPlant/S\_HQ/Generic\_RPBuilding）；ASE 材质结构实测：
    ProcessingPlant/GeodesicDome 双 MATERIAL、其余单材质；9 张 diffuse tga 全在
    Data/TGL/128/；**mtlid 实测分布**：TC1\_1 = {0:12, 2:3}（mtlid 2 超界——树干
    面回退材质 0）、GeodesicDome = {0:147}（Windowback 材质零面引用）——分组键
    裁决 = **解析后纹理 basename**（非裸 mtlid）：mtlid 无 diffuse → 回退首个
    可用（官方单材质回退语义、全 faces 保全）；同纹理多 mtlid 合并；零面材质
    无变体；
  * **实现**（decor3d 扩展）：\_material\_bitmaps（MATERIAL N 平衡括号块扫描 →
    MAP\_DIFFUSE 后首 BITMAP；块缺位空串占位对齐索引）；\_bake\_variants per 纹理
    子网格（AseMeshNode replace faces 分组）；实例朝向 rotZ(−rotation\_deg)
    （机甲 model matrix 同约定；顶点/法线 xy 同旋转）；OBJECT\_CLASS\_BUILDING
    纳入批链（与树同管线，建筑纹理无 alpha 恒 1 直通）；DecorationBatch 加
    appearance/object\_class 观测字段（e2e 建筑批对焦消费）；
  * **实测坑**：① m05 建筑群 tile (54-63,56-63) 全在裁剪窗 (0,0) 外——e2e 换
    m04（城镇任务：347 栋、窗 (13,24) 69 栋在窗内）；② docstring 星号转义
    SyntaxWarning（Python 3.14）；③ 旋转方向未对官方逐帧考证——rotZ(−rot)
    机甲约定目检合理（墙圈/HQ 朝向自洽），精确校准留痕；
  * 单测 +4（多材质块扫描 3 钉 + 建筑类纳入/机甲类剔除）；真资产钉更新
    （TC1\_1 单变体 15 面全保、GeodesicDome 单变体 147 面、m04 391 实例 27 批、
    m05 437 棵 4 批——m05 建筑窗外留痕）；e2e 改 m04 城镇对焦
    （t53b\_true3d\_buildings.png 人工终审 = 围墙圈 + HQ + 工业建筑 + 车库群
    成型、朝向合理、贴地无悬浮，树与建筑共存）。
    基线 1302（1296 + 6），四门禁全绿。
* 2026-12-13 T5-4 收口（载具/炮塔 3D 渲染——fit 单位全类 3D 化，DevSquad 五步）：
  * **源码考证（S1）**：3D 侧现状 = 仅机甲可见——炮塔 unit id 是通用编号
    turret-N（builder P2 语义）→ mech\_ase\_stem 全 miss → 3D 不可见（m01×9/
    m04×8/m10×19 实测）；载具 id = fit 外观名（m02a：storm-06/centipede-02 ×9）
    → stem 命中但纹理链断（stem+rgb 卡不存在——载具无 MadcatRGB 式贴图卡）；
    官方纹理 = **ASE 内 BITMAP 直引**（Storm.ase→Storm.tga、Turret→Turrets.tga，
    全在 Data/TGL/128/）；尺度实测（ASE 全节点边界）：MadCat z 53 / Storm z 20 /
    Centipede z 13 / 炮塔 z 34——载具矮于机甲 ASE 直源自洽；
  * **实现**（renderer3d 单位级回退链）：\_mech\_meshes 加 kind 参数（cache key
    (id, kind)）；id 链全 miss → UNIT\_SPRITE\_NAMES\[kind] stem 分派（turret-N →
    mediumautocannonturret）；纹理 stem+rgb → ASE BITMAP basename 回退（复用
    decor3d.\_texture\_surface\_for\_ase——T5-3 链零改动共享）；\_render\_mechs
    按单位类型分派 kind（载具无 walk 相位组自动走静态 mesh——两态逻辑兼容）；
  * 单测 +5（真资产钉：storm-06 → Storm.ase 128 纹理 / turret-15 → 60 面 2 节点
    （首查 nodes\[0] 10 面误钉——全节点 60 修正留痕）/ 未知 id 负缓存口径）；
    e2e test\_t54（m02a 载具编制渲染不炸 + 对焦截图 uat\_t54 人工终审 =
    坦克/装甲车群成型贴图，与机甲同框）。
    基线 1307（1302 + 5），四门禁全绿。
* 2026-12-13 T5-5 收口（零售版资产接入对账——用户下载 OldGamesDownload 预装 rar，
  DevSquad 五步）：
  * **资产盘点（S1/S2）**：rar = 零售安装目录（Game Files）；五 fst 实测——
    textures.fst **90,228,307 B 与 RIP 考证完整大小精确一致** + art 95.6M/
    mission 35M/misc 1.6M + **tgl.fst 45.4M（RIP 版没有）**；bsdtar（macOS
    libarchive）直接可解 rar（unrar/7z 未安装）；
  * **fst.py 正式移植**（infrastructure/fst.py——T5-1c「备移植」收口）：
    0xCADDECAF 头 + N×266 B entry{offset,csize,usize,crc,name\[250]} + zlib 流；
    **双 magic**（tgl.fst = 0xFADDECAF 变体实测）；entry.crc = 官方自定义校验
    （非 zlib.crc32/adler32——实测皆不匹配，usize + zlib 流完整性为口径）；
  * **接入执行（S3）**：textures.fst 全量 5351 项重提取合并（data/textures/
    嵌套上提——零删除合并）；tgl.fst 逆向价值零裁决不做（.tgl/.agl = 官方
    运行时编译格式、非 zlib 非 raw deflate；内容零净增益——ase 0 缺失/
    128 tga 1114 全在 loose）；
  * **重大裁定（考证闭环）**：① **undefined.tga 零售版同款 = 洋红占位**
    （255,0,255, alpha 91——微软 2001 原版即如此；「ISO 取真内容」假设关闭，
    \_is\_magenta\_placeholder 兜底语义正确）；② **colormap 在零售数据不存在**
    （46 jpg 全为任务 burnin 简报图——净增 41 张落盘；T4 差异 1 的
    colormap 路线裁定关闭：官方 colormap = 运行时合成，T5-1b biome 连续 UV
    就是官方等价实现）；③ RIP 截断区损失 = 仅 burnin jpg（txm/tga/lst 字节级
    对账零缺失）；
  * 单测 +7（test\_fst：合成 fst 往返/双 magic/坏 magic/损坏跳过计数 +
    真资产钉 textures 5351/tgl 4666）；e2e 重生成 t51/t53/t54 目检 =
    渲染零回归（城镇/机甲/围墙全部正常）。基线 1314（1307 + 7），四门禁全绿。
* 2026-12-13 T5-6 收口（场景物影投射链——DevSquad 五步，用户指令「推进源码
  资源的使用，继续下一步，再次用截图验证」）：
  * **源码考证（S1）**：官方物影链 = ini `[TGLData] ShadowName` →
    `<name>X.ase` 影子网格（bdactor.cpp:3076-3093 / genactor 同构；
    SetAlphaTest+Filter）；渲染 = TG\_Shape::RenderShadows（tgl.cpp:3021-3120）
    **argb 0x3f000000**（黑 alpha 63/255）+ 影子顶点 Blinn 投射
    （tgl.cpp:2746-2761：`zFactor = up.y/lightDir.y`、xz 偏移
    −zFactor×lightDir、贴地 getTerrainElevation 重采样；up.y≤0 原位）；
    太阳 TG\_LIGHT\_INFINITE（Camera.cpp:266-268 lightYaw+45°/pitch）；机甲影
    同链（mech3d RenderShadows）后续波；
  * **覆盖审计**：m04/m05 布表装饰类型 ShadowName 链 48/50 齐（缺键
    CornerPipe/L\_TurretGenerator = 官方无影语义降级跳过）；X.ase BITMAP 缺失
    → 实心白底（RpBuildingX 实测无位图——solid alpha 直通）；
  * **实现（S3）**：decor3d.\_ini\_block\_value/\_bake\_shadow/\_merge\_shadow\_instances
    （实例旋转→Blinn 投射→贴地重采样 + ε=4px——height\_at 双线性 vs 地形三角
    插值对角失配，0.5px 实测缓坡即条纹裁剪，uat\_t56 取证）；DecorationBatch
    +shadow 旗标 / DecorationBuild +shadow\_batches；scene3d
    \_SHADOW\_FRAGMENT\_SHADER（纯黑 × 剪影纹理 alpha × u\_shadow\_alpha）+
    upload/release/render\_decoration\_shadows（blend 开 + depth\_mask 关——
    影不参与遮挡，本体批随后覆盖）；renderer3d 帧序 = 地形→水→**影**→
    对象→机甲（官方 renderShadows 同位）；TERRAIN\_LIGHT\_DIR 复用（Lambert
    与影子投射同太阳——lit 侧/影侧自洽）；
  * **观感口径**：垂直剪影 cross 投影 = 细斜条影（官方同构——非地面 blob）；
    α 0.247 × 剪影纹理 alpha（A\_TreeClump1X 类镂空），近距（alt 400）目检
    树基部左下向斜影 + 建筑基座影带，方向全场景一致；
  * 单测 +14（test\_decor3d：\_ini\_block\_value 块键/大小写/缺档、
    \_merge\_shadow\_instances Blinn 手算钉（h>0 偏移/h≤0 原位/旋转先行）、
    build 影批随本体/窗外剔除/无影类型跳过、真资产钉 tc1\_1X 6 面 + 剪影
    alpha、RpBuildingX 30 面实心、CornerPipe None、m04 26 影批/m05 4 影批）；
    e2e test\_t56 +2（m04 影批 26 上传 + alt 400 对焦截图 uat\_t56 人工终审）。
    基线 1330（1314 + 14 + 2），四门禁全绿。
* 2026-12-14 T5-7 收口（机甲物影投射链——DevSquad 五步，用户指令「推进源码
  资源的使用，继续下一步，再次用截图验证」）：
  * **源码考证（S1）**：官方机甲影 = mech3d.cpp:2834-2852
    `mechShape->RenderShadows(true)`——**投射机甲自身网格**（无独立影形，
    mechShadowShape 缺省 NULL 分支），同 TG\_Shape::RenderShadows Blinn 链 +
    argb 0x3f000000（T5-6 全套语义复用）；
  * **实现（S3）**：\_merge\_shadow\_instances **向量化改造**（numpy 逐实例批量
    旋转/偏移——机甲网格 \~3k 顶点逐帧 CPU 预算内；height\_many 参数 = 向量化
    高程采样，None 回退逐点 height\_at——装饰批构建期路径不变）；TerrainMesh
    +height\_at\_many（height\_at 同式向量化双线性）；scene3d
    render\_mech\_shadows（**动态路径**：共享 program 惰性缓存，buffer/VAO/
    纹理逐帧建释——upload\_mech 每帧上传同风格，≤10 机甲量级预算内）；
    renderer3d.\_render\_mech\_shadows（网格选取/朝向与 \_render\_mechs 全同口径
    ——moving walk 相位 + heading×22.5°），帧序 = 装饰影→**机甲影**→装饰→
    机甲（官方 renderShadows 全部先于对象绘制）；
  * **实测坑（留痕）**：e2e 取景 = game.camera 2D 地图界钳制（机甲群贴北/
    南缘对焦漂移——直调 renderer.render 绕过）；ruff B905 zip strict + mypy
    \_mech\_shadow\_program 注记（object → \_moderngl.Program）+ texture object
    cast（\_mech\_meshes 三元组注记）；
  * 单测 +2（height\_at\_many 与 height\_at 逐点等价钉、height\_many 路径与
    逐点回退 merge 产出一致钉）；e2e test\_t57 +2（逐帧影批捕获断言
    shadow=True + 南缘机甲 alt 250 特写截图 uat\_t57 人工终审 = 机甲脚下
    斜影与装饰影同向）。基线 1334（1330 + 2 + 2），四门禁全绿。
* 2026-12-15 T5-8 收口（官方色调标定——DevSquad 五步，用户指令「推进源码
  资源的使用，继续下一步，再次用截图验证」）：
  * **考证（S1）**：官方亮度公式 = quad.cpp:786-796（intensity =
    vertexNormal·eye->lightDirection；shadow 旗标钳 0.2——T5-2 已直源）+
    Camera.cpp:2965-2977 getLightRed（`intensity×light + ambient`，intensity
    ≤0 → 纯 ambient）；系数真值 = **Data/Cameras/Cameras.fit**（light 0xff /
    ambient 0x1f / LightDirPitch 22.5 / LightDirYaw −61.25）+ 方向公式
    Camera.cpp:266-268（cos(yaw+45°), sin(yaw+45°), sin(pitch°) **不归一**——
    |L|=1.071，平地 dot=0.357）；
  * **裁决（S2）**：TGL LOD 候选波论证关闭——L1 面数差仅 \~30%（树 31→21）、
    1000wu 阈值 ×0.25px 换算 = 250px 在我方相机标度（alt≥300px）恒超阈 →
    全场景恒 LOD1（净视觉增益≈0）+ 全量构建 3312ms 逐帧重建不可行；
    转差异 4 色调校准（我方旧系数 = T3-5 2D 观感代理 1.1+0.9×dot ≈ 1.81，
    为官方真值 0.48 的 **3.8× 过亮**——「偏灰绿偏亮」根因实证）；
  * **实现（S3）**：scene3d 三常量替换——TERRAIN\_LIGHT\_DIR=(0.9601,−0.2798,
    0.3827) / TERRAIN\_AMBIENT=31/255 / TERRAIN\_DIFFUSE=1.0（全 pass 地形/水/
    贴花/机甲/物影统一继承——影子方向随官方低角度太阳自动变长影带）；
    测试钉同源化（test\_scene3d\_gl 两处 Lambert 系数改常量推导 + 机甲两钉
    新像素值留痕：背光面 = 纯 ambient (24,5,5)、受光面 ≈96）；
  * **留痕**：test\_t31 灰调判据 r>150→>40（cement 120×0.479≈57——判据语义
    \= 防彩色误入非亮度）；T3-1 起的 2D/3D 色调差观察正式关闭（2D 渲染器
    自有管线不在本波范围）；
  * 单测 +2（test\_t58：Cameras.fit 常量真值钉 + 平地亮度 0.4789 钉）；
    e2e +2（同文件：标定来源自证 + m04 城镇全景截图 uat\_t58 人工终审 =
    muted 暖灰 + 墙体/建筑低角度长影带）。基线 1336（1334 + 2 + 2），四门禁
    全绿。
* 2026-12-15 T5-9 收口（差异 5 水面泡沫渐变终审——DevSquad 五步，用户指令
  「下一步三项都完成」之一）：
  * **考证（S1）**：官方 alpha 三档链全口径——Terrain.cpp:111-113 缺省 =
    **packed dword**（0x3f000000/0xaf000000/0xff000000，alpha 高字节）；
    fit 读写链 Terrain.cpp:1322/1356-1361 dword 直存；编辑器 WaterDlg.cpp:71
    `(alphaShallow>>24)&0xff` 显示、:83 `<<=24` 回写；消费 quad.cpp:2099
    `argb = (lightRGB & 0x00ffffff) + alphaMode`（packed 直加高字节）。
    mc2\_m04.fit 实测真值 0x7D000000/0xC8000000/0xFF000000 → alpha
    **125/200/255**（浅水半透/中档/深水实色）；
  * **根因（S1 实证）**：PyMC2 `load_mission_water` 直读 packed dword 存入
    `alpha_*_u8` → `_water_alpha_levels` `/255` 爆炸（2097152000/255≈8.2e6）
    → GLSL clamp 全 1.0 → **岸线三档全实色 = 差异 5 无渐变根因**（T4-5 实装
    时 uat\_t41 无水域取景未暴露）；
  * **裁决（S2）**：修读入端归一化（`_alpha_u8`：0..255 直值直通兼容旧手编
    fit + packed dword `(v>>24)&0xff` 官方形态）；消费端 `_water_alpha_levels`
    不改（读入已归一化）。水面平面/alphaDepth 换算 ×WU\_TO\_PX **考证确认原
    T4-5 口径正确**（from\_world\_heights 同域 0.25——中途误改 ×ELEVATION\_STEP\_PX
    已回滚留痕：e2e min alpha 0.784 无 edge 档反证，WU\_TO\_PX 下三档完整分布
    0.49×1865/0.78×167/1.0×368）；渲染管线/着色器零改动；
  * **实现（S3）**：mission\_pak.py `_alpha_u8` helper + load\_mission\_water 三键
    接入 + WaterParams docstring 语义更新；renderer3d 注释留痕（根因链三处）；
  * **门禁（S4）**：单测 +4（packed dword 归一化钉 m04 真值 125/200/255 +
    plane/depth ×WU\_TO\_PX 钉 + levels 0..1 回归钉）；e2e +4（test\_t59：
    mesh 级三档分布结构钉 + 岸线两档 zoom 截图 uat\_t59 default/far +
    浅/深带 ΔRGB>15 像素钉 + 中档过渡带锚）——人工目检：浅水透水床、深水
    实色、岸线过渡自然；岸滩取景点全图 (21,36)（elev 51.3 贴水面 50，
    mesh 窗内 (8,12)）；
  * **留痕**：e2e 像素钉亮度方向假设不成立（水床纹理受 shadow\@30 压暗——
    方向随任务配色），改结构性 ΔRGB 钉；视场窄（±96px）+ nonzero 序前段
    全在窗北缘——按距取景中心排序采样。基线 1344（1336 + 4 + 4），四门禁
    全绿。差异清单 1-5 全部收敛。
* 2026-12-15 T5-10 收口（TGLDamage 摧毁态——DevSquad 五步，用户指令
  「下一步三项都完成」之二）：
  * **考证（S1）**：官方摧毁链全口径——加载 genactor.cpp:115-137（ini
    `[TGLDamage]` FileName → genDmgShape；零形状 → NULL 保持正常 shape）+
    bdactor.cpp:3095-3135（树侧同构 + ShadowName 第二值毁坏态影）；触发
    bldng.cpp:1144-1153 `Building::setDamage`（damage ≥ damageLevel →
    `setStatus(OBJECT_STATUS_DESTROYED)` → appearance->setObjStatus）→
    消费 genactor.cpp:378-389（删正常 genShape → `genDmgShape->CreateFrom()`
    换装）；资产实证 tc1\_1→TCstump/TCstumpX、oak1→stumproots、pine1/2→stump、
    rpbuilding→RPBuildingDam/D\_mediumwall→D\_mediumWalldam/SmallFuelTank→Dam
    （m04 窗内树/墙/油罐毁坏链齐备，rock 类无块 → 回退正常）；
  * **裁决（S2）**：最小闭环 = 弹丸落点波及静态对象（官方炮火摧毁语义；
    will\_hit=False 散布落点同样结算）→ BattleObject.hp 递减 → destroyed →
    渲染层 destroyed 签名重建 → dmg mesh/影子分派。HP=10/命中半径 8px =
    观感裁决（官方数据无对象 HP 统一字段、\[Bounds] ±20wu=5px 过小于弹散布
    ——留痕后续波接 per-类型 ini）；位置 = tile 中心粒度（unit 同口径，渲染
    批 decor3d 独立精确换算）；index = pak ObjPlacement 枚举序（placement 无
    id 字段，decor3d 分派键同源）；
  * **实现（S3）**：domain BattleObject + service.objects + add\_object +
    \_resolve\_object\_impact（combat\_hook "object\_destroyed" 事件）+ builder
    窗内树/建筑注入（类型表缺失降级全跳过 §6.9 同口径）；decor3d
    \_damage\_assets（\[TGLDamage] FileName/ShadowName → \_bake\_variants 复用 +
    \_shadow\_mesh\_from\_name）+ \_appearance\_ini（TGL ini 大小写不敏感——pak
    appearance "RPBuilding" vs 文件 rpbuilding.ini 实测坑）+ destroyed\_ids
    分派（(type\_index, mtlid, is\_damage) 三元组键）；renderer3d 签名比对 →
    \_decor\_built 置脏显式重建（\_ensure\_mesh 已建早退不会重调——首版漏重建
    实测留痕）+ upload release+重建替换语义；
  * **意外收获（target\_z 焦点修正）**：T5 系遗留取景锚定缺陷根治——
    Camera3D.target 恒 z=0（lookAt 焦点在地形下）→ 高程区对象投影偏出画
    （m04 城镇区墙/建筑"渲染了但看不见"假象，手算 MVP 顶点屏位实证 sy 偏移
    400px）；新增 target\_z（view/position 消费——数学重验 target 点视深恒
    −alt）+ renderer3d \_sync\_target\_z（焦点 = 焦点地形面高）。修复后 m04
    城镇全景质变（墙网/炮塔/建筑群/平台完整入画——uat\_t510 取证）；
  * **门禁（S4）**：单测 +8（落点命中/摧毁/域外/重击钉 + builder 注入钉 +
    dmg mesh 分派/缺资产回退钉 + oak1 真资产链钉）；e2e +2（m04 全链弹丸
    摧毁 → 签名重建 → 两帧对照截图 uat\_t510 + 中心区像素 drift 钉 +
    instance\_count 恒定钉）；实测坑留痕：取证相机被鼠标边缘滚动拉偏
    （\_frame 居中封装）、alt=160 低空钻地形（特写不可行回退缺省）；
  * 基线 1354（1344 + 8 + 2），四门禁全绿。
* 2026-12-15 T5-11 收口（colormap burnin 全图真链——DevSquad 五步，用户指令
  「下一步三项都完成」之三；原「任务简报 burnin jpg UI」立项前提勘误改向）：
  * **考证（S1）反转**：46 张 jpg 命名 = `<mission>.burnin.jpg`（mc2\_01..18
    * e3demo）→ 消费链官方全库 grep = terrtxm2.cpp TerrainColorMap
      （L1271-1278 burnin 缓存 open 直用 / L1322-1356 writeIdULong 系 / :960
      burnInShadows）→ 内容实证 mc2\_04.burnin.jpg = **阴影/光照烧入的地形
      全图 colormap**（草地/平台纹理 + 树影/物影阵列清晰可见）——T5-5
      「任务简报图」判定勘误留痕（简报 UI 任务作废，改向 colormap 真链）；
      uv = 全图网格（numTexturesAcross × fractionPerTexture——terrtxm2.h:49-56），
      每 tile UV = 1/tiles\_per\_side + crop 偏移（m04 burnin 1536²、119 tile）；
  * **裁决（S2）**：base pass 换 burnin 全图（官方 colormap 真源，含烧入
    阴影/光照）替代 biome sheet 近似；overlay/cement 子集保留 T5-1c-2 图集
    链（独立 pass 不动）；T5-2 顶点 shadow 链保留（官方双层：colormap 烧入
    影 + 顶点 shadow 光照——uat\_t511 目检无过曝）；无 burnin 任务 → biome
    回退（零破坏）；原简报 UI 立项作废（S1 前提推翻，文档留痕）；
  * **实现（S3）**：mc2\_assets.mission\_burnin（jpg load + 缓存）；
    renderer3d.mission\_name 字段 + \_terrain\_textures burnin 优先（UV
    per\_tile=1/119 + origin=crop/119——u=col/v=row 口径，首版断言写反实测
    修正）；scene3d upload\_terrain/\_build\_tile\_vao/quad\_uvs uv\_per\_tile/
    uv\_origin 透传（continuous 分支消费）；main.create\_game/CLI mission\_name
    透传；
  * **门禁（S4）**：e2e +2（uat\_t511：base 接管结构钉——burnin 1536² 非
    tile 面 + UV 1/119 + crop 偏移钉 + 城镇全景截图目检 = 水泥平台真纹理 +
    烧入阴影自然 + 树影阵列还原（左下斜带 = burnin 原图真实内容）+ UV 无
    错位）；全量回归无断言破坏（target\_z 取景修正后同帧对照）；
  * 基线 1356（1354 + 2），四门禁全绿。差异清单 3b 重开即收敛——1/2/3/3b/4/5
    全部收敛。
* 2026-12-15 T6-1 收口（A1 实时动态影——DevSquad 五步，用户指令「按 review
  优先级逐一推进」：A1 动态影 > A3 纹理超分 > C1 任务编辑器 > D1 变速，
  REPLICATION\_REVIEW\_20261215.md §3/§4）：
  * **考证（S1）**：moderngl 5.13 能力双栈实证——ctx.depth\_texture + 无色附件
    ctx.framebuffer(depth\_attachment=…)（GL 4.1 Metal macOS ✓ / CI mesa llvmpipe
    GL 4.5 ✓）；深度纹理 sampler2D 采样 .r = depth 0..1 ✓；回读 dt.read()
    （5.13 无 Framebuffer.read\_depth——实测留痕）。官方影子链现状：地形 =
    pak 烘焙 shadow 字节（编辑器期，T5-2 顶点光钳制）+ 物体 = blob 投影
    （T5-6/T5-7，tgl.cpp:3079 alpha 0x3f）——无运行时地形自阴影。
  * **裁决（S2）**：深度图内容 = **地形高度场 only**——机甲/装饰保留官方
    blob 链（进深度图会与 blob 双重变暗）；新增能力 = ①丘陵实时自阴影
    （2.18 crater 破坏后 rebuild→upload 逐帧跟随 = 真动态）②机甲受丘陵影
    （机甲 shader 与地形同源 \_TERRAIN\_FRAGMENT\_SHADER）。融合 =
    max(官方烘焙旗标, 深度图采样) 同一 min(lambert, 0.2) 钳制域（T5-2 语义
    不变）。**分域采样**：地形 fragment——官方 pak 会话关（burnin 已烘焙
    官方影，叠加破坏 T5-11 观感）、程序化地形开（补位）；机甲恒开（受影 =
    官方「机甲采样地形光」语义等价，真动态）。技术口径：depth 1024² f32 +
    3×3 PCF + NDC bias 0.002（= 深度域 6 世界 px，texel 2.4px × 45° 坡误差
    余量 8×）；光矩阵 light\_view\_proj = 正交盒（半对角 + max\_z×3 + 64 拉伸
    余量——L 仰角 20.5° 拉伸比 2.68 直源）eye 在**光侧**（首版 eye 反侧 +
    u\_shadow\_map 漏绑 unit 0 → 全屏误判阴影，两坑实测留痕）。降级：深度
    资源构造失败 → \_shadow=None → u\_shadow\_on=0（GLScene 降级先例）；
    render\_frame 复位 \_shadow\_drawn → 未跑深度 pass 的帧采样关（存量像素
    钉零扰动）。
  * **实现（S3）**：scene3d.py——\_DEPTH\_VERTEX/FRAGMENT\_SHADER（空 fragment
    depth-only）、light\_view\_proj（模块函数，单测直测）、\_ShadowPass（program/
    texture/fbo/深度 VAO 缓存，upload\_terrain 刷新）、\_apply\_shadow\_uniforms
    （terrain/mech program 共用，sampling 分域参数）、\_TERRAIN\_VERTEX\_SHADER
    +u\_model/v\_world、\_TERRAIN\_FRAGMENT\_SHADER +shadow\_sample()（3×3 PCF +
    越界钳制）、\_build\_tile\_vao 返回 (vao, pos\_buf, idx\_buf)（深度 VAO 复用
    同源 Buffer——moderngl VAO 绑 program，独立 light program 不能复用主
    VAO）；renderer3d.py——render() 序列 render\_frame → render\_shadow\_map →
    render\_terrain，\_upload\_terrain 传 terrain\_shadow\_sampling=（pak 会话
    False）。
  * **门禁（S4）**：单测 +8（test\_t61\_true3d\_shadow\_map——light\_view\_proj
    数学 4：中心 NDC 原点/深度沿 L 递增/8 角全域/影子拉伸余量；GL 冒烟 4：
    高台实时影 58 vs 86（Δ28 数学锚）/机甲受影 204→64/pak 分域开关关采样/
    30 帧预算 ≤2.0s）；e2e +3（test\_t61\_true3d\_shadow\_e2e——结构钉：深度
    pass 构建+light\_vp+\_shadow\_drawn+pak 地形采样关；m04 截图 2 张目检 =
    官方观感保持（T5-11 基线同款暗域 = burnin 水域/暗色地形，非实时影））。
    测试坑留痕：合成盒绕序定法线方向——光来自东受光面 = 东面（+x 法线），
    yaw −90 机位 face-on（西面恒 ambient——首版机位/面判定双错留痕）；
    off-screen 探针 3×3 均值除零（视锥半宽 139px 口径——控制点须在画内）。
  * 基线 1367（1356 + 11），四门禁全绿。A1 收口 → 下一项 A3 纹理超分。
* 2026-12-15 T6-1 CI 修复波（CI llvmpipe 失败 2 例 + 本地 NEAREST 后受光区
  半影误判——三根因同日收敛）：
  * **根因 1（CI 全屏误判阴影）**：float 深度纹理（DEPTH\_COMPONENT32F）LINEAR
    滤波在 llvmpipe 不可滤 → 采样恒 0 → `reference - bias > 0` 恒真（Metal
    LINEAR 正常——双栈行为分叉）。修复 = 深度纹理强制 NEAREST（0x2600——深度
    纹理滤波全栈保证口径；PCF = 9 tap 近邻采样等价）。
  * **根因 2（受光区半影带）**：NEAREST 暴露光视锥几何缺陷——首版两轴共用 XY
    半对角半宽（1113px），而地面沿光系 up 轴被压缩 \~20×（up 轴 z 分量 0.874
    主导）→ v texel ≈ 20 世界 px、平地深度梯度 0.0019/texel > bias 0.002 →
    受光点 ±1 texel PCF tap 误判（G=77 半影带扫描线实证）。修复 =
    **逐轴紧致光视锥**：场景 8 角投影 right/up 轴分别取包络 + pad64/pad\_z200
    ——v texel ≈ 0.7px、梯度降 \~30×，深度精度同步提升（深度图 stored≈analytic
    对照钉 -0.0006..-0.0017 = texel 量化域）。
  * **根因 3（紧致视锥首版 near/far 反转）**：z\_views 符号笔误（−light 应为
    +light——view 第 2 行 = −look = +light 口径）→ near/far 域翻转 → 影子
    全失效。单测 4 例当场拦截（本地绿 CI 前修复）。
  * 修复后：单测 24/24（t61 8 + scene3d\_gl 16）；四门禁全绿重跑。
* 2026-12-15 T6-1 终收口（CI 1da37da success——颜色编码深度根因）：
  * CI 诊断钉实证：深度图内容正常（min<0.5\<max 过）但采样全判影 → llvmpipe
    **深度纹理写入正常、着色器采样恒 0**（readback 伪通过——24bit 整数误读
    f4 也可能过钉，非真证据）。裁决 = 绕开深度纹理采样语义分歧：深度编码进
    **f4 颜色附件**（\_DEPTH\_FRAGMENT\_SHADER gl\_FragCoord.z 顶点插值直出）+
    深度 renderbuffer 仅服务 pass 内最近片元裁决（不可采样、零栈间分歧）。
    NEAREST 保留（f4 线性滤波可滤性栈间不保证）。中间坑留痕：framebuffer
    kwarg = `color_attachments`（列表）非 `color_attachment`——构造抛错被
    降级吞掉 → 全关采样（mypy stub 单独拦截）。
  * CI success（1da37da）；本地全量 1367。A1 正式收口（三提交链
    6c5e5bc → b433e80 → 1da37da）。
* 2026-12-15 T6-2 收口（A3 纹理超分——DevSquad 五步，优先级 A1 > A3）：
  * **裁决（S2）**：挂点 = `create_texture_from_surface` 上传前 ×4 smoothscale
    （单挂点覆盖地形/水面/图集/机甲/装饰/贴花全链）；门控 = max(w,h) ≤128px
    自动判定（官方 base/txm 单 tile/overlay/水帧/贴花/单位 sprite 全命中）；
    burnin 1536²/biome 1024² 整图跳过；HUD/光标走 \_create\_sprite\_texture 不经
    此处；env `PYMC2_TEXTURE_SUPERSAMPLE=0` 回退对照；显式 supersample=True =
    操作者覆盖（图集 64px 低清 tile 预拼合语义确定——自动门控会误判 512px 级
    图集为高清整图，e2e 实测留痕）。资产零入库（运行时插值，不改 pak/txm）；
    色调不变（smoothscale 无色彩偏移）；mipmap 三线性链不变；图集 UV 归一化 +
    64px 口径半纹素内缩裕度放大后更安全。
  * **实现（S3）**：scene3d.py——常量三件（\_SUPERSAMPLE\_MAX\_SOURCE\_PX=128/
    \_FACTOR=4/\_MAX\_UPLOAD\_PX=4096）+ GLScene.texture\_supersample（env 读）
    * create\_texture\_from\_surface(supersample kwarg)（convert\_alpha 后
      smoothscale 再 tobytes）；upload\_terrain 图集分支显式 True。
  * **门禁（S4）**：单测 +6（test\_t62——64→256/128→512 门控/1536 整图跳过/
    env 关/显式覆盖/纯色渲染不变式 G=86±2）；e2e +2（test\_t62——m04 真链
    结构钉：burnin 1536 不变 + 图集 512×448→2048×1792 + 截图目检）。
    回归：t61/scene3d\_gl 全绿（超分不改纯色内容——既有像素钉零扰动）。
  * 基线 1375（1367 + 6 单测 + 2 e2e），四门禁全绿。A3 收口（commit c849a8d）。
* 2026-12-15 T6-3 收口（D1 变速——DevSquad 五步，优先级 A1 > A3 > C1 > D1
  的第 4 项；S1 考证 = run\_frame 时钟链）：
  * **裁决（S2）**：`Game.time_scale` 战场时间流倍率，档位 = (0.25, 0.5, 1.0,
    2.0, 4.0)；键位 `[`/`]`（TIME\_SCALE\_DOWN/UP——键位空闲已核）。缩放点 =
    run\_frame 模拟段入口 `dt_sim = dt × time_scale`（service.tick/fx/
    advance\_animation 全随战场时间——walk 相位与移动同步）；`update_camera(dt)`
    保持真实 dt（相机手感不随变速——现代 RTS 惯例）；暂停/结算 overlay/UI
    计时不缩放。HUD 提示条非原速显示倍速（`2x`/`0.25x`——玩家可知状态）。
  * **实现（S3）**：main.py——TIME\_SCALES/TIME\_SCALE\_\*\_KEY 常量 + Game
    .time\_scale 字段 + handle\_event 路由 + \_shift\_time\_scale（非法值回退 1.0）
    * run\_frame dt\_sim 缩放 + render(time\_scale=) 透传；renderer.py 经典
      Renderer.render 接受 kwarg 忽略（Renderer 同协议）；renderer3d.py
      render(time\_scale) 注入 \_time\_scale → hint。
  * **门禁（S4）**：单测 +5（test\_t63——档位步进/两端钳制/非法回退/键位路由/
    4× 位移钉：同指令同帧数 4× 位移 > 1× 的 2 倍宽阈容 combat 扰动/渲染注入
    钉）。测试坑留痕：TacticalOrder 构造 = 位置参数（order\_type, unit\_ids,
    origin, target, target\_id, tick）——keyword target 无此形参。
  * 基线 1380（1375 + 5），四门禁全绿。D1 收口 → 复现度 review 四优先级
    （A1 > A3 > C1 > D1）中 C1 任务编辑器待立项（体量大，独立波）。
* 2026-12-15 T6-4 收口（C1 任务编辑器 MVP——DevSquad 五步，独立设计文档
  docs/MAP\_EDITOR\_DESIGN\_20261215.md）：
  * **裁决（S2）**：MVP = JSON 格式（data/editor/，逻辑层原生 0-3 域——不写
    二进制 pak，官方导出 v2 留痕）+ 顶视画刷 GUI（presentation/editor.py——
    高程 raise/lower 钳制 + 水域切换 + 单位放置轮换 px-01→px-02→ex-01 +
    擦除；键位 1-5/T/S/ESC）+ 试玩闭环（services/editor\_map.py builder——
    ElevationGrid 直构 + MissionTerrain 等价物 tile×64wu + 水域旗标 → 3D
    pak 路径消费）。软校验：空 chassis 拒绝、未知 chassis 优雅回退程序化
    绘制（首版硬白名单误判 px-01/UNIT\_SPRITE\_NAMES 仅有 vehicle/turret——
    实测留痕改软校验）。
  * **实现（S3）**：presentation/editor.py（EditorState/draw\_editor/
    handle\_editor\_event/save\_editor\_map/load\_editor\_map——save 白名单防目录
    越界、load schema 钳制）+ services/editor\_map.py（build\_battle\_from\_editor
    → EditorMapBattle）+ main.py（--editor GUI 会话 / --editor-map 试玩会话——
    胜负 = 一方全灭 settlement；编辑器 IO 副作用在组合根，state 纯数据）+
    data/editor/custom\_01.json 示例地图（丘陵带/水域/三单位）。
  * **门禁（S4）**：单测 +12（state 画刷钳制/去重/轮换/挪动语义、save-load
    往返、目录越界拒绝、schema 钳制/size 拒绝、builder 构建/空 chassis/
    无单位/未知回退）；e2e +5（画布画刷涂抹+保存重载、示例地图加载、试玩
    全链 true3d 网格断言、胜负语义、截图目检 ×2——画布工具栏/试玩丘陵+水域
    渲染）。测试坑留痕：Mech 无 heading 构造形参（构造后赋值）；Mech.hull
    只读（敌方全灭 = mechs 字典过滤）；画刷去重 \_last\_paint 跨工具持续
    （真实路径 mouseup 复位——测试直 paint 需手动复位）；canvas 布局
    tile\_px=18/origin(280,41) 探针坐标。
  * 基线 1397（1380 + 17），四门禁全绿。C1 MVP 收口 → review 四优先级
    （A1 > A3 > C1 > D1）全部落地；后续波池 = pak 二进制导出/静态对象
    放置/编辑器内即时试玩。
* 2026-12-15 T6-5 收口（用户旅程 e2e 缺口审计补齐——用户质询「是否已 e2e
  用户旅程测试客户可用的各种操作」）：
  * **审计**：输入面 12 类玩家操作逐项检索 e2e 证据——10 类有旅程覆盖
    （框选/右键/WASD/Q 托管/编队/暂停/存读档/Lab/驾驶员/相机/简报结算/
    编辑器）；2 类仅 unit 层 = **JumpJet J 全链**与**变速 \[ / ] 全链**。
  * **补齐（S3/S4）**：tests/e2e/test\_t65\_user\_journey\_gaps\_e2e.py——J 键
    （选中→KEYDOWN→jump\_toward→位移>16px→5s 冷却二次拒绝）+ \[ / ]（键位
    全链→run\_frame 2× 缩放位移域→HUD \_time\_scale 注入→原速恢复）。
    测试坑留痕：selected\_ids 必须 list（服务端 primary 取 \[0]——set 不可
    下标）；跳跃位移动画结束才结算（30 帧不够，150 帧落位）；测试目标
    tile 撞 (8,10) 友军 px-02 出生格 = 占用校验正确拒绝（负例实证）；
    classic Renderer 补 \_time\_scale 存储（HUD 断言消费——v1 不绘制文本）。
  * **机制实现度评估**（用户质询「是否按源代码完成整个机制的实现」）：三档
    口径——直源对齐（相机/光照/水 alpha/物影/TGLDamage/burnin/解析链，带
    行号留痕）；同构近似（AI 决策/经济数值/ABL 15/238 函数）；未接远期池
    （MC2\_VIEW/Getup-Hit 动画/帐篷/BGM/.arm/pak 导出）。「整个机制 100%」
    不成立——未公开源码域为同构近似、官方资产缺失域为程序化回退，均留痕。
  * 基线 1400（1397 + 3），四门禁全绿。
* 2026-12-15 T6-6 游戏指南验证波（用户指令「出一份游戏指南，并验证确保
  这份指南中的操作都可运行」）：
  * **交付**：docs/GAME_GUIDE_20261215.md（§1 CLI / §2 鼠标 / §3 键盘 /
    §4 真3D相机 / §5 界面 / §6 编辑器 / §7 流程）+
    tests/e2e/test\_t66\_game\_guide\_e2e.py——指南 §2-§4 每条操作 14 用例
    自动复演（鼠标 4 / 键盘 9 / 真3D 相机 1；§6 编辑器由 test\_t64 引用）。
  * **验证发现的 2 处指南口径偏差（非代码 bug，均为官方语义钉）**：
    1. §2 滚轮——初稿写「top 三档」实错：滚轮三档缩放为 **isometric
       专属**（camera\_ctl.\_zoom top 整路 no-op，FR-4.1 回归钉）。指南改
       「isometric 三档；true3d 连续步进；top 无缩放」；测试改 iso 投影断言
       zoom\_index 变化。
    2. §4 SHIFT+方向键——realRotation 累进器官方语义（missiongui.cpp:
       2579-2601）：单帧累加 6000×16.7/15000≈6.68° < 步进桶 11.25°，单击
       一次不旋转、按住连续帧累进才步进（探针实证第二次调用 yaw=11.25）。
       指南改「按住 SHIFT+方向键连续旋转（11.25° 步进）」；测试改 4 连
       KEYDOWN（按住语义）断言 yaw 变化。
  * 门禁：ruff format/check + mypy strict（-p pymc2，74 文件）+ t66
    14/14 + 全量 pytest 绿（基线 1400+2 复演改写=1400）。

