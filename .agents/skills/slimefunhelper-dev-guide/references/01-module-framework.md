# SlimefunHelper 模块框架

## 1. 模块基类、`INSTANCE` 写法与注册体系

- **核心基类**：`me.matl114.hacks.api.BaseModule`
  - 所有功能模块继承 `BaseModule`；构造器中应先调用 `super(name)`。
- **`INSTANCE` 标准写法**：
  - 在模块类中声明静态实例字段（**严禁加 `final`**）：
    ```java
    public class MyModule extends BaseModule {
        public static MyModule INSTANCE;

        public MyModule() {
            super("MyModule");
            INSTANCE = this; // 可选显式赋值，BaseModule 构造器也会自动反射填充
        }
    }
    ```
  - **底层机制**：`BaseModule` 构造器会自动调用 `ensureInstanceSet()`，通过反射查找当前类上的 `public static`、**非 `final`** 且类型为当前模块类的 `INSTANCE` 字段并赋值为 `this`。这样在模块重载或重新注册时，`Xxx.INSTANCE` 也会同步刷新为最新实例；若误加 `final` 则会导致跳过自动填充。
- **分组注册**：
  - 模块按领域注册到 `ModuleGroup`（继承 `ModuleManager`），再统一挂载至 `HackModules.main`。
  - 对外通常由 `MainTasks`、`InvTasks`、`MovTasks`、`CombatTasks`、`MineTasks`、`InteractionTasks` 等 `*Tasks` 门面类持有 `ModuleGroup` 并在静态块中完成模块实例化与注册。

## 2. 模块生命周期、监听挂载与自动资源托管

1. **创建与初始化（`onCreate()` $\rightarrow$ `registerAll()`）**：
   - `ModuleManager.registerModule(module)` 会调用 `module.onCreate()`，进而执行 `registerAll()`。
   - 所有事件监听（`registerListener(...)`）、配置项（`flagBuilder` / `intBuilder` / `doubleBuilder` / `hotkey` / `moduleEntry`）、指令注册（`registerCommand(...)` / `registerAsSubCommand(...)`）都应放在 `registerAll()` 中。
   - 使用 `registerListener(...)` 注册 `EventChannel` / `EventChannelDispatcher` 时可传入优先级 `int p`（默认 `0`，通道内部按**升序**排列，数值越小越先执行，`Integer.MIN_VALUE` 最早，`Integer.MAX_VALUE` 最后）；对可取消事件可使用 `registerListener(channel, runnable, ignoreCancelled)`（`ignoreCancelled = true` 时若事件已被前面监听者取消则跳过）。完整事件时序见 [02-listener-lifecycle.md](02-listener-lifecycle.md)。
2. **开关绑定与启停（`bindFlag(...)`）**：
   - 通过 `bindFlag(enable)` 将模块启用状态绑定到主开关 `FlagRef`；开关切换时会自动调用 `onEnableModule()` / `onDisableModule()`（注意：开关可能在主菜单、未进服时切换，需注意判空）。
3. **移除与自动清理（`onRemove()` $\rightarrow$ `unregisterAll()`）**：
   - 模块通过 `BaseModule` 提供的 `registerListener(...)`、`builder(...)`、`registerCommand(...)` 等入口注册的所有对象，都会自动登记所有权；当模块被 `unregister` 时，`unregisterAll()` 会自动移除监听器、配置监听/校验器、热键与指令引导器，无需手动逐个注销。

## 3. `MovementManager` 运动修饰管道注册

- **位置**：`me.matl114.hacks.modules.task.MovementManager`
- **用法**：若模块需要接入玩家运动修饰管道并实现了 `LegalMovementManager.MovementModifier` 接口，应在构造器中调用：
  ```java
  MovementManager.registerMovementPipeline(this);
  ```
- **机制**：`MovementManager` 以模块类名（或传入的自定义 `owner`）维护 `DelegateMovementModifier`，统一挂载到全局管道 `MovementManager.PLAYER_PIPELINE_0`，并在 `PlayerInitConfiguration` 时自动注入到新玩家实例的 `LegalMovementManager`；当模块重新实例化或重新注册时会自动更新委托指向，各模块无需自行监听玩家初始化事件。

## 4. `BaseModule.checkNull()` 与判空约定

- **基类入口**：`BaseModule.checkNull()`（实现为 `mc.player == null || mc.world == null`）。
- **核心语义（`checkNull() == false`）**：
  - 在游戏内正常主循环下，`checkNull() == false` **已经蕴含了 `mc.player != null`、`mc.world != null`、`mc.interactionManager != null`、`mc.getNetworkHandler() != null` 等关键客户端游戏字段均非 `null`**（无需在业务代码中重复堆叠这些冗余判空）。
- **使用时机**：
  - **`PreTick`、`PostTick`、按键/热键回调、`onEnableModule()` / `onDisableModule()`、渲染与网络包回调**：可能处于标题画面、切换世界或未进服阶段，入口必须写 `if (checkNull()) return;`。
  - **已进入游戏内的玩家/移动阶段事件**（如 `PreGameTick`、`PostGameTick` 及 `MovementModifier` 回调）：由调度位置保证已处于游戏世界中（各阶段详细保证表见 [02-listener-lifecycle.md](02-listener-lifecycle.md#3-null-check-规范何时判空-vs-生命周期保证)）。

## 5. 模块聊天播报：`BaseModule.log*`（优先于 `Debug.chat`）

- 模块中需要向玩家聊天栏输出提示或调试信息时，**优先使用 `BaseModule` 自带的 `log*` 系列方法**（内部按 `logFormat` `&c[{module_name}] &f{message}` 自动拼装模块前缀后委托 `Debug.chat(...)`），不要在模块内直接手写前缀调用 `Debug.chat(...)`：
  - `log(String)` / `log(Text)`：使用当前模块 `getName()` 作为前缀播报；
  - `logI18N(String translationKey, Object... objects)`：通过翻译键生成 `Text` 并带模块名前缀播报；
  - `logSub(String subModule, String / Text)`、`logI18NSub(String subModule, String translationKey, Object... objects)`：指定子模块名 `subModule` 作为前缀播报。
- `Debug.info` / `Debug.debug` / `Debug.chat` 仅用于脱离 `BaseModule` 上下文的工具类或底层控制台日志输出。

## 6. 自定义配置界面扩展：`addCustomWidgets`

- **方法签名**（[BaseModule.java#L475-L476](../../../../src/main/java/me/matl114/hacks/api/BaseModule.java#L475-L476)）：
  ```java
  @Override
  public void addCustomWidgets(
          Consumer<DrawableWidget> acceptor, int dx, int dy, int dblank, ElementFactory factory) {
      super.addCustomWidgets(acceptor, dx, dy, dblank, factory);
      // 通过 factory 或 BaseModule.createRefEditor(...) 创建控件并 acceptor.accept(...)
  }
  ```
- **用途与范式**：当常规 `builder(...)`（`flagBuilder` / `intBuilder` 等自动收集进 `registeredConfigRefs`）无法满足布局需求时（例如插入分段标题、自定义按钮、本地/动态 `AttrKeyValue` 输入框或二级界面入口），覆写此方法并向 `acceptor` 提交 `DrawableWidget`（可参考 `ChatExtra`、`AntiCrystal`、`AttackAura`、`ElytraBot` 等；宽度计算可复用基类常量 `indexWidth` / `blankWidth`）。
- **GUI 自动可见性**：`BaseModule.shouldShowInGui()` 除了判断 `hasEditableConfig()` 外，还会通过反射检测子类是否覆写了 `addCustomWidgets`；只要覆写了该方法，即使模块没有注册任何 `WrapperConfigRef`，GUI 也会显示该模块的配置入口。
