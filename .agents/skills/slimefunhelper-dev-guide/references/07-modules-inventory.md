# 物品栏交互核心模块、背包界面与 Click 执行器

## 1. `InvExtra`（鬼手切物/还原与背包发包保护）
- **位置**：`me.matl114.hacks.modules.inv.InvExtra`
- **核心定位**：瞬时鬼手切物：
  - **物品切手与槽位交换（返回用于还原的 `Runnable` 回调）**：
    - `swapItemToHand(int hand, boolean offhand, GhostHandMode mode)`
    - `swapItemToHand(int hand, boolean offhand)`（两参重载：等价于 `offhand` 走副手互换、`hand == 40` 走主副手互换、`0..8` 走纯切换快捷栏 `syncSelectedHotbar`、主背包走 `SWAP`）
    - `swapItemToHotbarCache(int inventoryIndex)`
    - `canSwapItemToHand(int hand, boolean offhand, GhostHandMode mode)`
    - `swapInventorySlotToHand(int screenSlot)`、`swapInventorySlotToOffhand(int screenSlot)`、`swapScreenSlots(int slotA, int slotB)`
  - **延迟还原回调队列**：
    - **使用定位（一般与方块/实体交互挂钩，无需直调 `InvExtra`）**：这组延迟还原队列主要用于配合延迟转头交互（如等 `RotationManager` 在 `postTick` 真正发出放置/挖掘/攻击后再归位）。**日常模块开发一般无需直接调用 `InvExtra.push*GhostHandCallback`**，实际场景已包装进更上层的辅助方法（如 `InteractionTasks.finishInteractGhostHand(mode, callback)`、`Interact.finishEntityGhostHand(completed, callback)`，以及 `MineExtra` 的延迟挖掘切换逻辑等），统一根据交互是否延后自动决定“立即执行 `callback.run()`”还是“挂入延迟队列”。
  - **发包冷却**：
    - `getInventoryPacketDelay()`、`clickExecutor`
- **`swapItemToHand(int hand, boolean offhand, GhostHandMode mode)` 在四种 `GhostHandMode` 下的行为**：
  - 定义位于 `me.matl114.hacks.utils.enums.GhostHandMode`，检索前应配合 `mode.getSearchSize(offhand)` 与 `InvExtra.INSTANCE.canSwapItemToHand(hand, offhand, mode)` 检查范围。
  - **通用前置分支（优先于 `mode` 分发）**：
    - `offhand == true`：走 `swapInventoryIndexToOffhand(hand)`；若 `hand == 40` 返回 `Runnables.doNothing()`，否则从当前服务端 `ScreenHandler` 找到 `hand` 后发送 `sendPacketsForInventoryAction()` + `SlotActionType.SWAP(button = 40)` 与副手互换，返回 `wrapInvTask` 再次 `SWAP(40)` 还原的回调。
    - `offhand == false && hand == 40`：走 `swapInventoryIndexToHand(40)`，发送 `SlotActionType.SWAP(button = 40)` 将副手物品与当前选中快捷栏互换，并返回 `wrapInvTask` 还原回调。
  - **主手四模式分发（`!offhand && hand != 40`）**：
    1. **`HOT_BAR_ONLY`（`searchSize = 9`）**：
       - `canSwapItemToHand` 仅放行 `0..8` 快捷栏槽位（与 `40`）；`getSearchSize(true)` 放宽至全背包。
       - 执行 `swapInventoryHotBar(hand)`：若不在 `0..8` 返回 `null`；已在手中返回 `Runnables.doNothing()`；否则仅通过 `syncSelectedHotbar(hand)` 发送快捷栏切换包（无背包点击包），返回 `wrapHotbarTask(selected)`。
    2. **`INV_SWAP`（`searchSize = 全背包`）**：
       - 统一走 `swapInventoryIndexToHand(hand)`：只要 `hand != selected`（注意：**包括 `hand < 9` 且非当前选中槽的情况**，因方法内快捷栏分支已注释，会同样走背包交换；若需要 `0..8` 自动切格不发点击包，请调用两参数重载 `swapItemToHand(hand, offhand)`），先发 `sendPacketsForInventoryAction()`，再以当前 `selected` 为按钮执行 `SlotActionType.SWAP` 与 `hand` 槽互换，返回 `wrapInvTask` 换回回调。
    3. **`INV_CLICK`（`searchSize = 全背包`）**：
       - 当前在 `InvExtra.swapItemToHand` 中与 `INV_SWAP` 共用同一分支（`case INV_SWAP, INV_CLICK -> swapInventoryIndexToHand(hand)`），运行时行为与 `INV_SWAP` 完全一致。
    4. **`HOT_BAR_CACHED`（`searchSize = 全背包`）**：
       - 直接委托 `swapItemToHotbarCache(hand)` 执行分级缓存切换。
- **`swapItemToHotbarCache(int inventoryIndex)`（快捷栏缓存切物）**：
  - **用途与典型调用**：除 `GhostHandMode.HOT_BAR_CACHED` 外，大量高频使用方块/消耗品的模块（如 `PrinterRewrite`、`AutoPlate`、`AutoSlab`、`AutoBreed`、`AutoFarm`、`AutoLibrarian`、`BlockFarm`、`PathingSchedular`、`MendingManager`）会直接调用它——既可把返回的 `Runnable` 托管还原，也可**仅判非 `null` 确认切换已生效而刻意不归位快捷栏**。
  - **三级执行逻辑**：
    1. **已在快捷栏（`inventoryIndex < 9`）**：直接走 `swapInventoryHotBar(inventoryIndex)`（仅切快捷栏索引，不发背包 `SWAP` 包，返回 `wrapHotbarTask`）。
    2. **工具/图腾豁免（`isToolsForHotbar`：含 `DataComponentTypes.MAX_DAMAGE` 组件或为 `Items.TOTEM_OF_UNDYING`）**：不占用快捷栏缓存位，直接回退到 `swapInventoryIndexToHand(inventoryIndex)` 临时 `SWAP` 并返回换回回调。
    3. **主背包非工具物品缓存（`inventoryIndex >= 9`）**：调用 `findHotbarCacheSlot()` 在快捷栏 `0..8` 中按 **① 空槽 → ② 快捷栏内已重复的非工具物品槽 → ③ 近 `27` 次主手使用统计（`hotbarItemUsageWindow` / `hotbarItemUsageCounts`，由 `Listener.getPostPlayerUseItem` 与 `getPostPlayerUseItemOnBlock` 维护）中使用最少的非工具槽** 选择缓存位 `hotbarSlot`（若 `0..8` 全为工具导致返回 `-1`，则回退至 `swapInventoryIndexToHand(inventoryIndex)`）。
    - 通过 `swapInventoryToHand(inventoryIndex, hotbarSlot)` 发一次 `SWAP` 将目标物品换入 `hotbarSlot` 并**丢弃其换回回调**，再调用 `swapInventoryHotBar(hotbarSlot)` 切过去——**返回值仅包含恢复原 `selected` 快捷栏索引的 `wrapHotbarTask`，不会把缓存槽内的物品换回背包**，从而使后续复用同类物品时命中第 1 步零点击切换。

## 2. `InventoryManager` 与 `InvTasks`
- **位置**：
  - `me.matl114.hacks.modules.inv.InventoryManager`
  - `me.matl114.hacks.InvTasks`
  - `me.matl114.accessors.events.PlayerEntityAccess`（在 `ClientPlayerEntityMixin` 中覆写 `getCurrentServerHandler()`）
- **职责**：`InventoryManager` 监听 `OpenScreenS2CPacket`、`CloseScreenS2CPacket`、`CloseHandledScreenC2SPacket`、`ScreenHandlerSlotUpdateS2CPacket`、`InventoryS2CPacket` 与 `PostOpenHandledScreen`，维护 `currentOpenScreen`、`currentOpenScreenHandler` 与 `lastSyncId`。
- **伪关闭界面兼容**：
  - 当启用 `InvExtra.enableKeepInv` 等机制时，客户端currentScreen/currentScreenHandler界面可能已伪关闭。
  - 获取服务端真实 `ScreenHandler` 统一使用以下等价的接口：
    - `InvTasks.getCurrentHandler()`
    - `PlayerEntityAccess.of(mc.player).getCurrentServerHandler()`
- **关闭服务端容器界面（替代 `player.closeHandledScreen()`）**：
  - 模块代码中需要真正关闭服务端容器时，**使用 `InvTasks.closeServerScreen()` / `InvTasks.closeServerScreen(int syncId)`（或底层 `InventoryManager.INSTANCE.closeServerScreen()`），不要直接调用 `mc.player.closeHandledScreen()`**。
- **预测交互**：
  - `InvTasks.executePredictInventoryAction(topInventory, callback)`：基于 `lastSyncId` 构造临时 `GenericContainerScreenHandler` 执行回调，用于开箱发包预测场景。谨慎使用!

## 3. `clickExecutor` 使用方法

- **获取与作用**：常规模块批量/自动点击箱子或背包时，通过 `InvTasks.getClickExecutor()` 提交点击操作（基于 `LimitedSpeedExecutor`控制, 防止单 Tick 点击过快被服务端踢出；)。
- **核心 API 与配额规则**：
  - **`BooleanSupplier` 返回值约定**：回调返回是否在任务中进行了任何clickSlot行为或者物品栏行为
- **标准调用范式**
  ```java
  ScreenHandler handler = InvTasks.getCurrentHandler();
  InvTasks.getClickExecutor().execute(() -> {
      ScreenHandler current = InvTasks.getCurrentHandler();
      if (current != handler) {
          return false; // 界面已关闭或切换，不点击且不扣配额
      }
      // 复杂场景下允许单次回调执行少量连续点击，但应尽量拆分以配合限速
      mc.interactionManager.clickSlot(current.syncId, slotIndex, 0, SlotActionType.PICKUP, mc.player);
      return true;
  });
  ```

## 4. 常见误区

1. **`mc.currentScreen != null` 并不代表服务端界面已打开**：
   - `mc.currentScreen` 可能是纯**客户端侧界面**，此时服务端并未打开任何容器；
   - 反之，在开启 `KeepInv` 伪关闭容器后，`mc.currentScreen` 为 `null`，但服务端箱子仍然开着。
2. **判断“当前是否打开外部容器 / 处于玩家自身背包”**：
   - 严禁用 `mc.currentScreen == null` 判断，统一使用：
     ```java
     InvTasks.getCurrentHandler() == mc.player.playerScreenHandler
     // 或通过 PlayerEntityAccess：
     PlayerEntityAccess.of(mc.player).getCurrentServerHandler() == mc.player.playerScreenHandler
     ```
     （也可比较两者的 `.syncId`）。
3. **跨 Tick 延迟回调切勿缓存旧结果而不二次校验**：
   - 经由 `InvTasks.getClickExecutor().execute(...)` 延后到后续 Tick 执行时，必须重新核对 `InvTasks.getCurrentHandler() == handler`，避免容器已切换或关闭后错点自身背包。
4. **获取当前选中的快捷栏槽位**：使用 `InventoryUtils.getSelectedSlot()`，替代 `mc.player.getInventory().getSelectedSlot()`。

