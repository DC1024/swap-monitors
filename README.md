# 多屏窗口互换 · Swap Monitors

[![CI](https://github.com/DC1024/swap-monitors/actions/workflows/ci.yml/badge.svg)](https://github.com/DC1024/swap-monitors/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/DC1024/swap-monitors)](https://github.com/DC1024/swap-monitors/releases/latest)
[![License](https://img.shields.io/github/license/DC1024/swap-monitors)](LICENSE)

> 按一下热键，把显示器上的**所有窗口整体互换**，贴附好的布局原样保留。
> 两块屏是互换；三块以上可以互换、也可以环形轮转或任意指定哪块送往哪块。

左边屏的开发环境 ↔ 右边屏的浏览器和文档；把笔记本接上外接屏后，窗口全在错的那块屏上；
演示前想快速把「工作」和「演示」两组窗口对调……

拖一个窗口要 2 秒，拖十几个窗口要两分钟，还总有几个吸附位置对不齐。
这个工具把这件事变成**一次 Ctrl+Alt+S**。

![界面](docs/assets/gui.png)

> 不想读长文？[**在线介绍页**](https://dc1024.github.io/swap-monitors/) 有界面动图、
> 两分钟演示视频和常见问题。那个页面上的内容跟这个 README 是同一套，只是排得好看些。

---

## 特性

| | |
|---|---|
| **一键互换** | 全局热键（默认 `Ctrl+Alt+S`），任何窗口下都能按；也可以点界面上的按钮 |
| **两块到十块都能用** | 两块屏是互换；三块以上界面上每块屏都有一个「送往 [屏N]」下拉，可以环形轮转、任意换、或只动其中两块 |
| **布局真的不乱** | 只改窗口的矩形位置，**不动窗口状态**。最大化过去还是最大化，左右吸附过去还是左右吸附，相对位置逐像素对应 |
| **常驻托盘** | 点 `✕` 或最小化都收进**系统托盘**，不占任务栏；左键托盘图标唤回界面，右键可直接互换/退出。**手动双击一定看得见界面**，只有开机自启才静默待在托盘 |
| **托盘图标不会丢** | 注册失败会自动重试；资源管理器重启后会收到广播自动重挂；每 20 秒心跳确认图标还在。图标默认收在 Win11 的 `^ 隐藏的图标` 里（**v1.1.9 起不再擅自把它固定到任务栏上**），程序会告诉你它在哪、想常显该怎么拖出来（程序**不会**弹第二个实例，重复双击只是把已有窗口叫到前台） |
| **无标题窗口也能搬** | Electron 应用（DeepSeek Harness、VS Code、Discord…）的主窗口常常没有标题，这类窗口照样识别、照样搬，列表里显示为 `[无标题] 进程名` |
| **能搬动管理员窗口** | 普通权限搬不动以管理员身份运行的程序，界面里有一键「以管理员身份重启」；真遇到搬不动的窗口时会主动问你要不要提权。发布版 exe 勾上 **「记住管理员模式」** 后改用一条「最高权限」计划任务启动，**以后开机和双击都不再弹 UAC** |
| **分辨率无关** | 两块屏尺寸一致时纯平移（不缩放、不丢像素）；不一致时自动等比缩放并夹进工作区。1920×1080 / 1440p / 4K / 带鱼屏 / 横排竖排都适用。**按「屏对」分别判断**，多屏混排也能每对各走各的方式 |
| **零依赖** | 免安装单文件 exe，自带 Python 运行时；源码也只用 Python 标准库（`ctypes` + `tkinter`） |
| **中英双语界面** | 界面底部「界面语言」可切 `中文` / `English` / `跟随系统`，**默认中文**。切换后**重启程序**才生效 —— 刻意不做热重绘，免得出现「一半换了、一半没换」的中间态 |

---

## 下载

到 [**Releases**](https://github.com/DC1024/swap-monitors/releases/latest) 下载 `SwapMonitors.exe`，
双击即用，无需安装。

每个 Release 里还有一个 `SHA256SUMS.txt`，想确认下载到的文件没被改动（或者没下完）：

```powershell
Get-FileHash .\SwapMonitors.exe -Algorithm SHA256   # 和 SHA256SUMS.txt 里的那串比
```

```bash
sha256sum -c SHA256SUMS.txt                          # Linux / macOS / Git Bash
```

> 首次运行 Windows 可能提示「已保护你的电脑」（因为这是个人开发者签名缺失的 exe）。
> 点「更多信息」→「仍要运行」即可。
>
> 程序**不联网**。会写的东西只有你自己开启的那几项：
> 开机自启写一个启动项 `.cmd`；「记住管理员模式」注册一条名为 `SwapMonitors-Elevated`
> 的计划任务。
>
> 托盘图标的「显示/收起」由 Windows 自己记在 `HKCU\Control Panel\NotifyIconSettings` 里。
> v1.1.9 起程序**不再**往里写任何东西；唯一的例外是升级后第一次启动时，把 v1.1.8 及以前
> 擅自写下的 `IsPromoted=1`（「固定显示在任务栏上」）改回 `0`，让图标回到 Windows 默认的
> `^` 隐藏区 —— **一辈子只有这一次**，之后你在系统设置里的任何选择程序都不会覆盖。

---

## 使用

### 图形界面

1. 打开 `SwapMonitors.exe`，上方为每块屏生成一张卡片（`①②③④…`，带 ★ 的是主屏），
   卡片里的「送往」下拉决定**这块屏上的窗口送去哪**。
2. 下面表格列出当前会被互换的窗口、以及它们将落到哪里。再往下是热键与选项。
3. 按 `Ctrl+Alt+S`，或点 **立即互换**。

**多屏怎么排**

每块屏都有独立的「送往」下拉，比如三块屏可以排成 `屏1→屏2、屏2→屏3、屏3→屏1`
（环形轮转）或 `屏1↔屏2、屏3 不动`。懒得一个个点就用预设：

- **环形轮转** — 每块屏的窗口都搬到下一块，最后一块搬回第一块。要按 `屏数` 次才回到原位。
- **两两互换** — 只让前两块屏对调，其余不动。
- **全部不动** — 清空映射，按下热键什么都不会发生。

同一块目标屏不能被两块源屏抢走（后选的会让开），往自己送会被忽略 —— 界面会提示。

> 只有两两互换（即 `1↔2` 这种**自逆**排列）才能说「再按一次换回」。
> 轮转要转满一圈才复位，所以按钮文字会变成「再轮转一次」。

几个好用的按钮：

- **预览计划（不改动）** — 表格「互换后」列会填上目标位置，不做任何实际改动。第一次用建议先点这个。
- **恢复原状（再换一次）** — 其实就是再互换一次。两两互换的映射是可逆的，换过去再换回来会**逐像素还原**。
- **以管理员身份重启** — 如果你有窗口搬不动（表格里进程列显示「（管理员进程）」），点它重新以管理员身份启动。

底部可以改：

| 选项 | 说明 |
|---|---|
| 全局热键 | 输入框直接写，或点「录制」按一遍组合键。**必须带 `Ctrl` / `Alt` / `Win` 之一**，主键限字母、数字或 `F1`–`F24`（v1.1.7 起强制：只设一个裸 `s` 会把全系统的打字都抢走） |
| 排除的窗口标题 | 正则。比如 `Steam` 就永远不动标题里含 Steam 的窗口 —— **从任意位置匹配**，不用写成 `.*Steam.*`（写成 `.*Steam.*` 也对，只是啰嗦）。写错了会当场提示，并保留上一次能用的值 |
| 跳过最小化窗口 | 勾上则最小化的窗口留在原地 |
| 分辨率不同的屏之间等比缩放 | 关掉就是纯平移（窗口可能超出屏幕边界）。默认**按屏对自动判断**，勾上是强制全部缩放 |
| 互换后把焦点还给原来的窗口 | 勾上则互换完把你互换前正在用的那个窗口切回前台（关掉就让被搬动的窗口留在前台）。默认开，命令行对应 `--no-restore-focus` |
| 互换完成后弹出提示（托盘气泡） | 关掉就静默执行，不弹任何提示。默认开 |
| 开机自动启动（开机后静默待在托盘） | 写一个启动项，开机就在托盘待命 —— 这是**唯一**会静默进托盘的方式。把 exe 换到别的目录/别的盘**不用重新设置**：每次启动会比对启动项里记的路径，不一致就自动重写 |
| 记住管理员模式（仅发布版 exe） | 见下面「管理员模式」。勾上之后开机与双击都是以管理员身份启动，**不再弹 UAC** |

设置保存在 `%APPDATA%\SwapMonitors\config.json`，删掉这个文件即可恢复默认。
（从 v1.0 升级上来时这个文件沿用，热键等设置不会丢。）

### 管理员模式（管理员窗口也能搬，且不再弹 UAC）

有些窗口属于以管理员身份运行的程序（表格里进程列显示「（管理员进程）」），
普通权限的进程去 `SetWindowPos` 它们会被系统拒绝（UAC 的**完整性级别隔离**）。
解决办法是让自己也以管理员身份跑，但每次启动都弹一次 UAC 太烦。

**从源码运行**时，启动目标是通用 Python 解释器。为避免给解释器设置长期最高权限，源码版只支持逐次提权。需要时点击 **「以管理员身份重启」**，在 UAC 提示中确认即可。源码版会忽略共享配置里的管理员模式设置，已有发布版任务请在发布版中管理。

**发布版 exe** 勾上 **「记住管理员模式」** 后：

1. 程序注册一条名为 `SwapMonitors-Elevated` 的**计划任务**，
   触发条件是「该用户登录时」，运行级别是 **`HighestAvailable`（最高权限）**。
2. 由任务计划服务代为启动，**全程不弹 UAC**（这是关键 —— 直接给 exe 加
   「以管理员身份运行」兼容性标记，每次启动照样要弹）。
3. 之后无论开机自启还是手动双击 exe，都会自动切到管理员实例上运行。
4. 取消勾选会把这条计划任务删掉，并恢复成普通权限。

首次勾选时需要**提权一次**（当时还没有任务，创建任务本身就得有管理员权限），
程序会问你一句然后以管理员身份重启一次；这一次之后就不会再问了。

> 两个实例不会打架：程序用 `Local\SwapMonitors_<用户SID>` 命名互斥体做**单实例**。
> 已经有一份在跑时，再双击 exe 不会启动第二个（不会出现两个托盘图标），
> 而是把已经在跑的那个窗口叫到前台。

### 排错：托盘里看不到图标

Win11 的任务栏默认会把新注册的托盘图标放进 **`^`（隐藏的图标）** 里，
这不是程序没启动 —— 热键一直都在工作，点一下 `^` 就能看到它。

程序启动时会检测图标在哪（比较图标矩形和溢出面板的位置），发现它被收进 `^` 就弹一次
说明，告诉你它在哪、以及**想让它常显在任务栏上**该怎么做：

1. 点任务栏右下角的 `^`
2. 把「多屏窗口互换」**拖到任务栏上**
3. 或者走设置：**个性化 → 任务栏 → 其他系统托盘图标 → 打开「多屏窗口互换」**

改一次就够了，之后 Windows 自己会记住。

> **v1.1.9 起不再「自动帮你固定」了。** 早先版本一发现图标进了 `^`，就自己去改写
> `HKCU\Control Panel\NotifyIconSettings` 里的 `IsPromoted` 标记，本意是让图标一直可见；
> 结果反而帮了倒忙 —— 只想让它安静待在托盘里的人，每次开机都发现它占着任务栏那一格，
> 而且这个记录是按 exe 路径存的，换过几个目录就攒下好几条，删都不知道从哪删起。
> 现在默认一个字节都不写（想恢复旧行为可以把配置里的 `promote_tray_icon` 改成 `true`），
> 并且会把老版本写下的那条改回收起状态 —— 只改一次，之后以你在系统设置里的选择为准。
>
> 为什么不能做得更「自动」？实测（Win11，自动隐藏任务栏）explorer 在图标创建时读的是
> **自己内存里的缓存**，外部写注册表不会立刻生效，而且图标被移除时它还会把缓存状态写回去
> 覆盖掉。所以「图标放哪」这件事最终只能由用户定。
> 程序另外做了三件事保证图标不丢：注册失败重试 6 轮、收到 `TaskbarCreated` 广播重新挂、
> 每 20 秒心跳检查一次（被系统清掉就自动重挂）。

如果还是不对，跑一下自检把信息发出来：

```bash
SwapMonitors.exe --diag
```

它会打印版本、exe 路径、当前是否管理员、计划任务是否存在/是否最高权限/是否指向当前 exe、
开机自启项是否存在等 —— 排错时把这段贴出来就够了。

### 命令行

同一个 `swap_windows.py` 既是引擎也是 CLI，GUI 只是它的壳：

```bash
python swap_windows.py --list                 # 看看有哪些屏、哪些窗口会被换
python swap_windows.py --dry-run              # 只打印计划，不动任何窗口
python swap_windows.py                        # 真的换（默认互换最左两块）
python swap_windows.py --monitors 1,3         # 指定互换哪两块屏（编号看 --list）
python swap_windows.py --rotate 1,2,3         # 三块屏环形轮转：1→2→3→1
python swap_windows.py --rotate               # 所有屏按顺序轮转
python swap_windows.py --permute "1>2,2>1,4>3,3>4"   # 任意排列，可同时换多对
python swap_windows.py --only-title "记事本"   # 只动标题匹配的窗口
python swap_windows.py --skip-minimized       # 跳过最小化的窗口
python swap_windows.py --gui                  # 静默执行，只在失败时弹窗
```

| 参数 | 说明 |
|---|---|
| `--list` | 列出显示器与待交换窗口 |
| `--dry-run` | 只打印计划 |
| `--monitors 1,2` | 指定互换哪两块屏（默认前两块） |
| `--rotate [1,2,3]` | 环形轮转。`--rotate 1,2,3` 表示 1→2→3→1；不带屏号则所有屏按顺序轮转 |
| `--permute "1>2,2>3,3>1"` | 任意排列，一次可声明多对。空字符串 `""` 合法，表示都不动 |
| `--scale` | 强制按比例缩放（默认按屏对自动判断） |
| `--translate-only` | 强制纯平移 |
| `--exclude-title <正则>` | 额外排除的窗口标题（标题里含匹配片段就排除，如 `Steam`） |
| `--only-title <正则>` | 只处理标题里含匹配片段的窗口 |
| `--only-proc <正则>` | 只处理进程名匹配的窗口 |
| `--exclude-pid 1,2` | 排除指定进程（GUI 用它排除自己） |
| `--skip-minimized` | 不处理最小化窗口 |
| `--no-restore-focus` | 互换后不把原来的前台窗口切回来（默认会切回，对应界面上那个勾选框） |
| `-v` / `-q` | 逐个打印结果 / 静默 |
| `--json` | 以 JSON 输出（GUI 消费这个） |
| `--gui` | 静默执行，失败时弹窗 |

`--permute` 的合法性与冲突会被检查：屏号越界、送往自己、源重复、**目标重复**（两块屏挤到
同一块）都会报错并以退出码 1 结束，不会半个排列生效。`--rotate` 和 `--permute` 同时给时
以 `--permute` 为准。

> **命令行输出也跟着界面语言走**（v1.2.0 起）。`--help`、`--list` 的表头、`--dry-run`
> 的计划、各种报错，都和主界面用同一个语言设置（配置文件里的 `lang`）。独立跑
> `python swap_windows.py` 时没有人设过语言，所以是默认的中文；从 GUI 透传进来时
> 用的是界面上选的那个。`--json` 使用 ASCII 转义，字段名和 `mode` 枚举值跨语言稳定。
> 脚本可读取 `windows[].state_code` 或 `plan[].state_code`，整数值取自 Win32 `showCmd`（1 普通、2 最小化、3 最大化）。
> 原有 `state` 字段保留本地化显示名称，GUI 表格继续使用它。计划中的 `from_monitor`、`to_monitor` 是从 1 开始的屏号；
> `direction` 是给人看的方向文字。窗口显示名 `label`、错误和提示文字也可能随语言变化。

---

## 它是怎么做到的

没有用任何私有 API，全是 Win32 的公开接口（`ctypes` 直接调，无第三方依赖）。

**1. 枚举窗口**

`EnumWindows` 拿到所有顶层窗口，再逐个过滤掉不该动的：不可见的、
`WS_EX_TOOLWINDOW` 的工具窗、被 DWM 隐藏的（`DWMWA_CLOAKED`，也就是其它虚拟桌面上的窗口）、
以及本程序自己。剩下的是「用户看得见、能拖动的窗口」。

**别把正常窗口当系统窗口跳过**：v1.0 的默认跳过名单里除了桌面壳层（`Progman`、`WorkerW`）、
任务栏、输入体验宿主和 DWM，还顺手写了 `Task Manager|任务管理器`。结果就是
**任务管理器永远不跟着屏走** —— 而它只是一个普通窗口：手动拖得动、`Win+Shift+←/→` 也搬得动。
v1.1.6 起已从名单移除。判断「该不该跳过」的标准是它在系统里的角色，不是它的名字听起来重不重要。

**标题为空不等于不是窗口**：Electron 应用（DeepSeek Harness、VS Code、Discord…）的主窗口
经常完全不设标题，早先版本按「没有标题就跳过」处理，结果这些窗口在列表里根本不出现（也就永远搬不动）。
现在改成：标题为空时，要求它有 `WS_CAPTION`（带标题栏）**且**尺寸不小于 160×120，
才当窗口看待 —— 这样既能收下 Electron 主窗，又不会把输入法候选框、隐形辅助窗这类
小尺寸伪窗口一起搬走。列表里这类窗口显示为 `[无标题] <进程名>`。

**2. 判断每个窗口在哪块屏**

`MonitorFromWindow` 得到显示器句柄，`GetMonitorInfoW` 得到它的矩形。
注意**最小化窗口的矩形是 `(-32000, -32000)`** —— 所以对最小化窗口要改用
`GetWindowPlacement().rcNormalPosition` 的中心点来判断它属于哪块屏，否则会全部算错。

**3. 决定「哪块屏送往哪块屏」**

两块屏时就是一个对换。多屏时用一个**排列**表示：`perm = {源屏: 目标屏}`，例如
`{1:2, 2:3, 3:1}` 就是环形轮转。没出现在 `perm` 里的屏，**上面的窗口一个都不动**。
（CLI 的 `--permute "1>2,2>3,3>1"` 和 `--rotate` 就是在拼这个表，GUI 的下拉也是。）

**4. 算新位置**

这是「布局不乱」的核心。设源屏矩形 `src`、目标屏矩形 `dst`：

```
尺寸相同 → 纯平移：      新位置 = 原位置 + (dst.left - src.left, dst.top - src.top)
尺寸不同 → 等比缩放：    sx = dst.w / src.w,  sy = dst.h / src.h
                        新位置 = dst 左上角 + (原位置 - src 左上角) × (sx, sy)
```

平移是可逆的整数加法，所以**换过去再换回来逐像素还原**，不会有累积误差。
缩放模式对 `sx`/`sy` 分别取整，来回换会有 1px 级别的误差，这是数学上不可避免的 —— 也正是
默认只在两块屏尺寸不同时才启用它的原因。

用哪种方式是**按「屏对」分别判断**的，不是一个全局开关：三块屏混排时，`1→2` 可能走平移、
`2→3` 走缩放。这也正是 v1.0 那个全局「等比缩放」选项在多屏下不够用、要改成按对判断的原因。
（界面上那个勾现在是「强制全部缩放」。）

窗口若被换到工作区之外（比如换到一块更小的屏），会被**夹回**工作区范围内。

⚠️ 还有一个容易踩的顺序问题：**必须先把所有窗口的目标位置算完，再统一落地**。
如果边遍历边移动，第二块屏上的窗口已经被搬到别处了，轮到它时读到的就是错的位置 ——
三个窗口会被全部堆到同一块屏上。当前实现是先建完整的 `plan` 列表再逐个 `move_window`，
天然没有这个问题。

**5. 应用位置**

普通窗口直接 `SetWindowPos`。**最大化窗口要特殊处理**：单纯改 `WINDOWPLACEMENT` 里
`rcNormalPosition` 的话，`showCmd` 改了但窗口纹丝不动；必须走
`SetWindowPlacement(SW_SHOWNOACTIVATE)` → `SetWindowPos` → `ShowWindow(SW_MAXIMIZE)`
这三步，并且验证中心点确实落到了目标屏上（失败会重试一次）。

原理是：Windows 用「窗口的**还原位置**落在哪块屏」来决定最大化时贴满哪块屏。
所以在原生 Windows 里你既拖不动也挪不动一个最大化窗口 —— 只能先取消最大化。

**6. 热键与托盘**

`RegisterHotKey` 注册全局热键，跑在一个带真消息泵的独立线程里。
托盘用 `Shell_NotifyIconW`；注意**消息专用窗口（`HWND_MESSAGE`）收不到托盘回调**，
所以这里建的是一个隐藏的普通顶层窗口。点 `✕` 时不是退出而是 `root.withdraw()`，
把界面藏起来、热键继续有效 —— 这也正是你在托盘里还能用热键的原因。

手动双击启动时**一定会把界面显示出来**（否则用户会以为程序没启动）。
只有开机自启那条路会在启动项里带上 `--minimized`，静默待在托盘里。

托盘还有几处 Win11 特有的坑，都做了处理：

- **图标是否会掉**：`Shell_NotifyIconW` 在资源管理器没就绪时会失败；注册后还会收到
  系统的 `TaskbarCreated` 广播（explorer 重启），不重挂的话图标就永久消失。
  所以：注册带 6 轮重试，收到广播就重挂，再每 20 秒用 `Shell_NotifyIconGetRect`
  确认一次图标还在（查不到就自动重挂）。
- **图标会不会被藏进 `^`**：Win11 默认把新图标放进「隐藏的图标」，这本身就是「安静常驻」
  该有的样子，v1.1.9 起程序**不再**擅自把它固定到任务栏上。检测办法是拿图标矩形和
  `TopLevelWindowForOverflowXamlIsland` 的矩形比位置；发现被收进去了就说明一次它在哪、
  想常显该怎么拖 —— 详见上面「排错：托盘里看不到图标」。
- **只允许一个实例**：`Local\SwapMonitors_<用户SID>` 命名互斥体。第二个实例不启动界面，
  而是在 `%APPDATA%\SwapMonitors\show.flag` 留一个旗标就退出；已在运行的实例轮询到
  这个旗标就把窗口提到前台。用文件而不是窗口消息，是为了跨权限也能通信
  （管理员实例 ↔ 普通实例）。

---

## 从源码运行

需要 **Python 3.10–3.13（Windows）**，GUI 需要自带 tkinter 的版本（python.org 的官方版都带）。
没有任何 pip 依赖。

> 为什么不是 3.8+：代码在**语法**上 3.8 也能跑（33 个 `.py` 用 `ast.parse(feature_version=(3, 8))`
> 全部通过，也没用 `removeprefix` 这类 3.9 才有的 API），但 3.8 / 3.9 都已过 EOL，
> CI 又只跑 3.12 —— 写一个从来没有被验证过的下限，等于给用户一个假的保证。
> 想要更宽的范围，得先往 CI 矩阵里加上对应版本，再改这句话。

```bash
python swap_gui.py            # 图形界面
python swap_windows.py --list # 命令行
```

## 自己打包 exe

```bash
build_exe.bat
```

脚本会找一个带 tkinter 的解释器，建虚拟环境装 PyInstaller，生成图标，最后产出
`dist\SwapMonitors.exe`。想指定解释器就设环境变量 `SWAPMONITORS_PY`。

版本要求和上面一致：**3.10–3.13**。这个范围来自 PyInstaller 的支持表，`build_exe.bat`
里也是照着它写的 —— 换更老的解释器打包不一定会立刻报错，但打出来的 exe 能不能在目标机器上
起来就没人验证过了。

> 建议以纯 ASCII 保存这个 bat —— `cmd.exe` 用 OEM 代码页读批处理文件，
> 非 ASCII 字符在部分环境下会让解析出错。

### 正式发版走 CI，不手工传

推一个 `v*` 标签就会触发 `.github/workflows/release.yml`：**先把 `ci.yml` 那套测试
完整跑一遍**，通过了才在 runner 上跑**同一条** `build_exe.bat`，校验产物，然后建
Release 并传 `SwapMonitors.exe`。测试挂了 → 不打包、不建 Release，tag 留在那儿等你修。

> 为什么这层闸门要放在发版流程里：tag push **不匹配** `ci.yml` 的 `branches` 过滤器，
> 也就是说「打 tag」这条路上 CI 本来一次都不会跑。以前全靠人先推 main、等绿了再打 tag，
> 忘一次就把红着的代码发出去。

> **`main` 开了分支保护：禁止 force-push、禁止删除，管理员也一样。** 日常 `git push`
> 不受任何影响，也不需要走 PR；要拦的只是「手滑覆盖掉历史」。真需要改写历史时，先去
> 仓库设置里临时关掉保护 —— 这一步刻意做成必须手动，让改写历史成为一个明确动作。

```bash
# 1) 先把 swap_gui.py 里的 APP_VER 改成新版本并提交（CI 会拿它和 tag 比对，不一致直接失败）
# 2) 打附注标签：正文会被 CI 当成 Release 说明（CI 走 API 读 tag 对象的 .message）
git tag -a v1.2.0 -m "v1.2.0: 一句话概括" -m "详细说明……"
git push origin v1.2.0
```

为什么要这样：以前 exe 是本地打完手工传的，**二进制和提交之间没有任何绑定** ——
脏工作区打出来的 exe 也能挂到某个 tag 上，而 CI 照样全绿，因为它测的是 git 里的代码，
不是你手里那个文件。现在 Release 里的 exe 一定是那个 tag 的代码在 runner 上打的。

想在推 tag 之前先验证一遍流水线：Actions 里手动跑一次 `Release`，**tag 输入框留空**，
它只打包、传 artifact，不碰任何 Release。要补传某个 tag 的附件，就把 tag 名填进去
（`--clobber`，会替换同名附件）—— 此时检出的是**那个 tag 的代码**，不是默认分支的 HEAD，
所以补传不会把新代码挂到旧版本号底下。

## 1.2.1 改了什么

- 从源码运行时，每次需要提权都要点击「以管理员身份重启」并确认 UAC。「记住管理员模式」仅在发布版 exe 中可用。
- JSON 新增跨语言的整数状态码 `windows[].state_code` 和 `plan[].state_code`，取值来自 Win32 `showCmd`。脚本还可读取 `plan[].from_monitor` 和 `plan[].to_monitor` 获取从 1 开始的源屏号和目标屏号。
- 重复静默启动时，已收起的窗口会留在托盘。托盘事件会保留热键注册状态，隐藏区提示失败后可重试。更新开机启动项或删除管理员任务失败时，开关会恢复到原来的状态。

## 1.2.0 改了什么

一件事：**界面现在有英文了。** 主界面、托盘菜单、弹框、气泡、`--help`、`--list`
的输出、诊断信息，全都跟着语言走。

怎么切：主界面最下面一排有个 **界面语言** 下拉框，选 `English` 后**重启程序**生效
（不做热切换 —— 界面文字是在建窗那一刻定死的，热切换要重建整棵控件树，风险远大于
收益）。默认仍然是中文，所以从旧版升上来的界面一个字都不会变；选 `跟随系统` 则按
Windows 的**显示语言**来（只认界面语言，不认区域格式 —— 一个在英文系统上把区域设成
中国的人，看到英文界面是合理的，他读英文没问题，只是喜欢那个日期格式）。

| 之前 | 现在 |
|---|---|
| 英文系统上装这个工具，界面全中文，只能靠猜 | 选一次 `English`，之后处处英文 |
| `--help` 全是中文，`--list` 表头也是 | 跟着界面语言走 |
| 英文系统上把输出重定向到文件，中文全变成 `?????` | 输出统一 UTF-8，不再乱码 |

顺带修了两个**用户看不到、但确实会把功能关掉**的 bug：

1. **「是否以管理员身份重启」那一步在英文界面下不会出现。** 原来是用
   `"拒绝访问" in note` 判断「这个窗口是不是权限不够」，而 `note` 是给人看的说明
   —— 界面一切英文它就不是那四个字了，`in` 判断不报错、只是恒为假。于是用户照样
   看到「部分窗口未能互换」，却再也看不到那个重启提示。现在失败原因单独用一个
   机器可读的 `why` 字段（永不翻译），判定只认它。
2. **`--list` / `--dry-run` 的输出在英文系统上重定向到文件会变成 `?????`。**
   原来只给 `stdout` 加了 `errors="replace"` 兜底，但重定向时用的是系统 ANSI 代码页
   （英文系统 = cp1252），那个编码里根本没有汉字。现在先确保 UTF-8，再兜 replace。

翻译口径（想自己改词条的话）：中文原文就是 key，全在 `swap_i18n.py` 的 `EN_TEXT`
里。带数字的句子写成模板 `T("屏{src}→屏{dst}", src=s, dst=d)`，**不要**写成
`T(f"屏{s}→屏{d}")` —— 后者每种组合都是一条新词条，表永远填不满。测试会拦下这种
写法，也会拦下「表里有、源码里没有」的打错字键。

---

## 1.1.9 改了什么

只改一件事：**托盘图标不再被程序擅自「固定显示在任务栏上」。**

| 之前 | 现在 |
|---|---|
| 图标落进 `^` 隐藏区 → 程序自动写 `IsPromoted=1` → 下次开机它跑到任务栏上占一格，看着像「托盘图标跑错地方了」 | 一个字节都不写，图标就待在 `^` 里；想常显自己拖一次（或在系统设置里打开），那个选择会被尊重 |
| 换过几个目录就攒下几条记录，条条写着 1，删不干净 | 升级后第一次启动把老版本写下的那条改回收起，**只改一次**，之后再不碰注册表 |

为什么是「只改一次」而不是每次启动都纠正：`IsPromoted` 是用户也能改的设置（个性化 →
任务栏 → 其他系统托盘图标）。每次启动都写回 0，等于程序跟用户抢方向盘 —— 用户今天特意
把图标拖出来，明天开机又被塞回去，这种「自作聪明」比什么都不做更糟。

想恢复旧行为（每次开机都固定显示）：在 `%APPDATA%\SwapMonitors\config.json` 里加
`"promote_tray_icon": true`。界面上没有这个开关，因为绝大多数人不需要它。

---

## 1.1.8 修复了什么

一轮代码审查列了 15 项，这一版把其中能修的 14 项全修了（第 15 项是「两个轮询循环可以改成
消息泵」的设计建议，不是 bug，改它要重写托盘线程的主循环，收益是省掉每秒 33 次空转唤醒 ——
不值得冒这个险，明确不做）。每一项都配了「把修复撤掉就会变红」的回归测试。

用户能感觉到的：

| 之前 | 现在 |
|---|---|
| 勾「记住管理员模式」→ 点「是」→ 重启回来发现又没勾上 | 引导走完，计划任务建好，以后开机和双击都不再弹 UAC |
| 在「排除的窗口标题」里打 `(Steam\|Epic).*` 会被吞字符，还每敲一个非法字符弹一次框 | 正常输入；弹框只在离开输入框且真的写错时出现，且不改你写的东西 |
| 「预览计划」里最大化窗口那一行的「互换后」是空的 | 按窗口句柄对齐，最大化窗口也有值 |
| 换热键失败 → 原来能用的那个热键也没了，坏值还落了盘 | 失败就回滚，原来那个继续用 |
| 「互换后把焦点还给原来的窗口」勾不勾都一样 | 真的按勾选来 |
| 界面刷新偶发异常 → 热键从此失灵，只能重启程序 | 异常写日志、状态栏提示一次，心跳继续跳 |
| 连点两次互换 → 报「输出解析失败」，可窗口已经搬了 | 两条路径互斥，各自拿到自己的结果 |
| 屏1→屏2 而屏2 不动 → 两堆窗口叠在一起，一个字都不提示 | 卡片下方红字提醒「屏2 的窗口会留在原地」 |
| 「排除的窗口标题」写 `Steam` 只排掉 Steam **开头**的窗口 | 写 `Steam` 就排掉所有标题含 Steam 的（不用再写 `.*Steam.*`） |
| 热键写 `ctrl+s+d` 显示 `Ctrl+S+D`，实际注册的是 `Ctrl+D` | 当场拒绝，并说明「主键只能有一个」 |
| 程序放在 `R&D` 这类含 `&` 的目录下 → 每次启动都重建一遍计划任务 | XML 反转义，路径比对正确，不再做无用功 |

另外清了四处死代码，并补齐 `user32` 三个函数的 argtypes/restype（64 位下 HWND 被截成
32 位的隐患，本机恰好没出事，属于潜在的崩溃点）。

---

## 自测

```bash
# ---- 不会动你的窗口：任何时候都能跑 ----
python tests/test_map.py              # 映射逻辑与分辨率无关（纯数学）
python tests/test_static.py           # 「引用了但没 import」的全局名
python tests/test_elevate.py          # 提权重启前的 PyInstaller 环境清洗
python tests/test_autostart.py        # 开机自启的「换位置自愈」（写临时目录，不碰真实启动项）
python tests/test_hardening.py        # 四项加固 + 版本号下限
python tests/test_task_command.py     # 计划任务 XML 里的 & 反转义
python tests/test_hotkey_main_key.py  # 热键只能有一个主键
python tests/test_move_window.py      # move_window 的签名与三种状态分支
python tests/test_win32_decls.py      # user32 的 argtypes/restype 有没有漏
python tests/test_title_filter.py     # 排除/只处理标题都是「含即命中」
python tests/test_tray_unpromote.py   # 托盘图标默认收进 ^，老版本写的「固定显示」只修一次
python tests/test_release_notes.py    # 发布说明只来自附注 tag，不会退化成 commit message
python tests/test_version_claim.py    # README / bat / CI 说的 Python 版本是同一个区间
python tests/test_docs_assets.py      # 落地页资源、锚点、下载链接、README 插图都有落点
python tests/test_cli_smoke.py        # 命令行真跑一次
python tests/test_admin_mode.py       # 托盘 TaskbarCreated/图标矩形、空标题窗口、计划任务XML与单实例互斥体
python tests/test_arrange.py          # 排列编辑器逻辑：两屏/三屏/坏配置兜底（用伪造显示器）
python tests/test_partial_perm.py     # 部分排列会提醒「目标屏的窗口会留下」
python tests/test_preview.py          # 预览列按 hwnd 对齐（最大化窗口不再整列空）
python tests/test_regex_input.py      # 「排除标题」逐字符输入不被吞
python tests/test_hotkey_rollback.py  # 换热键失败要回滚
python tests/test_tray_retry.py       # 托盘图标重试不误判失败
python tests/test_focus_restore.py    # 「互换后把焦点还回去」真的生效
python tests/test_poll_resilience.py  # 界面心跳出错不致命
python tests/test_swap_serialized.py  # 两次互换不串台

# ---- 会真的移动窗口：跑之前先把手头的事情存一下 ----
python tests/test_selftest.py         # 造真实窗口跑一遍互换 + 校验最大化/最小化（需两块屏）
python tests/test_maximized.py        # 最大化窗口到底能不能搬（需两块屏）
python tests/verify_gui.py --hotkey --tray --min-check   # 启动 GUI，发真热键，点 ✕，验静默启动

# ---- 需要先 build_exe.bat：验打包出来的 exe 真的能启动 ----
python tests/test_exe_smoke.py        # --help 必须退出码 0，--bogus 必须 2（没打包就跳过）

# ---- 其他 ----
python tests/proto_multiscreen.py     # 多屏映射的可行性原型（纯数学，含「边算边移」反例）
python tests/demo_windows.py          # 摆几个「示例」窗口，方便截图（--maximize 为最大化版）
```

`test_exe_smoke.py` 查的是「PE 头正常」之外的那一半：少打一个 hidden import、
tkinter 的 tcl 目录没进包 —— 这些 PE 头和文件大小全都正常，用户双击才崩。
它只跑 `--help`（走 CLI 分支），不会建窗口、不抢热键，跑着不影响你正开着的正式版。

`test_selftest.py`、`test_maximized.py` 和 `verify_gui.py` 会**真的移动窗口**，跑之前先把手头
的事情存一下。它们都只针对自己造出来的「示例」窗口或独立测试配置，不会碰你的真实窗口和设置：

- `verify_gui.py` 用独立的临时配置（`SWAPMONITORS_CONFIG` 环境变量注入），并且
  **刻意不用 `Ctrl+Alt+S`** —— 你很可能正开着正式版，那个键是它的；脚本用的是 `Ctrl+Alt+F9`。
- `test_maximized.py` 只处理标题以「示例 · 最大化」开头的窗口。
- 收尾只结束**本次启动的进程树**，绝不按窗口标题全盘搜杀。

---

## 已知限制

- **只支持 Windows。** 全是 Win32 API，没有跨平台计划（macOS 侧有现成的工具，Linux 看你的 WM）。
- **管理员窗口需要提权。** 这是 Windows 的 UIPI（用户界面特权隔离）限制：普通进程不能移动
  更高完整性级别进程的窗口。程序里给了提权入口，但要不要提权、什么时候提权由你决定。
  **任务管理器就是典型例子**：它默认就以管理员权限（High 完整性）运行，所以普通权限下
  一定搬不动 —— 在列表里能看到它，一执行就报「拒绝访问（err=5）」。
  勾上「记住管理员模式」之后就跟其它窗口一样了。`err=5` 是判断权限问题的唯一可靠信号。
- **虚拟桌面的窗口会被跳过。** 用 DWM cloaked 状态判定，不会把你在另一个虚拟桌面上的窗口拽过来。
- **UWP 应用可能不听话。** 部分 UWP 窗口由 `ApplicationFrameHost` 托管，位置由系统管，可能搬不动。
  极少数程序也会拒绝被取消最大化 —— 这类窗口会在结果里单独报「最大化窗口未能移动」。
- **多屏 + 分辨率不一致时会有 1px 级误差。** 缩放模式对每个轴分别取整，数学上无法避免；
  同分辨率的屏之间是纯平移，逐像素精确。
- **混合 DPI（不同缩放百分比）没有实测覆盖。** 程序按 PMv2 拿到的是物理像素；如果两块屏
  缩放比例不同，Windows 的虚拟化会让「像素级布局保持不变」无法严格成立。
  这是推理结论，**没有在真实混合 DPI 环境上验证过**，如果你的机器是这样，欢迎反馈实测结果。
- **窗口很多时会有一次可见的「弹跳」。** 最大化窗口必须经历「取消最大化 → 移动 → 重新最大化」，
  所以互换瞬间它们会闪一下。这是绕开系统限制的唯一路径。

## 排错：出问题时去哪儿找线索

程序是 `--windowed` 打包的，**没有控制台**，所以出错时屏幕上什么都不会显示。
从 v1.1.7 起，内部异常会写进：

```
%APPDATA%\SwapMonitors\error.log
```

典型用途：怀疑「有些窗口没被算进来」时，看这个文件里有没有
`枚举窗口 0x… 时出错` —— 有就说明某个窗口的属性读不出来被跳过了
（跳过是刻意的：不能让一个窗口把整份列表截断）。文件超过 200 KB 会自动清空重写。

命令行下另外有两个即时工具：

```bash
SwapMonitors.exe --diag     # 版本、权限、单实例、计划任务、托盘状态一次打全
SwapMonitors.exe --list     # 当前会被互换的窗口清单
```

## 许可

[MIT](LICENSE)

---

## English

**Swap Monitors** — rearrange every window across your monitors with one hotkey
(`Ctrl+Alt+S` by default), keeping snapped layouts intact.

Two monitors swap; three or more can swap, rotate in a ring, or use an arbitrary mapping —
each screen picks where its windows go, and unlisted screens are left completely untouched.

It moves windows by rectangle, not by state, so a maximized window stays maximized and a
snapped window stays snapped. Same-size screens are handled as a pure integer translation
(fully reversible, pixel-exact); mismatched sizes fall back to proportional scaling, decided
per screen *pair*. Runs in the system tray, can relaunch itself elevated to move admin-owned
windows, and has zero third-party dependencies — the `ctypes` + `tkinter` source is ~2k
lines of Python. When running from source, click **Restart as admin** and confirm UAC each time you need elevation. Only the packaged executable offers **Remember admin mode**, so the general-purpose Python interpreter is never registered by the source version as a persistent elevated task.

Windows only. Download `SwapMonitors.exe` from
[Releases](https://github.com/DC1024/swap-monitors/releases/latest).

The interface is bilingual: pick **English** under *界面语言 / Language* at the bottom of
the main window, then restart the app. Chinese is the default so that existing users keep
the UI they know; `跟随系统 / Auto` follows your Windows display language instead.
