# `StateMachine` 的使用规范

项目中的复杂多阶段控制逻辑（主要参考 `InfMiner`、`BatchMiner`、`ElytraBot`、`TravellingControl`、`PathingSchedular`）统一使用 `me.matl114.utils.algorithms.StateMachine`。

**核心风格要求**：**按状态拆分为独立方法并传入方法引用数组，配合 `StateUpdater` 与 `registerListener(...)` 管理全局条件与进出生命周期**；**严禁**写成一个庞大的 `switch-case` 方法去分发枚举状态。

## 1. 构造与结构约定

`StateMachine` 构造签名：

```java
public StateMachine(int initializeState, StateUpdater stateUpdater, StateAction... actions)
```

1. **状态定义（推荐枚举 + 下标精确映射）**：
   - 可用连续整型常量（从 `0` 开始）或 `enum` 定义状态：
     ```java
     StateMachine.StateAction[] actions = new StateMachine.StateAction[Stage.values().length];
     actions[Stage.PICKUP.ordinal()] = sm -> pickupAction(sm).ordinal();
     actions[Stage.COLLECT.ordinal()] = sm -> collectAction(sm).ordinal();
     // ...
     StateMachine machine = new StateMachine(Stage.PICKUP.ordinal(), this::onTickStateUpdate, actions);
     ```
2. **`StateUpdater`（第 2 个参数）**：每次 `step()` 最先执行，负责**全局守卫、抢占切状态、消费外部排队转移请求以及公共每 Tick 逻辑**（例如 `InfMiner` 中消费异步回调写入的 `queuedPhase`、校验低高度切入 `Phase.ESCAPE`；`BatchMiner` 中清理失效掉落物引用并在远离存储区时记录 `stageBeforePausing` 强切至 `Stage.PAUSING`，或在满足返程条件时切至 `Stage.STORE`）。不需要改变状态时直接 `return state;`。
3. **`StateAction...`（第 3 个及之后参数）**：按 `0, 1, 2...` 顺序传入各状态的独立处理方法（或返回枚举再取 `.ordinal()` 的 Lambda）。若状态流存在变体，可通过抽象基类声明抽象状态方法（如 `AbstractPitch40` 定义 `abstract int onStatePullup` / `onStateGlide`），由子类按需覆写。

## 2. `step()` 与 `markForEndState()` 的转移语义

`StateMachine.step()`（见 [StateMachine.java](file:///C:/Intellij_Idea/workspace/minecraft_fabric_mod/slimefunhelper-1.21.11/src/main/java/me/matl114/utils/algorithms/StateMachine.java)）的执行流程为：将 `stepping = true`、`currentEnd = false` 后，先执行一次 `setStateInternal(updater.update(this, state))`，再以 `actions[state]` 循环推进最多 `actions.length` 步，直到某一步调用 `machine.markForEndState()`。这直接决定了两种转移语义：

- **不调用 `markForEndState()` $\rightarrow$ 同 Tick 立即链式跳转**：
  - 当前状态只做条件分流或前置切换并 `return NEXT_STATE;` 时，`step()` 会在**同一个 Tick 内立即继续执行 `NEXT_STATE` 的 `StateAction`**，不会空耗 1 Tick。
  - **典型实战**（参考 `InfMiner` / `BatchMiner`）：`NONE -> MINING`、`PAUSED -> MINING`、`MINING <-> MENDING`（主镐损坏或经验修补就绪时同拍切换修镐状态）、`MINING / PICKUP / COLLECT -> EATING`（饥饿触发时同拍立即进食）、`MINING -> STORING`（触发补给/存物时同拍启动 `supplyTask`）。
- **调用 `machine.markForEndState()` $\rightarrow$ 结束本 Tick**：
  - 凡是**当前 Tick 已经完成动作（或确定本拍停留空闲/暂停），需要留到下一 Tick 再继续**的分支（无论保持原状态还是切换到下一状态），都**必须调用 `machine.markForEndState()`**。
  - **细节提醒**：
    - `markForEndState()` 仅在当前 `for` 循环本轮结束时停止后续 `actions[state]` 迭代，不会立即中断当前方法，因此可放在**真执行分支前**（如 `BatchMiner.pickupAction` 先处理完 `shouldEat()` 同 Tick 跳转后，再调用 `stateMachine.markForEndState()` 决定本拍收尾；`InfMiner.tickMiningPhase` 在各类直接转出分支之后、`noUsablePickaxe` / `startMine` 之前调用 `markForEndState()`）。
    - `step()` 有上限保护（`i < actions.length`），即便逻辑上互相不调 `markForEndState()` 也不会死循环，但必须保证所有合法流转最终可收敛到某个调用 `markForEndState()` 的分支；另外，**`StateUpdater` 若在强制切入终止/空闲态后不希望同拍再跑新状态的 `StateAction`，也应调用 `machine.markForEndState()`**（如 `ElytraBot` 全局重置或按需短路时）。

## 3. 状态切换回调：`registerListener`

每次 `setStateInternal(to)` 内部**先更新 `this.state = to`**，再在 `from != to` 时依次触发旧状态 `from` 的 `onUpdate(false)` 与新状态 `to` 的 `onUpdate(true)`：

- **进入/退出初始化与生命周期对称清理**：用于重置计时器、步进下标或挂接/释放外部模块，避免把耦合状态清理散落进各个 `return` 分支：
  ```java
  // InfMiner / BatchMiner：进食时仅“暂停”而不销毁 Baritone 挖掘/寻路进程，退出后恢复
  stateMachine.registerListener(Stage.EATING.ordinal(), entering -> {
      if (entering) {
          BaritoneHooks.getInstance().setPausing(EAT_PAUSE_TICKS);
      } else {
          BaritoneHooks.getInstance().resetPausing();
      }
  });

  stateMachine.registerListener(Stage.PAUSING.ordinal(), entering -> {
      if (entering) pathingSchedular.disable();
  });
  ```
- **利用“进入通知发生在动作之后、下一拍 `StateUpdater` 之前”的精确时序**：

## 4. 外部切状态与异步回调约定
- **禁止重入 `setState`**：**严禁**在 `StateUpdater`、`StateAction` 或它们同步触发的 `registerListener` 执行期间（`stepping == true`）调用 `machine.setState(...)`，否则会直接抛出 `IllegalStateException("Set during state running")`。
- **异步/跨回调切状态的标准做法**：若包监听、异步任务或其他并发回调需要请求状态转移，**不要直接调用 `machine.setState(...)`**，而是写入待切状态字段或者发起schedule任务(ElytraBot scheduleAttack)，再由step之外的操作或者stateUpdater完成安全转移与生命周期回调。

## 5. 推荐写法模板

```java
private static final int STATE_NONE = 0;
private static final int STATE_PREPARE = 1;
private static final int STATE_EXECUTE = 2;

private final StateMachine machine;
private int phaseTicks;

public MyController() {
    this.machine = new StateMachine(
            STATE_NONE,
            this::onCondition,
            this::onStateNone,
            this::onStatePrepare,
            this::onStateExecute);
    this.machine.registerListener(STATE_PREPARE, isOn -> {
        if (isOn) phaseTicks = 0;
    });
    this.machine.registerListener(STATE_EXECUTE, this::onToggleExecute);
}

private int onCondition(StateMachine machine, int state) {
    if (!shouldRun()) {
        machine.markForEndState();
        return STATE_NONE;
    }
    return state;
}

private int onStateNone(StateMachine machine) {
    // 直接分流到 PREPARE，不调 markForEndState()，本 tick 立即执行 onStatePrepare
    return STATE_PREPARE;
}

private int onStatePrepare(StateMachine machine) {
    phaseTicks++;
    if (isReady()) {
        // 本 tick 已准备就绪，直接进入 EXECUTE（不结束本 tick）或 markForEndState() 留待下 tick
        return STATE_EXECUTE;
    }
    machine.markForEndState();
    return STATE_PREPARE;
}

private int onStateExecute(StateMachine machine) {
    doWorkThisTick();
    machine.markForEndState();
    return isDone() ? STATE_NONE : STATE_EXECUTE;
}

private void onToggleExecute(boolean isOn) {
    if (!isOn) {
        cleanupExecute();
    }
}
```
