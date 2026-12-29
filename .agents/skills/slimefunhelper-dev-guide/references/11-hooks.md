# `hooks/` 外部模组兼容支持

`me.matl114.hooks` 目录下的兼容层统一遵循 **`IHooks` 接口 + `getInstance()` 安全探测降级**模式，防止未安装可选前置模组时发生类加载崩溃：

## 1. `BaritoneHooks`

- **位置**：`me.matl114.hooks.BaritoneHooks`
- **加载探测**：依次尝试 `MeteorBaritoneImpl` $\rightarrow$ `UnknownBaritoneImpl` $\rightarrow$ `Default`；调用前可通过 `isBaritoneAPISupported()` / `isBaritoneVersionSupported()` 判断可用性。
- **核心能力**：
  - **指令与配置映射**：`handleCommand(cmd)`、`getCommandPrefix()`、`getAllSettings()`、`getSetting(name)`（统一包装为 `ValueAccessor<?>`）。
  - **寻路与鞘翅控制**：`setBaritoneCurrentGoal(IPathGoal)`（自动转换 `GoalBlockPos`、`GoalNear`、`GoalNearBlockPos`、`GoalList`、`GoalFollow`、`GoalDynamic`、`GoalDirection`）、`setBaritoneCurrentPathingDestination(pos)`、`setBaritoneCurrentElytraDestination(pos)`、`cancelBaritone()`、`isBaritonePathing()`、`isBaritoneGoalPathingActive()`、`isBaritoneElytraProcessing()`。
  - **视角与事件转发**：`getBaritoneCurrentMoveRot(player)`、`updateBaritoneLookTarget(pitch, yaw)`，并暴露 `landingEvent`、`elytraPrePathingEvent`、`elytraPathingEvent`、`moveRotEvent` 通道。

## 2. `ViaFabricPlusHooks` 与 `ViaProtocols`

- **位置**：`me.matl114.hooks.ViaFabricPlusHooks`、`me.matl114.hooks.ViaProtocols`
- **加载探测**：依次尝试 `Impl`（新版 `ViaFabricPlus.getImpl()`）$\rightarrow$ `ImplOld`（旧版 `ProtocolTranslator`）$\rightarrow$ `ImplWTF` $\rightarrow$ `Default`。
- **核心能力**：
  - **版本探测与协议开关**：`isViaEnabled()`、`getCurrentVersion()`（返回 `SupportVersion`），以及反作弊/版本特性快捷判断：
    - `ViaFabricPlusHooks.isSupportEndTick()`（`>= 1.21.2`）
    - `ViaFabricPlusHooks.isSupportDupRot()`（`<= 1.20.7`）
    - `ViaFabricPlusHooks.isSupportInstaSneak()`（`>= 1.21.6`）
  - **跨版本底层发包**：通过 `createViaPacket()` 获取 `ViaPacketWrapper`，配合 `ViaProtocols` 常量（如 `ViaProtocols.V1_21_9_TO_1_21_11`）写入协议包类型与字段并调用 `scheduleSendToServer(...)`。

## 3. 其他内置 Hooks

- **`LitematicaHooks`**：提供投影世界访问（`getSchematicWorld()`）、EasyPlace 点击计算（`getEasyPlaceClickedPosition(...)`）、`isEasyPlaceEnabled()` 与 `isPositionWithinRange(pos)`。
- **`MeteorHooks`**：提供 Meteor 好友判定 `isFriend(playerName)`。
- **`XaeroHooks`**：聚合 XaeroWorldMap / XaeroMinimap / XaeroPlus（`isXaeroWorldMapEnable()`、`isXaeroMiniMapEnable()`、`isXaeroPlusEnable()`、`getMapDrawFactory()`、`getWaypointFactory()` 及地图右键菜单事件 `worldMapRightClickOption`、右键拖动选区菜单事件 `worldMapRightClickRegion`）。
- **`IMBlockerHooks`**：提供输入法状态切换联动（`setPreferredState(boolean)`、`setEnglishState(boolean)`）。
- **`hooks/mixin/*`**：存放对 Baritone、Meteor、Sodium（Xray 渲染适配）、ViaVersion 与 Xaero 的定向 Mixin 补丁。
