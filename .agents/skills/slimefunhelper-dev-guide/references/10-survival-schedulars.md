# 生存自动化调度器（`PathingSchedular` 与 `AdjustmentSchedular`）

> 两者共享全局配置模块 **`me.matl114.hacks.modules.survival.SchedularSettings`**（寻路引擎 `EngineType.BARITONE` / `NONE`、自动补给/卸货开关、箱子扫描范围 `scannChestRange`、自动扩展潜影盒/箱子、暂停/重置热键与调试渲染颜色）。

## 1. `AdjustmentSchedular`（近距离局部走位微调）

- **位置**：`me.matl114.hacks.utils.move.AdjustmentSchedular`
- **适用场景**：目标在玩家附近（默认 `adjustRange = 1.5`）时的精细站位对齐、绕小障碍物或远离目标（`opposite(true)`）。内部结合 `LocalPathPlanner` 规划与碰撞检测，通过 `PlayerInputManager.INSTANCE.addInputModifier(..., 0)` 施加按键移动与垂直水/梯调整（同时配合 `RotationManager` 控制朝向）。
- **标准用法**（参考 `AutoFarm`、`AutoTrade`、`AutoLibrarian`）：
  1. 配置参数：`adjustmentSchedular.adjustRange(1.5D).availableRange(0.05).center(this::getTargetVec);`（可选 `.extraRange(...)`、`.opposite(true)`、`.ignorePathing(boolean)`、`.onUnreachable(...)`）。
  2. Tick 驱动（在输入或 GameTick 事件中）：`adjustmentSchedular.tickAdjustment(mc.player);`（默认在 `PathingSchedular.isCurrentPathing()` 为真时自动让步并切回 `IDLE`，除非 `.ignorePathing(true)`）。
  3. 3D 调试渲染（在 `Render3DEvent` 中）：`adjustmentSchedular.renderAdjustment(event);`。
  4. 状态判定：`getStatus()`（`IDLE` / `MOVING` / `ARRIVED` / `UNREACHABLE`）、`isUnreachable()`、`reset()`。

## 2. `PathingSchedular`（长距离寻路与补给/卸货状态机）

- **位置**：`me.matl114.hacks.utils.move.PathingSchedular`
- **适用场景**：长距离自动作业（如 `AutoFarm`、`AutoMine`、`AutoBreed`、`AutoTrade`、`AutoLibrarian`）。内置 `StateMachine`（管理探索容器、补给、执行主目标、卸货、扩展潜影盒/箱子）、`StorageManager` 容器缓存，以及可插拔 `PathingEngine`（默认随 `SchedularSettings` 创建 `BaritonePathingEngine` 或 `NonePathingEngine`），并通过静态 `currentWorkingInstance` 互斥占用全局寻路引擎。
- **标准用法**：
  1. 链式配置（注意部分模块若早于 `SchedularSettings` 注册，需在首帧或字段后延迟初始化）：
     - `.active(BooleanSupplier)`：启用条件；
     - `.processGoal(Supplier<IPathGoal>)`：主作业目标（推荐用 `PathingSchedular.pathToOrNearStopGoal(pos, radius)` 或 `findNearbyStandableStop(...)` 生成安全停靠点）；
     - 可选 `.mine(boolean)` 与补给/卸货回调（`.replenish(...)`、`.replenishAction(...)`、`.discharge(...)`、`.dischargePlayerInventory(...)`、`.replenishmentSourcePredicate(...)`、`.dischargeSourcePredicate(...)`）。
  2. 生命周期驱动：
     - 每 Tick 调用 `pathingSchedular.tickPathing(mc.player);`；
     - 在模块关闭（`onDisableModule()`）或停止工作时**务必调用 `pathingSchedular.disable()`**，释放 `currentWorkingInstance` 并还原 Baritone 的 `allowBreak` 等设置；
     - 执行本地交互前建议判断 `!pathingSchedular.isPathing()`（或全局 `PathingSchedular.isCurrentPathing()`）；
     - 在 `Render3DEvent` 调用 `pathingSchedular.renderPathing(event);` 绘制容器分类与当前目标框。
