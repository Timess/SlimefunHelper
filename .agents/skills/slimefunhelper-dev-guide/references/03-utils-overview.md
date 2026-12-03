# `utils/` 与 `hacks/utils/` 常见工具概述

## 1. `me.matl114.utils`（通用底层与基础设施工具）

与具体功能模块状态解耦，提供基础数据结构、Minecraft 通用包装与底层能力：

- **物品与背包**：
  - `InventoryUtils`：玩家背包/热键栏物品检索、`findPlayerBackpackSlot` 等（内部自动映射 `playerScreenHandler` 与服务端当前 `ScreenHandler` 槽位）。
  - `ItemStackUtils`：DataComponent/Patch 读写、Tooltip/HideFlag 工具、物品清理与附魔等级读取。
  - `ScreenUtils`：鼠标坐标、悬停槽位、`getOpenScreenFuture()` / `getOpenMountScreenFuture()` 等开箱等待回调范式。
- **调试、文本与颜色**：
  - `Debug`：`info`、`chat`、`debug` 底层日志与游戏内消息输出；**在 `BaseModule` 模块内部向聊天栏播报时，优先使用基类的 `log(...)` / `logI18N(...)` / `logSub(...)` / `logI18NSub(...)`（自动带 `[模块名]` 前缀），不要手拼前缀直接调 `Debug.chat(...)`**（详见 [01-module-framework.md](01-module-framework.md#5-模块聊天播报basemodulelog优先于-debugchat)）。
  - `ChatUtils`：传统颜色字符串转 `MutableText`、多行宽度分割与 Unicode 字符处理。
  - `ColorUtils`：RGB/RGBA 整型与 `Color` 转换、透明度调节。
- **渲染（`render/`）**：
  - `render/`：3D/2D 渲染基元（矩形、三角面、UV）与收集器（业务渲染工具另见下方 `hacks.utils.RenderUtils` / `render/`）。
- **碰撞优化与检测（`CollisionUtil`）**：
  - `CollisionUtil`：高速 AABB / `VoxelShape` 碰撞检测、相交方块位置查询（`getIntersectingBlockPositions`）、实体与世界碰撞箱裁剪（配合 `world/` 下形状缓存）。
- **世界（`world/`）**：
  - `world/`：方块坐标、区域坐标、区块遍历、容器位置与面/形状缓存结构。
- **算法**：
  - `MathUtils`（位打包 `packInt`、`squaredMagnitude` 等数学与向量运算）。
  - `algorithms/`：`StateMachine`（状态机架构另见 [12-state-machine.md](12-state-machine.md)）及寻路、聚类、序列执行等算法基元。
- **MC 相关工具**：
  - `RegistryUtils`：Minecraft 注册表检索与正则白名单解析（`parseWhiteList`）。
  - `ResourceUtils`：从 `ResourceManager` 资源包按命名空间与路径模式查询资源（`lookupResources`）。
  - `NBTUtils`：Minecraft NBT 标签安全路径读写与转换。
- **结构化数据、容器与序列化**：
  - `CodecUtils`（含 `codecs/`）、`CollectionUtils`、`EncryptUtils`、`FileUtils`、`WindowUtils`。
  - `collections/`：二维点、树节点、位集、元数据等通用集合与数据结构。
  - `inventory/`、`itemdb/`：只读/数组/槽位 `Inventory` 包装与物品数据库条目结构。
- **基础 UI 输入交互抽象（`config/` 与 `AttrKeyValue`）**：
  - `config/`（`AttrKeyValue` 体系）与 `config/kv/`：统一“字符串编解码 + 校验 + UI 输入控件生成”，提供布尔/数值/枚举/列表/热键/NBT/注册表/类型转换等键值适配器。
- **指令树与参数解析（`commands/`）**：
  - `CommandUtils`、`CommandPermissionCalculator`。
  - 子包 `commands/`：包含 `commandGroup/`（指令树与子命令分发）、`params/`（参数读取与流式解析）及 `interruption/`（指令错误中断体系）。
- **反射与字节码**：
  - `ReflectUtils`、`ASMUtils`、`ByteCodeUtils`、`CustomClassLoader`、`ApiMethod`、`RuntimeAbort`。
- **世界生成（`worldgen/`）**：
  - 子包 `worldgen/`（含 `features/`、`structures/`、`terrain/`、`loot/`）：地牢、远古城市、末地城、矿井、附魔金苹果等种子/结构/战利品预测工具。

## 2. `me.matl114.hacks.utils`（面向功能模块的业务工具与状态管理器）

紧密结合游戏机制、反作弊兼容与模块业务需求：

- **交互、世界与破坏/放置**：
  - `InteractUtils`：方块放置状态预测, 放置条件判定等。
  - `RaycastUtils` / `RayCastCalculator`：方块/实体射线检测与 `BlockHitResult` 构造。
  - `SimilarBlockUtils`：同类方块判定与 `BlockState` 属性复制。
  - `WorldUtils`：`predictSequencedAction` 序列动作预测、区块扫描、Waypoint 与玩家列表查询。
  - `FarmingUtils`：作物/繁殖物品与种植交互判定。
  - 子包 `interact/`：交互调度队列、请求抽象以及箱子/末影箱/潜影盒/工作站等容器放置管理。
- **实体、运动、视角与伤害计算**：
  - `EntityUtils`：实体有效性判定、`getSafeYaw` / `getSafePitch` / `normalizeYaw` 等角度安全工具。
  - `RotationUtils`：角度计算辅助。
  - `PlayerInputUtils`：多来源 `Input` 构造及核心的 `tryCorrectMovementInput(...)`（MoveFix 视角/移动方向修正）。
  - `AttributeUtils`、`DamageUtils`、`ExplosionUtils`（水晶/重生锚伤害计算）、`EnchantmentUtils`。
  - 子包 `entity/`：合法移动修改管道（`LegalMovementManager`）、实体状态快照与回滚、位置预测器及假人/相机实体。
  - 子包 `move/`：旋转封装、鞘翅运动与降落控制、生存调度器（[10-survival-schedulars.md](10-survival-schedulars.md)）与本地寻路求解器。
- **MC相关模块**：
  - `ClientUtils`：在线/连接状态、服务端插件与命令 Tab 补全查询。
  - `CommonUtils`：当前服务器/世界名、维度、已加载区块遍历。
  - `NetworkUtils`：预测序列号 `generateNextSequence` / `restoreSequence` 与 `ByteBuf` 创建。
  - `HotKeyUtils`：按键可触发状态校验（`isValidState` / `isValidNonInputState`）与开关包装。
  - `ItemCache`、`RemoteCommandExecution`。
- **渲染**：
  - `RenderUtils`：相机位置/朝向及基于 `RegionPos` 的区域渲染偏移（避免大坐标浮点抖动）。
  - 子包 `render/`：几何/实体渲染收集器、实体轮廓渲染、物品展示及遮罩后处理渲染工具。
- **GUI 与控件**：
  - 子包 `clickgui/`：ClickGUI 风格配置、经典/滑块/子页面工厂及主界面。
  - 子包 `gui/`、`widgets/`、`chat/`：物品编辑器、背包/交易信息界面、按钮/对齐/样式配置及聊天输入框控件。
- **GUI 与数据结构桥梁（`config/`）**：
  - 子包 `config/`：提供 `GuiSetting`、`NBTParsable` 及坐标/向量/颜色/正则/字符串格式/基础类型/物品模板等封装，负责把模块配置数据结构桥接到 NBT/Codec 序列化与 GUI 编辑控件（另见 `module-creation` 技能中的 `NBTType`/`AttrKeyValue` 链）。
- **配方**：
  - 子包 `recipes/`：配方条目、材料匹配、网络/特殊合成规则与包装。
- **生存**：
  - 子包 `survival/`（含 `inventory/`）：经验修补、仓库存储、自动补给、鞘翅补给、工具分类与附魔路径规划管理。
- **执行器与世界存储**：
  - 子包 `tasks/`：计数器、按键状态、定时等 Tick 级状态执行器。
  - 子包 `world/`（含 `multiblock/`）：世界/区块/方块/实体存储追踪、矿石分类与多方块结构匹配。
