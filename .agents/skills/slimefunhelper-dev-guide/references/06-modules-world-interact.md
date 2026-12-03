# 世界交互与挖掘核心模块（`interact` & `mine`）

## 1. `InteractExtra`（交互距离与射线/邻域计算，高频热点）

- **位置**：`me.matl114.hacks.modules.interact.InteractExtra`
- **职责**：实现 `RayCastCalculator<BlockPos>`，集中维护方块交互距离、潜在眼高序列（Grim 眼高扩展 `grimExpandEyeHeight`）及玩家周围可交互坐标缓存。在战斗放置场景（水晶、锚、黑曜石等）同样作为核心方块距离基准使用，参见 [08-modules-combat.md](08-modules-combat.md)。
- **常用接口与热点方法**：
  - 距离判断：`isWithinInteractRange(Vec3d pos, BlockPos bp)`、`isWithinInteractRange(Vec3d pos, BlockPos bp, double range)`、`getBlockReachDistance()`、`getBlockReachAttribute()`。
  - 周围方块缓存（按当前 reach 懒刷新并按距离排序）：`getBlocksAround()`、`getPlatesAround()`、`getCurrentBlocksAround(Vec3d feet)`、`getCurrentInteractBlocksAround(Vec3d feet)`。
  - 眼高流：`getPotentialEyeHeights()` / `getPotentialEyeHeights(Vec3d playerPos)`。

## 2. `Interact`（统一放置与交互执行器）

- **位置**：`me.matl114.hacks.modules.interact.Interact`
- **职责**：提供统一的方块放置/交互与实体交互入口，封装了合法转头模式（`blockMode` / `entityMode`）、空气放置（`blockAirPlace`）、挥手与鬼手联动。
- **常用接口**：
  - 队列构造：`createInteractQueue(Hand hand, GhostHandMode ghostHandMode)`（返回 `InteractionQueue` 供批量放置/交互使用）。
  - 方块交互/放置：`interactBlock(BlockPos pos)`、`interactBlock(BlockHitResult, Hand)`、`placeBlock(BlockPos pos)`、`placeBlockStrict(BlockPos pos, BlockState state)`、`interactPlaceBlock(...)`（返回 `InteractResult`）。
  - 支撑面查询：`getPlaceSupportingResult(...)`、`getAllPlaceSupportingResult(...)`。
  - 实体交互：`interactEntity(Entity target)`。

## 3. `SequencedActionManager`（序列动作追踪、客户端预测与服务端 ACK）

- **位置**：`me.matl114.hacks.modules.interact.SequencedActionManager`
- **`sequence` 的含义（序列号生命周期）**：
  - `sequence` 是客户端 `mc.world.getPendingUpdateManager()`（`PendingUpdateManager`）维护的**单调递增整型操作编号**：通过 `ClientPlayerInteractionManager.sendSequencedPacket(...)`（或 `NetworkUtils.generateNextSequence()`；若包被取消不发，可调用 `NetworkUtils.restoreSequence(seq)` 回退）发送方块交互/放置（`PlayerInteractBlockC2SPacket`）、物品使用（`PlayerInteractItemC2SPacket`）及带序号的方块挖掘（`PlayerActionC2SPacket` 的 `START_DESTROY_BLOCK` / `STOP_DESTROY_BLOCK`，`sequence != 0`）时，都会自增 `sequence` 并随 C2S 包发给服务端。
  - `SequencedActionManager` 以 `Integer.MAX_VALUE` 优先级监听这三类 C2S 出站包（`onInteractBlock`、`onInteractItem`、`onBlockBreak`），用对应的 `sequence` 封装 `IndexEntry<UseItemOnBlock / UseItem / BlockBreak>` 分别入队至 `blockPlaceSequences`、`itemUsageSequences`、`blockBreakSequences` 并刷新 `maxSeq`；重生/切世界（`onPlayerRespawn`）时清空队列、广播未决动作并将 `maxSeq` / `maxAckSeq` 归零。
- **客户端预测机制（`PendingUpdateManager` 与预测状态查询）**：
  - **原版机制**：`sendSequencedPacket` 调用 `incrementSequence()` 期间会将 `PendingUpdateManager.pendingSequence` 置为 `true`；该窗口内客户端执行的 `ClientWorld.setBlockState(...)` 会先把**修改前的旧 `BlockState`** 与玩家位置记入 `blockPosToPendingUpdate`（按当前 `sequence` 索引）。在服务端 ACK 到来前，若收到常规的方块更新包（`handleBlockUpdate`），只要该坐标仍在 `blockPosToPendingUpdate` 中，原版仅更新待确认目标状态而不立即覆盖客户端已预测显示的方块。
  - **`SequencedActionManager` 扩展能力**：
    - `appendBlockBreakPrediction(BlockPos pos, BlockState state)`：主动写入客户端挖掘预测；
    - `getBeforeBreakPredictionState(BlockPos pos)`：反查**预测/破坏前的原始 `BlockState`**。
    - 无副作用推演：辅助工具 [WorldUtils.java](file:///C:/Intellij_Idea/workspace/minecraft_fabric_mod/slimefunhelper-1.21.11/src/main/java/me/matl114/hacks/utils/WorldUtils.java) 的 `predictSequencedAction` / `predictActionAtSequence` 可临时分配并恢复 `sequence` 与 `PendingUpdate` 表，用于本地预测模拟而不污染世界状态。
- **服务端 ACK 的含义（`PlayerActionResponseS2CPacket` 与收敛回调）**：
  - **服务端语义**：服务端收到带 `sequence` 的动作包后会用 `Math.max(sequence, this.sequence)` 记录本 Tick 处理到的最大序号，并在该批交互/世界更新全部处理完后统一回复一条 **`PlayerActionResponseS2CPacket(ackSeq)`**。因此 `ackSeq` 代表**所有 `sequence <= ackSeq` 的序列动作已在服务端结算完成**；更重要的是，**服务端对这些带 `sequence` 交互产生的全部回馈包（方块状态同步、实体生成、物品栏更新、容器打开等）均会在该 `ackSeq` 包之前发出并先于 ACK 抵达客户端**。
  - **实战价值（抗延迟与 Server-Side 结果等待）**：回馈包严格先于 ACK 抵达，调用方**无需依赖固定 Tick 延迟或担心高网络延迟导致响应超时/误判**，直接用 `SequencedActionManager` 查询当前是否仍在等待对应 ACK（`isWaiting*Response`）即可精准观察交互结果。
  - **应用位置** `waiting` 主要适用于依赖**仅 Server-Side 决定**的交互反馈场景：例如**生物生成**（投掷/繁殖/发射物）、**界面打开**（容器/交易 GUI）、**特殊状态改变**（实体或方块服务端状态更新）以及**方块挖掘反馈**（FailBreak/双挖成功确认）等。
  - **实际应用`me.matl114.hacks.utils.interact.EntityInteractionTracker`**：
    - **原理**：原版实体交互包 `PlayerInteractEntityC2SPacket` 不含 `sequence`。调用 `postInteract(Entity entity)` 后，内部执行 `InteractionTasks.interactItem(Hand.OFF_HAND, true, false)` 追加一个带 `sequence` 的副手物品使用包，并将产生的 `lastItemUse` 序列号与当前 Tick 绑定存入 `WeakHashMap<Entity, InteractionEntry>`；由于服务端同样按序回包，收到该追加包的 ACK 即意味此前的实体交互已在服务端生效。
    - **等待查询**：`isWaitingResponse(Entity)` / `isWaitingResponse(Predicate<Entity>)` / `isWaitingResponse()`；。
- **常用接口**：
  - 等待状态查询（判断对应动作是否仍在等待服务端 ACK）：`isWaitingBlockResponse(...)`、`isWaitingBlockPlaceResponse(pos)`、`isWaitingBlockUseOnResponse(...)`、`isWaitingItemResponse(...)`、`isWaitingItemUseResponse(...)`、`isWaitingStartBreakResponse(...)`、`isWaitingStopBreakResponse(...)`、`getCurrentPendingBlockPlace()`、`getMaxAckSeq()`。
  - 预测与追踪：`appendBlockBreakPrediction(pos, state)`、`getBeforeBreakPredictionState(pos)`、`getEntityInteractTracker()`。
  - 事件通道：`SequencedActionManager.getSequencedActionResponse().getChannel(BlockBreak.class / UseItemOnBlock.class / UseItem.class)`。

## 4. `MineExtra`（挖掘辅助、冷却与双挖核心）

- **位置**：`me.matl114.hacks.modules.mine.MineExtra`
- **职责**：管理 FastBreak、DoubleBreak（FailBreak）、挖掘包冷却、鬼手切工具与合法转头挖掘模式。
- **常用接口**：
  - 鬼手工具选取：`getDefaultGhostHand()`、`getGhostHandMiningTool(BlockState, boolean attributeSwap)`、`scoreTool`。
  - 双挖：`tickGhostHandDoubleBreak(callback, mode, groundDeceive)`、
  - 冷却：`isVanillaMineCooldownComplete(extra)`、`getOptimMiningPacketCooldown(extra)`、`getMiningPacketCooldown(extra)`、`isSafeCooldownThreshold()`、`shouldUseQuickMine()`。

## 5. `QueueMine`（队列化方块挖掘）

- **位置**：`me.matl114.hacks.modules.mine.QueueMine`
- **职责**：将待挖坐标维护在 `QueueMine.INSTANCE.breakRequest` 队列中，并在 `PostHandleInputEvents` 自动衔接挖掘与双挖。
- **常用接口**：
  - 外部模块提交挖矿任务：`QueueMine.INSTANCE.sumitMine(BlockPos pos)`，自动去重并复用 `MineExtra` 的冷却与合法转头模式。
