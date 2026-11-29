#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
swap_gui.py —— 多屏窗口互换（图形界面 + 全局热键）

界面里能看：两块屏信息、当前会被互换的窗口清单、互换预览。
点一下就能换，也能绑一个全局热键（默认 Ctrl+Alt+S）随时换。
可选：跳过最小化窗口、异分辨率等比缩放、排除指定标题、开机自启。

无第三方依赖（tkinter + ctypes）。打包成 exe 后同样可用。
命令行模式仍保留：带任何参数运行时直接透传给 swap_windows.py。
"""

import ctypes
import json
import os
import queue
import re
import sys
import threading
import time
import tkinter as tk
import traceback
from ctypes import wintypes
from tkinter import font as tkfont
from tkinter import messagebox
from tkinter import ttk
from xml.sax import saxutils

import swap_windows as sw
from swap_i18n import T, current as current_lang, set_language

APP_TITLE = "多屏窗口互换"
APP_VER = "1.2.0"   # 1.2.0：界面支持中文 / English 切换（详见 README 对应小节）
# 排列卡片下拉框里「不参与」那一项的文字。语义上它对应 0 号屏（= 不动），
# 但两者是分开的：0 是数据，这句话是显示，翻成什么语言都不影响取值。
# ⚠️ 这里是**词条 key**，不要直接拿去显示 —— 用的时候写 T(LABEL_NONE)，
# 否则会把 import 那一刻的语言（永远是默认的中文）冻结进常量里。
LABEL_NONE = "不动"
# 配置目录名沿用 "SwapMonitors"，刻意不跟着显示名走 ——
# 这样从 v1.0 升级上来时，热键、排除标题等已有设置不会丢。
CFG_DIR = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "SwapMonitors")
# 允许用环境变量指向别的配置文件（自动化测试必须用它，避免覆盖用户真实设置）
CFG_PATH = os.environ.get("SWAPMONITORS_CONFIG") or os.path.join(CFG_DIR, "config.json")
STARTUP_DIR = os.path.join(os.environ.get("APPDATA") or "", "Microsoft", "Windows",
                           "Start Menu", "Programs", "Startup")
AUTOSTART_CMD = os.path.join(STARTUP_DIR, "SwapMonitors.cmd")
# 第二个实例发现程序已在运行时，留下这个旗标；老实例的轮询会消费它并把界面亮出来。
# 用文件而不是窗口消息：跨权限（普通 → 管理员）也能通信，且不需要 Tk 支持自定义消息。
SHOW_FLAG = os.path.join(CFG_DIR, "show.flag")

DEFAULT_CFG = {
    "hotkey": "ctrl+alt+s",
    "exclude_title": "",
    "skip_minimized": False,
    "scale": False,
    "restore_focus": True,
    "autostart": False,
    "notify_on_swap": True,     # 互换完成后是否弹托盘气泡
    # 界面语言：zh = 中文 / en = English / auto = 跟随系统。
    # **默认 zh 而不是 auto**，两个理由：
    #   1. 老配置里没有这一项，读出来就是这里的默认值 —— 一次升级不该
    #      把人看着眼熟的界面语言悄悄换掉；
    #   2. CI 跑在英文系统上，测试断言的是中文文案。默认跟随系统会让
    #      「测试绿不绿」取决于 runner 的区域设置，那种红最难查。
    # 想跟着系统走的人在配置里写 "auto" 即可（见 swap_i18n 的模块说明）。
    "lang": "zh",
    "permute": None,            # {"1": 2, "2": 1} 这样的「哪块屏送往哪块屏」；None = 默认行为
    "run_as_admin": False,      # 记住管理员模式：由「最高权限」计划任务拉起，免 UAC
    # 托盘图标要不要「固定显示在任务栏上」。**默认关** —— Win11 自己会把图标收进
    # 任务栏的 ^ 隐藏区，那正是「安静常驻」该有的样子。v1.1.8 及以前这里是无条件
    # 写死的（见 _promote_icon 的注释），结果用户只想让它待在托盘里，它却偏偏占了
    # 任务栏那一格。想改回来不用动这个开关：右键任务栏 → 任务栏设置 →
    # 其他系统托盘图标，或者直接把图标从 ^ 拖出来。
    "promote_tray_icon": False,
    # 内部标记：勾选管理员模式后发起了提权重启，等提权后的实例回来补建任务。
    # 带下划线前缀，界面上不出现，但必须落盘（跨进程传递）。
    "_pending_admin_setup": False,
    # 内部标记：这次是「普通实例交棒给计划任务」，新实例要把界面亮出来。
    # 任务的动作里写死了 --minimized（供开机静默用），靠这个标记把手动双击区分开。
    "_handover_show": False,
    # 内部标记：「托盘图标被 Win11 收进 ^ 隐藏区」的说明只弹一次，别反复打扰
    "_overflow_hint_acked": False,
    # 内部标记：老版本写下的「固定显示」已经改回收进 ^，一辈子只做一次
    # （原因见 reset_tray_promotion 的注释 —— 不做成「每次都修」是有意的）
    "_tray_unpromote_done": False,
}
# 注意：这里没有 start_minimized。
# 「手动双击也要收进托盘」是个坑 —— 用户会以为程序没启动。现在只有开机自启
# 那一项（启动项里带 --minimized）才会静默进托盘，手动启动一律把界面显示出来。

# ---- 配色：浅色 + 蓝色科技感 ----
C_BG, C_CARD, C_LINE = "#f4f7fb", "#ffffff", "#d8e2f0"
C_TEXT, C_DIM = "#16283f", "#6b7f99"
C_ACCENT, C_ACCENT_D = "#1f6feb", "#1552b8"
C_OK, C_WARN = "#1a7f4b", "#b4530a"
FONT = "Microsoft YaHei UI"


def load_cfg():
    cfg = dict(DEFAULT_CFG)
    try:
        with open(CFG_PATH, encoding="utf-8") as f:
            cfg.update(json.load(f))
    except Exception:
        pass
    return cfg


def save_cfg(cfg):
    try:
        os.makedirs(os.path.dirname(CFG_PATH), exist_ok=True)
        with open(CFG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


def apply_language(cfg):
    """按配置定下界面语言，返回真正生效的那个（"zh" / "en"）。

    「语言从哪读」是配置的事，所以放在这个文件；「怎么切、查不到怎么办」
    是 swap_i18n 的事。分开的好处是它不依赖 Tk —— 命令行 / 诊断输出
    也能在开窗口之前就把语言定下来。
    """
    return set_language(cfg.get("lang"))


# ============================================================ 全局热键

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 1, 2, 4, 8, 0x4000
WM_HOTKEY, WM_DESTROY = 0x0312, 0x0002
VK_F1 = 0x70
HWND_MESSAGE = -3
# 允许当主键的字符。刻意**不**用 str.isalnum() 判：它对 '中'、'あ' 也返回真，
# 而 ord() 出来是 20013 这种 RegisterHotKey 根本不认的虚键码。
MAIN_KEYS = frozenset("0123456789abcdefghijklmnopqrstuvwxyz")

MB_ICONINFORMATION, MB_ICONWARNING, MB_TOPMOST = 0x40, 0x30, 0x40000

u32 = ctypes.WinDLL("user32", use_last_error=True)
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT,
                             wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("style", wintypes.UINT),
                ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE),
                ("hIcon", wintypes.HICON), ("hCursor", wintypes.HANDLE),
                ("hbrBackground", wintypes.HBRUSH), ("lpszMenuName", wintypes.LPCWSTR),
                ("lpszClassName", wintypes.LPCWSTR), ("hIconSm", wintypes.HICON)]


class MSG(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("message", wintypes.UINT),
                ("wParam", wintypes.WPARAM), ("lParam", wintypes.LPARAM),
                ("time", wintypes.DWORD), ("pt", ctypes.c_long * 2)]


u32.DefWindowProcW.restype = LRESULT
u32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
u32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
u32.RegisterClassExW.restype = wintypes.WORD
u32.CreateWindowExW.restype = wintypes.HWND
u32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                wintypes.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, wintypes.HWND, wintypes.HMENU,
                                wintypes.HINSTANCE, wintypes.LPVOID]
u32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
u32.RegisterHotKey.restype = wintypes.BOOL
u32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
u32.PeekMessageW.argtypes = [ctypes.POINTER(MSG), wintypes.HWND, wintypes.UINT,
                             wintypes.UINT, wintypes.UINT]
u32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
u32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
u32.DestroyWindow.argtypes = [wintypes.HWND]

# 这三个以前**一个声明都没有**，全靠 ctypes 的默认值（参数按 c_int、返回值按
# c_int 处理）。u32 是独立的 WinDLL 实例，拿不到 swap_windows.user32 上声明过的
# 类型。64 位下 HWND 是 8 字节：FindWindowW 的返回值会被截成 32 位，再把截断后
# 的值传给 GetWindowRect —— 属于「本机恰好没出事」的潜在崩溃点，不是现网 bug。
# 本机实测 FindWindowW("Shell_TrayWnd") 返回 852304，截断前后一致，所以一直没暴露。
u32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
u32.FindWindowW.restype = wintypes.HWND
u32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
u32.GetWindowRect.restype = wintypes.BOOL
u32.SetForegroundWindow.argtypes = [wintypes.HWND]
u32.SetForegroundWindow.restype = wintypes.BOOL

# ---------------------------------------------------------------- 托盘图标

shell32 = ctypes.WinDLL("shell32", use_last_error=True)

NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_INFO = 0x1, 0x2, 0x4, 0x10
NIIF_INFO, NIIF_WARNING = 0x1, 0x2
IMAGE_ICON, LR_LOADFROMFILE, LR_DEFAULTSIZE = 1, 0x0010, 0x0040
SM_CXSMICON = 49
WM_TRAYICON = 0x8000 + 1               # WM_APP + 1
WM_LBUTTONUP, WM_LBUTTONDBLCLK, WM_RBUTTONUP = 0x0202, 0x0203, 0x0205
TPM_RIGHTBUTTON, TPM_RETURNCMD, TPM_NONOTIFY = 0x0002, 0x0100, 0x0080
MF_STRING, MF_SEPARATOR = 0x0000, 0x0800
# 诊断弹窗用；argtypes 一定要声明，否则 64 位下 LPWSTR 会被截成 32 位
u32.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR,
                            wintypes.LPCWSTR, wintypes.UINT]
u32.MessageBoxW.restype = ctypes.c_int


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD), ("Data4", ctypes.c_byte * 8)]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND),
                ("uID", wintypes.UINT), ("uFlags", wintypes.UINT),
                ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HICON),
                ("szTip", ctypes.c_wchar * 128), ("dwState", wintypes.DWORD),
                ("dwStateMask", wintypes.DWORD), ("szInfo", ctypes.c_wchar * 256),
                ("uVersion", wintypes.UINT), ("szInfoTitle", ctypes.c_wchar * 64),
                ("dwInfoFlags", wintypes.DWORD), ("guidItem", GUID),
                ("hBalloonIcon", wintypes.HICON)]


class NOTIFYICONIDENTIFIER(ctypes.Structure):
    """Shell_NotifyIconGetRect 的入参。注意它和 NOTIFYICONDATAW 布局不同，
    不能混用（中间少了 uFlags/uCallbackMessage/hIcon/szTip 这几段）。"""
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND),
                ("uID", wintypes.UINT), ("guidItem", GUID)]


shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD,
                                      ctypes.POINTER(NOTIFYICONDATAW)]
shell32.Shell_NotifyIconW.restype = wintypes.BOOL
try:
    shell32.Shell_NotifyIconGetRect.argtypes = [ctypes.POINTER(NOTIFYICONIDENTIFIER),
                                               ctypes.POINTER(wintypes.RECT)]
    shell32.Shell_NotifyIconGetRect.restype = ctypes.c_long
except AttributeError:      # 极老的系统没有这个导出，退化为"无法自检"
    shell32.Shell_NotifyIconGetRect = None
u32.CreatePopupMenu.restype = wintypes.HMENU
u32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t,
                            wintypes.LPCWSTR]
u32.DestroyMenu.argtypes = [wintypes.HMENU]
u32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int,
                               ctypes.c_int, ctypes.c_int, wintypes.HWND,
                               ctypes.c_void_p]
u32.TrackPopupMenu.restype = ctypes.c_int
u32.GetCursorPos.argtypes = [ctypes.POINTER(sw.POINT)]
u32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                           ctypes.c_int, ctypes.c_int, wintypes.UINT]
u32.LoadImageW.restype = wintypes.HANDLE
u32.GetSystemMetrics.argtypes = [ctypes.c_int]
u32.LoadIconW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR]
u32.LoadIconW.restype = wintypes.HANDLE
u32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM,
                             wintypes.LPARAM]
u32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
u32.RegisterWindowMessageW.restype = wintypes.UINT

# explorer（任务栏）重启或首次就绪时会广播这条消息。收到它必须重新 NIM_ADD，
# 否则托盘图标会永久消失（开机自启最常撞到的就是这一条）。
WM_TASKBARCREATED = u32.RegisterWindowMessageW("TaskbarCreated")

# Win11 会把「未固定」的图标默认收进「隐藏的图标 ^」溢出区。
# Shell_NotifyIconGetRect 拿到的 rect 若落在 ^ 按钮位置，就说明没固定上。
NIIF_NONE = 0x0
S_OK = 0

HK_CLS = "SwapMonitorsTraySink"

_SINK_HANDLERS = {}          # hwnd -> 处理函数；返回 True 表示已处理


def _hk_wndproc(hwnd, msg, wp, lp):
    h = _SINK_HANDLERS.get(int(hwnd or 0))
    if h is not None:
        try:
            if h(hwnd, msg, wp, lp):
                return 0
        except Exception:
            pass
    return u32.DefWindowProcW(hwnd, msg, wp, lp)


# 必须持模块级引用：ctypes 回调被 GC 回收后，窗口类里存的函数指针就悬空了 → 收消息即崩
_HK_WNDPROC_REF = WNDPROC(_hk_wndproc)


# ---------------------------------------------------------------- 权限（UAC）

def is_elevated():
    """当前进程是否已是管理员权限（读令牌的 TokenElevation，比 IsUserAnAdmin 可靠）。

    argtypes 必须显式给全：GetCurrentProcess() 返回的是 -1 伪句柄，经
    c_void_p 转成 Python 里的 2**64-1；若让 ctypes 按默认的 c_int 传参，
    OpenProcessToken 会抛 OverflowError，被下面的 except 吞掉后这里就
    永远返回 False —— v1.1.1 及之前正是这个坑：明明已经提权成功，
    界面却一直显示「普通用户」，而且提权后再点提权还会再来一遍。
    """
    try:
        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        TOKEN_QUERY, TokenElevation = 0x0008, 20
        k32.GetCurrentProcess.argtypes = []
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                              ctypes.POINTER(wintypes.HANDLE)]
        advapi32.OpenProcessToken.restype = wintypes.BOOL
        advapi32.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int,
                                                 wintypes.LPVOID, wintypes.DWORD,
                                                 ctypes.POINTER(wintypes.DWORD)]
        advapi32.GetTokenInformation.restype = wintypes.BOOL
        h = wintypes.HANDLE()
        if not advapi32.OpenProcessToken(k32.GetCurrentProcess(), TOKEN_QUERY,
                                         ctypes.byref(h)):
            return False
        try:
            val, n = wintypes.DWORD(), wintypes.DWORD()
            if not advapi32.GetTokenInformation(h, TokenElevation, ctypes.byref(val),
                                                ctypes.sizeof(val), ctypes.byref(n)):
                return False
            return bool(val.value)
        finally:
            k32.CloseHandle(h)
    except Exception:
        return False


def _sanitize_env_for_independent_child():
    """拉起「独立新实例」前，把 PyInstaller 的内部环境变量摘干净。

    为什么需要这一步（v1.1.1 修复的提权崩溃）：
    - PyInstaller 6.9 起，用同一个 exe 再拉起的进程默认被当成「worker 子进程」，
      会复用父进程的解包目录；官方文档要求重启场景必须设
      PYINSTALLER_RESET_ENVIRONMENT=1 才会被当作独立实例。
    - 6.22.1 起又加了安全校验（#9492/#9520）：UAC 提权的 onefile 进程若继承了
      上一实例的 _PYI_* 内部变量，会被当成 onefile 子进程去校验「原始父进程」，
      而原 bootloader 在旧实例退出时就没了 —— 于是弹
      「Security validation failure: invalid originating onefile parent process
      (PID not found)」，提权重启直接失败、新旧两个都没了。
    ShellExecuteW 的子进程继承的是调用方**此刻**的环境块，所以这里先摘掉
    _PYI_*、设上官方开关，等 ShellExecuteW 把环境块复制走之后再原样还原。
    返回还原用的快照（交给 _restore_env_for_child）。
    """
    saved = {k: os.environ[k] for k in list(os.environ) if k.startswith("_PYI_")}
    for k in saved:
        del os.environ[k]
    saved["PYINSTALLER_RESET_ENVIRONMENT"] = os.environ.get("PYINSTALLER_RESET_ENVIRONMENT")
    os.environ["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return saved


def _restore_env_for_child(saved):
    """把 _sanitize_env_for_independent_child 改动的环境变量原样还原。"""
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def relaunch_as_admin():
    """弹 UAC 以管理员身份重启自己。返回 True 表示已成功拉起（调用方应自行退出）。"""
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    shell32.ShellExecuteW.restype = wintypes.HINSTANCE
    shell32.ShellExecuteW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                      wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_int]
    if getattr(sys, "frozen", False):
        exe, params, cwd = sys.executable, "", os.path.dirname(sys.executable)
    else:
        exe = sys.executable
        params = f'"{os.path.abspath(__file__)}"'
        cwd = os.path.dirname(os.path.abspath(__file__))
    saved = _sanitize_env_for_independent_child()
    try:
        ret = shell32.ShellExecuteW(None, "runas", exe, params, cwd, 1)  # SW_SHOWNORMAL
    finally:
        _restore_env_for_child(saved)
    return int(ret or 0) > 32          # >32 表示成功；5 = 用户在 UAC 上点了「否」


class Toggle(tk.Frame):
    """自绘开关项 —— clam 主题自带的勾选框记号太含糊，自己画一个清楚的。"""

    def __init__(self, parent, text, var, command=None):
        super().__init__(parent, bg=C_BG)
        self.var, self.command = var, command
        self.mark = tk.Label(self, text="", bg=C_BG, font=(FONT, 10, "bold"),
                             width=2, cursor="hand2")
        self.mark.pack(side="left")
        self.label = tk.Label(self, text=text, bg=C_BG, fg=C_TEXT, font=(FONT, 9),
                              cursor="hand2")
        self.label.pack(side="left")
        for w in (self, self.mark, self.label):
            w.bind("<Button-1>", self._toggle)
        self._refresh()

    def _toggle(self, _=None):
        self.var.set(not self.var.get())
        self._refresh()
        if self.command:
            self.command()

    def _refresh(self):
        on = bool(self.var.get())
        self.mark.configure(text="✓" if on else "○",
                            fg=C_ACCENT if on else "#b7c6d9")


def parse_hotkey(spec):
    """'ctrl+alt+s' / 'ctrl+shift+f9' → (mods, vk, 显示名)

    两条硬性约束（v1.1.7 补，之前一条都没拦）：

      * **必须带 Ctrl / Alt / Win 之一。** 否则用户可以设一个裸 `s`，
        注册成全局热键之后**整个系统里打字就废了** —— 这不是「不好用」，是事故。
        Shift 单独不算数：`shift+字母` 同样干扰正常输入，而且无数程序
        的快捷键本身就长这样，几乎必撞。
      * 主键只认 `[a-z0-9]` 和 F1–F24。原先写的是 `part.isalnum()`，
        而 Python 里 `'中'.isalnum()` 为真 → `ord('中') = 20013` 传进
        RegisterHotKey 必然失败，界面却报「已被其他程序占用」，纯误导。
      * **主键只能有一个。** 原先 `ctrl+s+d` 会把 vk 悄悄覆盖成 D，
        界面显示 `Ctrl+S+D`、实际注册的是 `Ctrl+D` —— 用户按 S 没反应，
        看设置又"明明写着 S"，是最难自查的一类不一致。
    """
    mods, vk, vk_name, names = 0, None, "", []
    unknown = []
    for part in re.split(r"[+\-\s]+", (spec or "").strip().lower()):
        if not part:
            continue
        if part in ("ctrl", "control"):
            mods |= MOD_CONTROL
            names.append("Ctrl")
        elif part == "alt":
            mods |= MOD_ALT
            names.append("Alt")
        elif part == "shift":
            mods |= MOD_SHIFT
            names.append("Shift")
        elif part in ("win", "super", "cmd"):
            mods |= MOD_WIN
            names.append("Win")
        else:
            # 剩下的都该是主键：F1–F24 或单个字母/数字
            if re.fullmatch(r"f([1-9]|1[0-9]|2[0-4])", part):
                new_vk, shown = VK_F1 + int(part[1:]) - 1, part.upper()
            elif len(part) == 1 and part in MAIN_KEYS:
                new_vk, shown = ord(part.upper()), part.upper()
            else:
                unknown.append(part)
                continue
            if vk is not None:
                raise ValueError(
                    T("主键只能有一个：已经写了 {written}，又出现 {again}"
                      "（多出来的那个会被悄悄丢掉，注册的其实是 {written}）",
                      written=vk_name, again=shown))
            vk, vk_name = new_vk, shown
            names.append(shown)
    if unknown:
        raise ValueError(T("认不出这部分：{parts}（主键只能是字母、数字或 F1–F24）",
                           parts=T("、").join(unknown)))
    if vk is None:
        raise ValueError(T("热键里至少要有一个主键，例如 ctrl+alt+s"))
    if not mods & (MOD_CONTROL | MOD_ALT | MOD_WIN):
        raise ValueError(T("必须带上 Ctrl / Alt / Win 之一："
                           "只按一个字母会把正常输入全抢走"))
    return mods, vk, "+".join(dict.fromkeys(names))


# ======================================== 托盘图标：显示在任务栏上，还是收进 ^

# Win11 把每个托盘图标的「显示 / 收起」记在这里。子键名是按 exe 路径算出来的哈希，
# 所以**必须按 ExecutablePath 找**，不能按子键名猜：同一个程序换个目录就会多出一条，
# 调试期间来回拷几个目录，注册表里就能攒下好几条互不相干的记录。
NOTIFY_KEY = r"Control Panel\NotifyIconSettings"
NOTIFY_VALUE = "IsPromoted"


def reset_tray_promotion(cfg, reg=None, frozen=None, exe=None):
    """把「图标固定显示在任务栏上」改回 Win11 默认的「收进 ^」，**一辈子只做一次**。

    为什么要有这个函数：v1.1.8 及以前，程序一发现图标落进了 ^ 就顺手把 IsPromoted
    写成 1，想让图标「一直看得见」。可这个值对**下次登录**是生效的 —— 于是变成：
    用户只想让它安静待在托盘里，它偏偏占着任务栏那一格；而且记录按 exe 路径存，
    换过几个目录就会攒下好几条，条条都写着 1，删都不知道从哪删起。
    v1.1.9 起不再主动写这个值（除非配置里 promote_tray_icon 明确要），这里负责
    把老版本写下的那条改回 0。

    为什么只做一次（不是图省事）：用户完全可能**自己就想**让图标显示在任务栏上
    （右键任务栏 → 任务栏设置 → 其他系统托盘图标 里能改）。每次启动都改回去，就等于
    天天跟用户对着干。所以修完就在配置里记一笔，以后再也不碰 —— 之后的任何改动
    都是用户自己的选择。

    时序也是硬要求：必须在 Shell_NotifyIcon(NIM_ADD) **之前**调用。explorer 是在图标
    创建那一刻去读记录的，而且以自己内存里的缓存为准；图标挂上之后再写，多半会被它
    在图标销毁时写回去覆盖掉（2026-10-11 实测）。

    返回 True 表示这次真的改动了注册表。任何失败都只返回 False，绝不抛异常。
    """
    if cfg.get("promote_tray_icon"):
        return False                # 用户明确要固定在任务栏上，别动
    if cfg.get("_tray_unpromote_done"):
        return False                # 已经处理过；以后的变化都是用户自己的选择
    if frozen is None:
        frozen = bool(getattr(sys, "frozen", False))
    if not frozen:
        # 跑源码时托盘图标属于 python.exe，那条记录不归我们管
        return False
    if reg is None:
        try:
            import winreg as reg
        except ImportError:         # 非 Windows
            return False
    if exe is None:
        exe = os.path.abspath(sys.executable)

    changed = False
    try:
        key = reg.OpenKey(reg.HKEY_CURRENT_USER, NOTIFY_KEY, 0,
                          reg.KEY_READ | reg.KEY_WRITE)
    except OSError:
        # Win10 根本没有这个键 —— 没得修，但也算「处理过了」，
        # 免得上 Win11 之后还得靠运气重来一次
        cfg["_tray_unpromote_done"] = True
        return False
    try:
        for i in range(reg.QueryInfoKey(key)[0]):
            try:
                sub = reg.EnumKey(key, i)
                sk = reg.OpenKey(key, sub, 0, reg.KEY_READ | reg.KEY_WRITE)
            except OSError:
                continue            # 这条读不了（权限/刚被删），跳过，别拖累其它条
            try:
                path = str(reg.QueryValueEx(sk, "ExecutablePath")[0])
                if path.lower() != exe.lower():
                    continue        # 别的程序的记录，一根手指都不许碰
                try:
                    if int(reg.QueryValueEx(sk, NOTIFY_VALUE)[0]) == 0:
                        continue    # 已经是「收进 ^」，不用动
                except (OSError, TypeError, ValueError):
                    continue        # 没有这个值 = 走系统默认，同样是收进 ^
                reg.SetValueEx(sk, NOTIFY_VALUE, 0, reg.REG_DWORD, 0)
                changed = True
            except OSError:
                continue
            finally:
                try:
                    reg.CloseKey(sk)
                except OSError:
                    pass
    except OSError:
        pass                        # 枚举到一半被拒（权限/并发改动）：已经改的算数
    finally:
        try:
            reg.CloseKey(key)
        except OSError:
            pass
    cfg["_tray_unpromote_done"] = True
    return changed


class TrayThread(threading.Thread):
    """独立线程持有隐藏窗口，负责：全局热键 + 托盘图标 + 托盘右键菜单。
    所有 Win32 消息都在这个线程自己的循环里处理，不干扰 Tk 的消息循环。"""

    MENU_SWAP, MENU_PREVIEW, MENU_SHOW, MENU_EXIT = 101, 102, 103, 104

    def __init__(self, results, icon_path=None):
        super().__init__(daemon=True)
        self.results = results          # 回传事件给 UI
        self.cmds = queue.Queue()
        self.hwnd = None
        self.icon_path = icon_path
        self.hicon = None
        self.nid = None
        self._spec = None
        self._shown_hk = ""
        self._stop = False

    # ---- UI 侧调用 ----
    def set_hotkey(self, spec):
        self.cmds.put(("set", spec))

    def notify(self, title, text, warning=False):
        self.cmds.put(("notify", (title, text, warning)))

    def reinit_tray(self):
        """explorer 重启后重新挂托盘图标（由 UI 线程转发）。"""
        self.cmds.put(("reinit", None))

    # ---- 供 UI 线程查询（只读，无副作用）----
    def icon_rect(self):
        try:
            return self._icon_rect()
        except Exception:
            return None

    def promote_icon(self):
        try:
            return self._promote_icon()
        except Exception:
            return False

    def stop(self):
        self._stop = True
        self.cmds.put(("quit", None))

    # ---- 线程内部 ----
    def _create_window(self):
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = _HK_WNDPROC_REF
        wc.lpszClassName = HK_CLS
        if not u32.RegisterClassExW(ctypes.byref(wc)) and ctypes.get_last_error() != 1410:
            return None
        # 必须是"真实但不显示"的顶层窗口：message-only 窗口收不到托盘回调
        hwnd = u32.CreateWindowExW(0, HK_CLS, HK_CLS, 0, 0, 0, 0, 0,
                                   None, None, None, None)
        if hwnd:
            _SINK_HANDLERS[int(hwnd)] = self._on_message
        return hwnd

    def _load_icon(self):
        size = u32.GetSystemMetrics(SM_CXSMICON) or 16
        if self.icon_path and os.path.exists(self.icon_path):
            h = u32.LoadImageW(None, self.icon_path, IMAGE_ICON, size, size,
                               LR_LOADFROMFILE)
            if h:
                return h
        return u32.LoadIconW(None, ctypes.cast(32512, wintypes.LPCWSTR))  # IDI_APPLICATION

    def _add_icon(self):
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self.hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAYICON
        nid.hIcon = self.hicon
        nid.szTip = self._tip_text()
        self.nid = nid
        return bool(shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)))

    def _icon_rect(self):
        """图标在屏幕上的矩形；拿不到返回 None。"""
        if shell32.Shell_NotifyIconGetRect is None:
            return None
        ident = NOTIFYICONIDENTIFIER()
        ident.cbSize = ctypes.sizeof(NOTIFYICONIDENTIFIER)
        ident.hWnd = self.hwnd
        ident.uID = 1
        r = wintypes.RECT()
        return r if shell32.Shell_NotifyIconGetRect(ctypes.byref(ident),
                                                   ctypes.byref(r)) == S_OK else None

    def _add_icon_with_retry(self, tries=6, delay=0.4):
        """托盘就绪需要时间：explorer 刚起来时 NIM_ADD 会失败或落不到位，重试几轮。

        关键：NIM_ADD 对同一个 (hWnd, uID) 只能成功一次，第二次会返回 False
        （图标已经在了，实测如此）。所以「加进去了但还查不到矩形」这种情况
        **绝不能**再调一次 NIM_ADD —— 老代码每轮都调，于是第二次起全是假失败，
        还会把 self.nid 清成 None，导致之后刷新提示、弹气泡、退出时摘图标
        全部静默失效。加成功过就只轮询矩形。
        """
        if self.nid is not None and self._refresh_tip():
            return True
        added = False
        for i in range(tries):
            if not added:
                added = self._add_icon()
                if not added:
                    # 典型失败：Shell_NotifyIcon 拿不到 explorer 的窗口（开机太早）
                    self.nid = None
            if added and self._icon_rect() is not None:
                return True
            if i < tries - 1:
                time.sleep(delay)
        # 加成功但始终查不到矩形：图标其实是在的（大概率被 Win11 收进了 ^ 溢出区），
        # 别报「创建失败」骗人 —— 之后 _maybe_hint_overflow 会解释这件事。
        return added

    def _promote_icon(self):
        """把图标标记成「固定显示在任务栏上」—— 写 HKCU 里 explorer 维护的那条记录。

        **默认不走这条路**，只有配置里 promote_tray_icon=true 才会被调用（v1.1.8 及
        以前是无条件调用的）。为什么翻过来：用户要的是「安静常驻托盘」，把它固定到
        任务栏上正好反着来，还顺手在注册表里留下一堆按路径分身的垃圾记录。
        写失败只返回 False，不加戏。
        """
        try:
            import winreg
            exe = os.path.abspath(sys.executable)
            if not getattr(sys, "frozen", False):
                return False
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                 r"Control Panel\NotifyIconSettings", 0,
                                 winreg.KEY_READ | winreg.KEY_WRITE)
            n = winreg.QueryInfoKey(key)[0]
            hit = False
            for i in range(n):
                sub = winreg.EnumKey(key, i)
                try:
                    sk = winreg.OpenKey(key, sub, 0, winreg.KEY_READ | winreg.KEY_WRITE)
                    path = str(winreg.QueryValueEx(sk, "ExecutablePath")[0])
                except OSError:
                    continue
                if path.lower() == exe.lower():
                    winreg.SetValueEx(sk, "IsPromoted", 0, winreg.REG_DWORD, 1)
                    hit = True
            return hit
        except Exception:
            return False

    def _ensure_icon(self):
        """注册托盘图标；成功后再判断它有没有被 Win11 收进溢出区。"""
        if self.hwnd is None:
            return
        if self._add_icon_with_retry():
            self.results.put(("tray_ok", True))
        else:
            self.results.put(("tray_ok", False))

    def _tip_text(self):
        hk = self._shown_hk or T("未设热键")
        # 分隔符（全角空格 + 间隔号）留在格式串里，可翻的部分各走各的词条。
        # 不把整句做成一条带 {占位} 的词条：那样 key 在源码里根本搜不到，
        # 「表里的键必须能在源码里找到」这条守卫就废了。
        return (f"{T(APP_TITLE)}　·　{T('热键')} {hk}"
                f"　·　{T('左键双击显示、右键菜单')}")

    def _refresh_tip(self):
        if not self.nid:
            return
        self.nid.uFlags = NIF_TIP
        self.nid.szTip = self._tip_text()
        return bool(shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(self.nid)))

    def _balloon(self, title, text, warning=False):
        if not self.nid:
            return
        self.nid.uFlags = NIF_INFO | NIF_ICON | NIF_TIP
        self.nid.szInfoTitle = (title or APP_TITLE)[:63]
        self.nid.szInfo = (text or "")[:255]
        self.nid.dwInfoFlags = NIIF_WARNING if warning else NIIF_INFO
        shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(self.nid))

    def _popup_menu(self):
        hmenu = u32.CreatePopupMenu()
        u32.AppendMenuW(hmenu, MF_STRING, self.MENU_SWAP, T("立即互换窗口"))
        u32.AppendMenuW(hmenu, MF_STRING, self.MENU_PREVIEW, T("预览互换计划"))
        u32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
        u32.AppendMenuW(hmenu, MF_STRING, self.MENU_SHOW, T("显示主界面"))
        u32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
        u32.AppendMenuW(hmenu, MF_STRING, self.MENU_EXIT, T("退出"))
        pt = sw.POINT()
        u32.GetCursorPos(ctypes.byref(pt))
        # TrackPopupMenu 要求先把自己置前台，否则点到菜单外面菜单不消失
        u32.SetForegroundWindow(self.hwnd)
        cmd = u32.TrackPopupMenu(hmenu, TPM_RIGHTBUTTON | TPM_RETURNCMD | TPM_NONOTIFY,
                                 pt.x, pt.y, 0, self.hwnd, None)
        u32.PostMessageW(self.hwnd, 0, 0, 0)      # WM_NULL，收尾
        u32.DestroyMenu(hmenu)
        mapping = {self.MENU_SWAP: "tray_swap", self.MENU_PREVIEW: "tray_preview",
                   self.MENU_SHOW: "tray_show", self.MENU_EXIT: "tray_exit"}
        if cmd in mapping:
            self.results.put((mapping[cmd], None))

    def _on_message(self, hwnd, msg, wp, lp):
        if msg == WM_HOTKEY:
            self.results.put(("hotkey", None))
            return True
        if msg == WM_TASKBARCREATED and WM_TASKBARCREATED:
            # explorer 重启 / 任务栏刚就绪：之前注册的图标已经没了，必须重加
            self.nid = None
            self.results.put(("tray_reinit", None))
            return True
        if msg == WM_TRAYICON:
            ev = int(lp) & 0xFFFF
            if ev in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                self.results.put(("tray_show", None))
            elif ev == WM_RBUTTONUP:
                self._popup_menu()
            return True
        return False

    def run(self):
        self.hwnd = self._create_window()
        if not self.hwnd:
            self.results.put(("hk_fail", T("无法创建托盘/热键窗口")))
            return
        self.hicon = self._load_icon()
        self._ensure_icon()
        msg = MSG()
        while not self._stop:
            while u32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):  # PM_REMOVE
                u32.TranslateMessage(ctypes.byref(msg))
                u32.DispatchMessageW(ctypes.byref(msg))
            try:
                while True:
                    op, val = self.cmds.get_nowait()
                    if op == "set":
                        self._apply(val)
                    elif op == "reinit":
                        self._ensure_icon()
                    elif op == "notify":
                        self._balloon(*val)
                    elif op == "quit":
                        self._stop = True
            except queue.Empty:
                pass
            time.sleep(0.03)
        # 退出：先摘托盘图标，再卸热键，最后销毁窗口
        if self.nid:
            try:
                shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self.nid))
            except Exception:
                pass
        _SINK_HANDLERS.pop(int(self.hwnd or 0), None)
        u32.UnregisterHotKey(self.hwnd, 1)
        u32.DestroyWindow(self.hwnd)

    def _apply(self, spec):
        # 先记住现在生效的那个：新的注册不上时必须把它装回去。否则用户会从
        # 「有个能用的热键」变成「一个都没有」—— 因为上面这行 Unregister 已经
        # 把老热键真放掉了，比不改还糟。
        old_spec, old_shown = self._spec, self._shown_hk
        u32.UnregisterHotKey(self.hwnd, 1)
        try:
            mods, vk, shown = parse_hotkey(spec)
        except ValueError as e:
            back = self._restore_hotkey(old_spec, old_shown)
            self.results.put(("hk_fail", str(e) + (
                T("（原来的 {back} 仍在生效）", back=back) if back else "")))
            return
        if u32.RegisterHotKey(self.hwnd, 1, mods | MOD_NOREPEAT, vk):
            self._spec = spec
            self._shown_hk = shown
            self._refresh_tip()
            self.results.put(("hk_ok", (shown, spec)))
        else:
            err = ctypes.get_last_error()
            back = self._restore_hotkey(old_spec, old_shown)
            self.results.put(("hk_fail", T(
                "{combo} 已被其他程序占用（Win32 错误 {err}），换一个组合试试",
                combo=shown, err=err)
                + (T("；原来的 {back} 仍在生效", back=back) if back
                   else T("；当前没有热键可用"))))

    def _restore_hotkey(self, spec, shown):
        """把之前那个热键重新注册回去；返回实际生效的显示名（没有就是空串）。"""
        if not spec:
            self._spec, self._shown_hk = None, ""
            self._refresh_tip()
            return ""
        try:
            mods, vk, parsed = parse_hotkey(spec)
        except ValueError:
            self._spec, self._shown_hk = None, ""
            self._refresh_tip()
            return ""
        if u32.RegisterHotKey(self.hwnd, 1, mods | MOD_NOREPEAT, vk):
            self._spec = spec
            self._shown_hk = shown or parsed
            self._refresh_tip()
            return self._shown_hk
        self._spec, self._shown_hk = None, ""
        self._refresh_tip()
        return ""


# ============================================================ 主界面


def _ascii_path(path):
    """尽量返回纯 ASCII 的 8.3 短路径 —— .cmd 里带中文路径极易因编码而失效。"""
    try:
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.GetShortPathNameW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
        k.GetShortPathNameW.restype = wintypes.DWORD
        n = k.GetShortPathNameW(path, None, 0)
        if n:
            buf = ctypes.create_unicode_buffer(n)
            if k.GetShortPathNameW(path, buf, n) and all(ord(c) < 128 for c in buf.value):
                return buf.value.replace("/", "\\")
    except Exception:
        pass
    return path.replace("/", "\\")   # cmd.exe 里必须用反斜杠，正斜杠会被当开关


def _write_ascii_file(path, text):
    """按 cmd.exe 能正确解析的编码写文件：全 ASCII 用 ascii，否则用系统 ANSI(mbcs)。"""
    enc = "ascii" if all(ord(c) < 128 for c in text) else "mbcs"
    import tempfile
    data = text.encode(enc)
    fd, temporary = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)
    return enc


def _long_path(p):
    """把 8.3 短路径还原成长路径，用于路径比对（.cmd 里写的是短路径）。"""
    try:
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.GetLongPathNameW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
        k.GetLongPathNameW.restype = wintypes.DWORD
        n = k.GetLongPathNameW(p, None, 0)
        if n:
            buf = ctypes.create_unicode_buffer(n)
            if k.GetLongPathNameW(p, buf, n):
                return buf.value
    except Exception:
        pass
    return p


def _same_path(a, b):
    """忽略大小写、正斜杠和 8.3 短路径差异地比较两个路径。"""
    try:
        return (os.path.normcase(os.path.abspath(_long_path(a)))
                == os.path.normcase(os.path.abspath(_long_path(b))))
    except Exception:
        return a == b


def _autostart_exe():
    """自启项真正要拉起的那个 exe（frozen 是自己，源码方式是 pythonw）。"""
    if getattr(sys, "frozen", False):
        return sys.executable
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return pyw if os.path.exists(pyw) else sys.executable


def _autostart_cmd_text():
    """自启 .cmd 的内容。

    多了一行 `if not exist ... exit /b 0`：万一 exe 被挪走或删掉，
    开机时静默跳过，而不是弹一个黑窗报错。
    """
    exe = _ascii_path(_autostart_exe())
    if getattr(sys, "frozen", False):
        target = f'"{exe}"'
    else:
        target = f'"{exe}" "{_ascii_path(os.path.abspath(__file__))}"'
    return ("@echo off\r\n"
            f'if not exist "{exe}" exit /b 0\r\n'
            f'start "" {target} --minimized\r\n')


def _autostart_recorded_paths():
    """读取启动命令中的程序与可选脚本路径。"""
    try:
        with open(AUTOSTART_CMD, "r", encoding="mbcs", errors="replace") as f:
            text = f.read()
    except Exception:
        return None
    for line in text.splitlines():
        match = re.fullmatch(r'start\s+""\s+"([^"]+)"(?:\s+"([^"]+)")?\s+--minimized',
                             line.strip(), re.IGNORECASE)
        if match:
            return match.groups()
    return None


def _autostart_needs_update():
    recorded = _autostart_recorded_paths()
    if recorded is None or not _same_path(recorded[0], _autostart_exe()):
        return True
    script = recorded[1]
    if getattr(sys, "frozen", False):
        return script is not None
    return script is None or not _same_path(script, os.path.abspath(__file__))


def sync_autostart_if_moved():
    """exe 换了位置就静默重写自启项，不用用户手动关再开一次。

    以前自启项里写死 exe 的绝对路径，程序换个目录/换个盘之后就指向了不存在的文件：
    开机时要么弹黑窗、要么干脆不起来，必须手动把「开机自动启动」关掉再打开才会刷新。
    现在每次启动都比对一次，不一致就重写 —— 换位置后只要正常跑一次就自动跟上。
    返回 True 表示这次真的重写了。
    """
    try:
        if not _autostart_needs_update():
            return False
        os.makedirs(STARTUP_DIR, exist_ok=True)
        _write_ascii_file(AUTOSTART_CMD, _autostart_cmd_text())
        return True
    except Exception:
        return False


# ============================================================ 单实例守卫

# 一个进程只能有一份：否则用户"双击 exe"会在托盘里堆出第二个图标，
# 而且管理员模式交棒时新旧两个实例会互相打架。
# 用「本地命名互斥体」而不是 Global\：Global\ 需要 SeCreateGlobalPrivilege，
# 普通用户拿不到，会直接失败；两个实例都在同一个交互会话里，Local\ 足够。
_SINGLE_MUTEX = None            # 句柄必须一直握着，句柄一关就相当于释放了
_SINGLE_MUTEX_NAME = ""         # 记下实际用的名字，--diag 里能看见
_SINGLE_MUTEX_NOTE = T("（尚未尝试）")   # 失败原因。**绝不能静默吞掉** ——
# 「单实例悄悄失效」的表现是"双击后冒出第二个托盘图标"，肉眼很难联想到互斥体，
# 所以这里把出错信息留在全局里，由 --diag 打印出来。


def single_mutex_name():
    """互斥体名。单独抽出来是为了 --diag 能显示它、也方便测试断言。"""
    return "Local\\SwapMonitors_" + (_current_user_sid() or "default")


def _acquire_single_instance():
    """True = 本进程是唯一实例；False = 已经有一个在跑。"""
    global _SINGLE_MUTEX, _SINGLE_MUTEX_NAME, _SINGLE_MUTEX_NOTE
    try:
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        k.CreateMutexW.restype = wintypes.HANDLE
        name = single_mutex_name()
        _SINGLE_MUTEX_NAME = name
        h = k.CreateMutexW(None, False, name)
        err = ctypes.get_last_error()
        if not h:
            _SINGLE_MUTEX_NOTE = T("CreateMutexW 失败，GetLastError={err}", err=err)
            return True          # 互斥体都建不出来（权限/内核对象耗尽）就别挡着程序跑
        _SINGLE_MUTEX = h        # 故意泄漏句柄，进程退出时由系统回收
        _SINGLE_MUTEX_NOTE = (
            T("已创建，last_error={err}", err=err)
            + (T("（该名字已存在 → 不是唯一实例）") if err == 183 else ""))
        return err != 183        # ERROR_ALREADY_EXISTS
    except Exception as e:                                   # noqa: BLE001
        _SINGLE_MUTEX_NOTE = f"{type(e).__name__}: {e}"
        return True


def _release_single_instance():
    """交棒前主动让位：任务拉起的新实例得能拿到互斥体，否则它一启动就自杀。"""
    global _SINGLE_MUTEX
    if _SINGLE_MUTEX:
        try:
            ctypes.WinDLL("kernel32").CloseHandle(_SINGLE_MUTEX)
        except Exception:
            pass
        _SINGLE_MUTEX = None


def _signal_show_existing():
    """叫已经在跑的那一份把界面亮出来。"""
    try:
        os.makedirs(CFG_DIR, exist_ok=True)
        with open(SHOW_FLAG, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
        return True
    except Exception:
        return False


def _consume_show_flag():
    """消费「亮出界面」旗标；返回是否消费到了。"""
    try:
        if os.path.exists(SHOW_FLAG):
            os.remove(SHOW_FLAG)
            return True
    except OSError:
        pass
    return False


def _clear_show_flag():
    try:
        if os.path.exists(SHOW_FLAG):
            os.remove(SHOW_FLAG)
    except OSError:
        pass


# ============================================================ 管理员模式（计划任务）

# 「记住管理员模式」不是靠兼容性标记（那个每次启动都要弹 UAC，开机自启没人点就白搭），
# 而是注册一个「以最高权限运行」的计划任务：由任务计划服务代为启动，全程不弹 UAC。
TASK_NAME = "SwapMonitors-Elevated"


def _esc(s):
    """插进任务 XML 文本之前必须过一遍（见 _task_xml 的说明）。"""
    return saxutils.escape(s or "")


def _supports_admin_task():
    return bool(getattr(sys, "frozen", False))


def _source_admin_hint():
    return T("源码使用通用 Python 解释器，无法记住管理员模式。需要提权时，请点击「以管理员身份重启」并确认 UAC。")


def _task_exe():
    """计划任务要拉起的 exe。frozen 是自己；源码方式用 pythonw。"""
    return _autostart_exe()


def _task_xml():
    """生成任务 XML。

    - LogonTrigger：登录即启动，等价于开机自启（且免 UAC）
    - RunLevel=HighestAvailable：以最高权限运行，这就是「记住管理员模式」
    - 抓当前用户的 SID 作 Principal，任务才允许在该用户会话里跑 GUI

    ⚠️ 凡是插进 XML 文本的值都必须转义（v1.1.7）：exe 路径是完全由用户
    决定的，装在 `C:\\Tools\\R&D\\` 这类目录里时，裸 `&` 会让 XML 直接失效，
    表现出来是「任务建不出来」而报错信息完全指不到真正原因。
    用 `xml.sax.saxutils.escape` 而不是手写替换 —— 它同时处理 & < >，
    并且不会二次转义已经合法的实体。
    """
    exe = _esc(_task_exe())
    sid = _esc(_current_user_sid())
    uri = _esc(TASK_NAME)
    # 描述先算好再拼进 XML：直接写在 f-string 里就得嵌套同类引号
    # （`{_esc(T("…"))}`），那只有 Python 3.12+ 才认，而本程序声明支持 3.10+。
    desc = _esc(T("多屏窗口互换：以管理员权限启动，避免每次弹 UAC。"))
    # 用 --minimized 让自启时静默进托盘；任务触发器不会带上这个参数，
    # 所以写进 Arguments。
    xml = f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>{desc}</Description>
    <URI>\\{uri}</URI>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger>
      <Enabled>true</Enabled>
      <UserId>{sid}</UserId>
    </LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{sid}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>HighestAvailable</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>false</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>7</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{exe}</Command>
      <Arguments>--minimized</Arguments>
    </Exec>
  </Actions>
</Task>
"""
    return xml


def _current_user_sid():
    """取当前用户 SID（形如 S-1-5-21-...），任务 Principal 里要用它。"""
    try:
        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.GetCurrentProcess.restype = wintypes.HANDLE
        k.GetCurrentProcess.argtypes = []
        advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                              ctypes.POINTER(wintypes.HANDLE)]
        advapi32.OpenProcessToken.restype = wintypes.BOOL
        advapi32.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int,
                                                 wintypes.LPVOID, wintypes.DWORD,
                                                 ctypes.POINTER(wintypes.DWORD)]
        advapi32.GetTokenInformation.restype = wintypes.BOOL
        advapi32.ConvertSidToStringSidW.argtypes = [wintypes.LPVOID,
                                                    ctypes.POINTER(wintypes.LPWSTR)]
        advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL
        tok = wintypes.HANDLE()
        if not advapi32.OpenProcessToken(k.GetCurrentProcess(), 0x0008, ctypes.byref(tok)):
            return ""
        try:
            n = wintypes.DWORD()
            advapi32.GetTokenInformation(tok, 1, None, 0, ctypes.byref(n))  # TokenUser
            buf = ctypes.create_string_buffer(n.value)
            if not advapi32.GetTokenInformation(tok, 1, buf, n.value, ctypes.byref(n)):
                return ""
            sid_ptr = ctypes.cast(buf, ctypes.POINTER(wintypes.LPVOID))[0]
            s = wintypes.LPWSTR()
            if not advapi32.ConvertSidToStringSidW(sid_ptr, ctypes.byref(s)):
                return ""
            try:
                return s.value or ""
            finally:
                ctypes.WinDLL("kernel32").LocalFree(s)
        finally:
            k.CloseHandle(tok)
    except Exception:
        return ""


def _schtasks_exe():
    """优先用绝对路径：极少数环境下 PATH 被改过，裸 "schtasks" 会找不到。"""
    p = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                     "System32", "schtasks.exe")
    return p if os.path.exists(p) else "schtasks"


def _decode_console(b):
    """控制台输出解码。

    坑：`schtasks /query /xml` 是把 XML **直接以 UTF-16LE 写 stdout** 的，
    用 mbcs 解出来是一堆带 \\x00 的乱码 —— 于是 "HighestAvailable" 永远搜不到，
    「管理员模式」会被误判为没生效。所以先嗅探 BOM / 大量 NUL 再决定解码方式。
    """
    if not b:
        return ""
    if b[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return b[2:].decode("utf-16-le", errors="replace") if b[:2] == b"\xff\xfe" \
                else b[2:].decode("utf-16-be", errors="replace")
        except Exception:
            pass
    elif len(b) > 8 and b.count(b"\x00") > len(b) // 4:
        try:
            return b.decode("utf-16-le", errors="replace").replace("\ufeff", "")
        except Exception:
            pass
    for enc in ("mbcs", "utf-8", "gbk"):
        try:
            return b.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return b.decode("latin-1", errors="replace")


def _run_schtasks(args):
    """调 schtasks 并回传 (返回码, 输出)。用 CREATE_NO_WINDOW 免得闪黑窗。"""
    if not _supports_admin_task():
        return -1, _source_admin_hint()
    import subprocess
    try:
        p = subprocess.run([_schtasks_exe()] + args, capture_output=True,
                           timeout=30, creationflags=0x08000000)
        return p.returncode, _decode_console((p.stdout or b"") + (p.stderr or b""))
    except Exception as e:
        return -1, str(e)


def _task_xml_text():
    """查任务的 XML 原文；查不到返回空串。"""
    rc, out = _run_schtasks(["/query", "/tn", TASK_NAME, "/xml"])
    return out if rc == 0 else ""


def task_exists():
    rc, _ = _run_schtasks(["/query", "/tn", TASK_NAME])
    return rc == 0


def task_runlevel_is_highest():
    """已存在的任务是不是「最高权限」；查不到就当不是。"""
    return "HighestAvailable" in _task_xml_text()


def _task_command(xml=None):
    """从任务 XML 里取出 <Command> 并**反转义**；没有任务就返回 None。

    `_task_xml()` 写入时用 saxutils.escape 转义过，`schtasks /query /xml`
    查回来的当然还是转义形态。不还原就直接和 `_task_exe()` 比，装在
    `C:\\Tools\\R&D\\` 这种带 `&` 的目录下必然不等 —— 表现是每次启动都
    判定「路径变了」去重建任务（`sync_task_if_moved`），明明什么都没改。
    """
    text = _task_xml_text() if xml is None else xml
    m = re.search(r"<Command>(.*?)</Command>", text, re.S)
    return saxutils.unescape(m.group(1).strip()) if m else None


def task_points_to_current_exe():
    cmd = _task_command()
    return cmd is not None and _same_path(cmd, _task_exe())


def create_elevated_task():
    """创建/更新「最高权限」计划任务。必须已在管理员权限下调用，否则 schtasks 会失败。"""
    if not _supports_admin_task():
        return False, _source_admin_hint()
    import tempfile
    xml = _task_xml()
    fd, path = tempfile.mkstemp(suffix=".xml", prefix="swapmon_task_")
    try:
        # 必须 utf-16（带 BOM）：XML 头里写的是 UTF-16，schtasks 认 BOM 决定编码。
        # 写成 UTF-8 会被 `schtasks /create /xml` 拒掉（中文描述直接变乱码/报错）。
        with os.fdopen(fd, "w", encoding="utf-16") as f:
            f.write(xml)
        rc, out = _run_schtasks(["/create", "/tn", TASK_NAME, "/xml", path, "/f"])
        if rc != 0:
            return False, out
        # 再查一遍，确认系统真的把 RunLevel 落进去了（个别策略会静默忽略）
        if not task_runlevel_is_highest():
            return False, (T("任务已写入，但查回来的不是「最高权限」。\n"
                             "多半是组策略限制了任务权限，或系统任务是别人建的。")
                           + "\n" + out.strip()[-300:])
        return True, out
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def _diag_report():
    """--diag 的输出：把诊断行印出来，方便用户复制回来。

    打包成 --windowed 的 exe 后**没有控制台**（此时 sys.stdout 是 None）；
    但只要是从 cmd/PowerShell 里调用，stdout 就是有效管道，能直接打印。
    所以判据是「有没有可用的 stdout」，而不是「是不是打包过」——
    否则从命令行跑也会弹个窗，脚本里根本没法用。
    """
    txt = verify_elevated_task()
    printed = False
    if sys.stdout is not None:
        try:
            sys.stdout.write(txt + "\n")
            sys.stdout.flush()
            printed = True
        except Exception:
            pass
    if not printed:
        # 双击运行、没有控制台：只能弹窗，否则用户什么都看不到
        try:
            u32.MessageBoxW(None, txt, T("{title} 诊断信息", title=T(APP_TITLE)),
                            MB_ICONINFORMATION | MB_TOPMOST)
        except Exception:
            pass
    return 0


def delete_elevated_task():
    rc, out = _run_schtasks(["/delete", "/tn", TASK_NAME, "/f"])
    return rc == 0, out


def start_elevated_task():
    """立即通过任务拉起一个最高权限实例（不弹 UAC）。返回是否成功。"""
    rc, out = _run_schtasks(["/run", "/tn", TASK_NAME])
    return rc == 0, out


def sync_task_if_moved():
    """exe 换位置后任务里的 Command 就失效了，能改就改。

    更新任务需要管理员权限；没有权限就什么都不做（留给下次以管理员运行时修）。
    """
    try:
        xml = _task_xml_text()
        if not xml:
            return False
        cmd = _task_command(xml)
        if cmd is not None and _same_path(cmd, _task_exe()) and "HighestAvailable" in xml:
            return False                 # 已经是我们要的样子，不用动
        if not is_elevated():
            return False
        ok, _ = create_elevated_task()
        return ok
    except Exception:
        return False


def verify_elevated_task():
    """把「管理员模式」的当前实况拼成一行行文字，便于自检 / 排错。"""
    # 真的抢一次互斥体：这一步能顺手告诉我们「现在是否已经有实例在跑」，
    # 也是排查「双击冒出第二个托盘图标」这类问题的唯一线索。
    try:
        uniq = _acquire_single_instance()
        lock_msg = (T("抢到（当前没有别的实例在运行）") if uniq
                    else T("没抢到（已经有实例在运行）"))
        _release_single_instance()
    except Exception as e:                                   # noqa: BLE001
        lock_msg = T("抢锁异常 {err}", err=f"{type(e).__name__}: {e}")

    lines = []
    try:
        # 每行都是「标签: 值」，所以统一走模板，标签单独成词条。
        # 标签里的冒号也归中文那一侧 —— 英文排版要的是 "Version: 1.1.9"，
        # 拼在模板里就没法只改一边。
        for _label, _val in (
                ("程序版本", APP_VER),
                ("可执行文件", sys.executable),
                ("frozen(打包运行)", bool(getattr(sys, "frozen", False))),
                ("配置文件", CFG_PATH),
                ("当前是否管理员", is_elevated()),
                ("开机自启 .cmd 存在", os.path.exists(AUTOSTART_CMD)),
                ("单实例互斥体名", single_mutex_name()),
                ("单实例本次抢锁", lock_msg),
                ("单实例状态", _SINGLE_MUTEX_NOTE),
                ("用户 SID", _current_user_sid() or T("（取不到！）"))):
            lines.append(T("{label}: {value}", label=T(_label), value=_val))
        cfg = load_cfg()
        if _supports_admin_task():
            for _label, _val in (("计划任务名", TASK_NAME), ("计划任务存在", task_exists()),
                                 ("任务为最高权限", task_runlevel_is_highest()),
                                 ("任务指向当前程序", task_points_to_current_exe()),
                                 ("任务要拉起的程序", _task_exe()),
                                 ("配置 run_as_admin", cfg.get("run_as_admin"))):
                lines.append(T("{label}: {value}", label=T(_label), value=_val))
        else:
            lines.append(_source_admin_hint())
        lines.append(T("{label}: {value}", label=T("配置 autostart"), value=cfg.get("autostart")))
    except Exception as e:                                  # noqa: BLE001
        lines.append(T("诊断过程出错: {err}", err=e))
    return "\n".join(lines)


def _re_ok(pat):
    """这段正则能不能编译（空串算合法，表示「不过滤」）。

    只回答能不能用，不弹框、不改值 —— 输入框的 write trace 每敲一个字符就会
    调一次，任何有副作用的校验都会把正常输入搅坏（见 App._save 的注释）。
    """
    if not pat:
        return True
    try:
        re.compile(pat, re.I)
        return True
    except re.error:
        return False


class App:
    def __init__(self, root):
        self.root = root
        self.cfg = load_cfg()
        # 定语言必须是建界面**之前**的第一件事：标题、卡片、按钮的文字
        # 在建的那一刻就定下来了，晚一步就会先画出一帧旧语言再被覆盖。
        apply_language(self.cfg)
        self.q = queue.Queue()
        self.busy = False
        self.mons = []
        self.wins = []
        self.hk = None
        self._show_registered_hotkey = False
        self.hk_shown = self.cfg["hotkey"].upper()
        self.hk_count = 0          # 热键触发次数，既是有用反馈也方便自检
        self.hidden = False        # 是否已收进托盘
        self.tray_hint_shown = False
        self.tray_ok = False       # Shell_NotifyIcon(NIM_ADD) 是否成功
        self._overflow_hinted = False   # 「图标被收进 ^ 溢出区」是否已提示过
        self._tray_beat = 0        # 托盘心跳计数：定期确认图标还在
        self._tray_reinit_left = 10   # 心跳重挂的次数上限，防止无意义地一直重试
        self._poll_errors = 0      # 界面心跳连续出错次数（只影响日志频率，不影响运行）
        self._hiding = False       # 防止 <Unmap> 递归
        self.perm = {}             # {源屏(1起): 目标屏(1起)} 哪块屏送往哪块屏
        self._perm_n = None        # 上次初始化排列时的屏数，屏数变了要重新校验

        root.title(f"{T(APP_TITLE)} v{APP_VER}")
        root.configure(bg=C_BG)
        self._set_win_icon()
        self._style()

        self._build()
        self.update_perm_label()
        self.root.after(80, self._poll)
        self.refresh()
        # 尺寸校正一定要放在 refresh() 之后：refresh() 会改「共 N 个窗口」那行文字，
        # 行高/换行一变，底部选项的位置就跟着变。顺序反了窗口就矮一截。
        self._fit()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.bind("<Unmap>", self._on_unmap)
        # 自启自愈：配置里开着但 .cmd 丢了、或者记的还是 exe 的老位置，就在这里
        # 静默重写一遍。程序换目录/换盘之后正常跑一次就自动跟上，不用手动关再开。
        if self.cfg.get("autostart"):
            self.root.after(200, self._autostart_selfheal)
        # 管理员模式自愈：补建/更新/清理计划任务，让「记住管理员」真的记住
        if _supports_admin_task() and (self.cfg.get("run_as_admin") or self.cfg.get("_pending_admin_setup")):
            self.root.after(300, self._admin_selfheal)

    def _autostart_selfheal(self):
        try:
            if sync_autostart_if_moved():
                self.set_status(T("开机自启已按新位置更新：{path}",
                                 path=_ascii_path(_autostart_exe())))
        except Exception:
            pass

    # ---------- 外观 ----------
    def _fit(self, recenter=True):
        """按实际内容把窗口调到刚好的大小，并给出最小值。

        为什么要单独抽成方法、还允许重复调用：
          1. 内容高度是**长出来的**。refresh() 会改「共 N 个窗口」那行、start_hotkey()
             会往状态栏写「✓ 已注册…」，这些都会把底部那排选项往下推。在它们之前量
             一次，窗口就会矮一截 —— 实测差 100px 上下，底部的开关直接被裁掉。
          2. 窗口处于 withdraw 状态时几何请求会被忽略（geometry() 形同虚设），
             所以从托盘恢复显示之后必须再校正一次，否则弹出来是个小方块。
        """
        self.root.update_idletasks()
        w = max(980, self.root.winfo_reqwidth() + 4)
        h = self.root.winfo_reqheight() + 4
        self.root.minsize(w, h)
        if recenter:
            self._center(w, h)
        else:                       # 只改尺寸，别把用户挪过的位置又拉回屏幕正中
            self.root.geometry(f"{w}x{h}")
        return w, h

    def _center(self, w, h):
        sw_, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        self.root.geometry(f"{w}x{h}+{(sw_ - w) // 2}+{max(0, (sh - h) // 2 - 20)}")

    def _set_win_icon(self):
        ico = os.path.join(sw_resource_dir(), "app_icon.ico")
        try:
            if os.path.exists(ico):
                self.root.iconbitmap(ico)
        except Exception:
            pass

    def _style(self):
        st = ttk.Style()
        try:
            st.theme_use("clam")
        except Exception:
            pass
        st.configure(".", background=C_BG, foreground=C_TEXT, font=(FONT, 9))
        st.configure("Card.TFrame", background=C_CARD, relief="flat")
        st.configure("TFrame", background=C_BG)
        st.configure("TLabel", background=C_BG, foreground=C_TEXT)
        st.configure("Card.TLabel", background=C_CARD, foreground=C_TEXT)
        st.configure("Dim.TLabel", background=C_CARD, foreground=C_DIM)
        st.configure("Title.TLabel", background=C_BG, foreground=C_TEXT,
                     font=(FONT, 15, "bold"))
        st.configure("Sub.TLabel", background=C_BG, foreground=C_DIM, font=(FONT, 9))
        # 排列提醒条用：正文色太不显眼，纯红又像报错，取个琥珀色
        st.configure("Warn.TLabel", background=C_BG, foreground=C_WARN, font=(FONT, 9))
        st.configure("Sect.TLabel", background=C_BG, foreground=C_DIM,
                     font=(FONT, 9, "bold"))
        st.configure("Accent.TButton", font=(FONT, 11, "bold"), padding=(22, 10),
                     background=C_ACCENT, foreground="#ffffff", borderwidth=0)
        st.map("Accent.TButton", background=[("active", C_ACCENT_D), ("disabled", "#9db9e6")])
        st.configure("TButton", font=(FONT, 9), padding=(12, 6), background="#e8eef8",
                     foreground=C_TEXT, borderwidth=0)
        st.map("TButton", background=[("active", "#d5e2f5")])
        st.configure("TCheckbutton", background=C_BG, foreground=C_TEXT)
        st.map("TCheckbutton", background=[("active", C_BG)])
        try:  # 让勾选状态更清楚（clam 默认那个记号偏难认）
            st.configure("TCheckbutton", indicatorcolor=C_CARD, focuscolor=C_BG,
                         indicatormargin=4)
            st.map("TCheckbutton", indicatorcolor=[("selected", C_ACCENT),
                                                   ("active", "#dbe7fa")])
        except Exception:
            pass
        st.configure("Treeview", background=C_CARD, fieldbackground=C_CARD,
                     foreground=C_TEXT, rowheight=26, borderwidth=0, font=(FONT, 9))
        st.configure("Treeview.Heading", font=(FONT, 9, "bold"),
                     background="#e8eef8", foreground=C_DIM, relief="flat")
        st.map("Treeview", background=[("selected", "#d7e6ff")],
               foreground=[("selected", C_TEXT)])

    # ---------- 布局 ----------
    def _build(self):
        pad = {"padx": 16, "pady": (0, 0)}
        # 顶部标题
        head = ttk.Frame(self.root)
        head.pack(fill="x", padx=18, pady=(16, 10))
        ttk.Label(head, text=T(APP_TITLE), style="Title.TLabel").pack(side="left")
        ttk.Label(head, text=T("  把屏幕上的窗口整体互换，相对布局原样保留"),
                  style="Sub.TLabel").pack(side="left", pady=(6, 0))
        # 权限状态 + 提权按钮（放最显眼的位置）
        self.elev_btn = ttk.Button(head, text=T("以管理员身份重启"), command=self.elevate)
        self.elev_btn.pack(side="right")
        self.perm_lbl = ttk.Label(head, text="", style="Sub.TLabel")
        self.perm_lbl.pack(side="right", padx=(0, 10), pady=(6, 0))

        # 显示器卡片（每块屏一个「送往 →」下拉，屏数不限）
        self.cards = ttk.Frame(self.root)
        self.cards.pack(fill="x", padx=18)
        self.card_widgets = []

        pre = ttk.Frame(self.root)
        pre.pack(fill="x", padx=18, pady=(8, 0))
        ttk.Label(pre, text=T("每块屏的窗口送往："), style="Sub.TLabel").pack(side="left")
        for text, fn in ((T("环形轮转"), self.preset_rotate),
                         (T("两两互换"), self.preset_pair),
                         (T("全部不动"), self.preset_none)):
            ttk.Button(pre, text=text, width=9, command=fn).pack(side="left", padx=(8, 0))
        self.perm_hint = ttk.Label(pre, text="", style="Sub.TLabel")
        self.perm_hint.pack(side="right")

        # 排列提醒条。放**常驻的一行**而不是状态栏：改完排列 60ms 后 refresh() 会把
        # 状态栏刷成"已刷新"，提示只会闪一下，等于没说。空文本时把 label 摘掉，
        # 外层 frame 没有子控件就自然塌成 0 高度，不白占版面。
        self.perm_warn_box = ttk.Frame(self.root)
        self.perm_warn_box.pack(fill="x", padx=18)
        self.perm_warn = ttk.Label(self.perm_warn_box, text="", style="Warn.TLabel")
        self._warn_shown = False

        # 中部：窗口清单
        mid = ttk.Frame(self.root)
        mid.pack(fill="both", expand=True, padx=18, pady=(14, 0))
        bar = ttk.Frame(mid)
        bar.pack(fill="x")
        ttk.Label(bar, text=T("参与互换的窗口"), style="Sect.TLabel").pack(side="left")
        self.count_lbl = ttk.Label(bar, text="", style="Sub.TLabel")
        self.count_lbl.pack(side="left", padx=(8, 0))
        ttk.Button(bar, text=T("刷新"), command=self.refresh).pack(side="right")

        wrap = ttk.Frame(mid, style="Card.TFrame", padding=1)
        wrap.pack(fill="both", expand=True, pady=(8, 0))
        cols = ("mon", "state", "rect", "proc", "title", "to")
        heads = tuple(T(h) for h in ("屏幕", "状态", "位置", "进程", "窗口标题", "互换后"))
        widths = (62, 66, 200, 150, 260, 210)
        self.tree = ttk.Treeview(wrap, columns=cols, show="headings", height=7)
        for c, h, w in zip(cols, heads, widths):
            self.tree.heading(c, text=h)
            self.tree.column(c, width=w, anchor="w", stretch=(c == "title"))
        vs = ttk.Scrollbar(wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vs.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vs.pack(side="right", fill="y")
        self.tree.tag_configure("odd", background="#f8fbff")

        # 底部：设置 + 操作
        bot = ttk.Frame(self.root)
        bot.pack(fill="x", padx=18, pady=(14, 16))

        left = ttk.Frame(bot)
        left.pack(side="left", fill="both", expand=True)

        hk = ttk.Frame(left)
        hk.pack(fill="x")
        ttk.Label(hk, text=T("全局热键"), style="Sect.TLabel").pack(anchor="w")
        row = ttk.Frame(hk)
        row.pack(fill="x", pady=(6, 0))
        self.hk_var = tk.StringVar(value=self.cfg["hotkey"])
        self.hk_entry = ttk.Entry(row, textvariable=self.hk_var, width=20,
                                  font=(FONT, 10), justify="center")
        self.hk_entry.pack(side="left", ipady=3)
        # width=7 而不是 6：英文的 "Record" 刚好 6 个字符，卡在临界上，
        # 字体稍一变化就会被切掉半个字母。多留一格，中文那边只宽 7px。
        ttk.Button(row, text=T("录制"), width=7, command=self.record_hotkey).pack(
            side="left", padx=6)
        ttk.Button(row, text=T("应用"), width=7,
                   command=self.apply_hotkey).pack(side="left")
        self.hk_state = ttk.Label(hk, text=T("正在注册…"), style="Sub.TLabel")
        self.hk_state.pack(anchor="w", pady=(6, 0))

        ex = ttk.Frame(left)
        ex.pack(fill="x", pady=(12, 0))
        ttk.Label(ex, text=T("排除的窗口标题（正则，可留空）"),
                  style="Sect.TLabel").pack(anchor="w")
        self.ex_var = tk.StringVar(value=self.cfg["exclude_title"])
        self.ex_entry = ttk.Entry(ex, textvariable=self.ex_var, font=(FONT, 9))
        self.ex_entry.pack(fill="x", pady=(6, 0), ipady=3)
        # 光标一离开就校验：正则写错必须当场说出来，不能等到下次互换才静默失效
        self.ex_entry.bind("<FocusOut>", lambda _e: self._check_exclude_re())

        opts = ttk.Frame(left)
        opts.pack(fill="x", pady=(12, 0))
        self.skipmin_var = tk.BooleanVar(value=self.cfg["skip_minimized"])
        self.scale_var = tk.BooleanVar(value=self.cfg["scale"])
        self.focus_var = tk.BooleanVar(value=self.cfg["restore_focus"])
        self.notify_var = tk.BooleanVar(value=self.cfg["notify_on_swap"])
        self.auto_var = tk.BooleanVar(value=self.cfg["autostart"])
        for var, text, cmd in (
                (self.skipmin_var, T("跳过最小化窗口"), self._save),
                (self.scale_var, T("分辨率不同的屏之间等比缩放（否则纯平移）"), self._save),
                (self.focus_var, T("互换后把焦点还给原来的窗口"), self._save),
                (self.notify_var, T("互换完成后弹出提示（托盘气泡）"), self._save),
                (self.auto_var, T("开机自动启动（开机后静默待在托盘）"), self.set_autostart)):
            Toggle(opts, text, var, cmd).pack(anchor="w", pady=1)
        if _supports_admin_task():
            self.admin_var = tk.BooleanVar(value=self.cfg["run_as_admin"])
            Toggle(opts, T("记住管理员模式（管理员窗口也能搬，启动不再弹 UAC）"),
                   self.admin_var, self.set_run_as_admin).pack(anchor="w", pady=1)
        else:
            ttk.Label(opts, text=_source_admin_hint(), wraplength=340).pack(anchor="w", pady=1)

        # 语言开关。放在选项这一列而不是窗口右上角：这里的高度是**内容长出来的**，
        # _fit() 会自己量到，不会像菜单栏那样被漏算（菜单栏不计入 reqheight，
        # 见 _fit 的注释）。
        lang_row = ttk.Frame(opts)
        lang_row.pack(fill="x", pady=(10, 1))
        ttk.Label(lang_row, text=T("界面语言"), style="Sect.TLabel").pack(side="left")
        # 「中文」「English」保持各自的母语写法：一个英语用户得能在一屏中文里
        # 一眼认出 English 这几个字母。只有 auto 那项才需要跟着界面语言翻。
        self._lang_choices = (("中文", "zh"), ("English", "en"), (T("跟随系统"), "auto"))
        _want = str(self.cfg.get("lang") or "zh").strip().lower()
        self.lang_var = tk.StringVar(
            value=next((lb for lb, v in self._lang_choices if v == _want),
                       next(lb for lb, v in self._lang_choices if v == current_lang())))
        self.lang_box = ttk.Combobox(lang_row, textvariable=self.lang_var, width=12,
                                     values=[lb for lb, _v in self._lang_choices],
                                     state="readonly")
        self.lang_box.pack(side="left", padx=(8, 0))
        self.lang_box.bind("<<ComboboxSelected>>", self._on_lang_change)

        right = ttk.Frame(bot)
        right.pack(side="right", fill="y", padx=(20, 0))
        ttk.Button(right, text=T("立即互换"), style="Accent.TButton",
                   command=lambda: self.do_swap()).pack(fill="x")
        ttk.Button(right, text=T("预览计划（不改动）"),
                   command=lambda: self.do_swap(dry=True)).pack(fill="x", pady=(8, 0))
        self.redo_btn = ttk.Button(right, text=T("恢复原状（再换一次）"),
                                   command=lambda: self.do_swap())
        self.redo_btn.pack(fill="x", pady=(8, 0))
        ttk.Button(right, text=T("退出"), command=self.quit_app).pack(fill="x", pady=(8, 0))

        self.status = ttk.Label(self.root, text=T("就绪"), style="Sub.TLabel")
        self.status.pack(fill="x", padx=18, pady=(0, 10))

        # 放到最后再挂：_save() 要用到上面所有变量，早挂会有初始化顺序问题
        self.ex_var.trace_add("write", lambda *_: self._save())

    # ---------- 热键 / 托盘 ----------
    def start_hotkey(self):
        if self.hk is None:
            # 挂图标**之前**先把老版本留下的「固定显示」改回收进 ^。顺序不能反：
            # explorer 是在 NIM_ADD 那一刻读这个记录的（详见 reset_tray_promotion）。
            if not self.cfg.get("_tray_unpromote_done"):
                reset_tray_promotion(self.cfg)
                if self.cfg.get("_tray_unpromote_done"):
                    # 只落这一次，下次启动就不会再碰注册表了
                    save_cfg({k: self.cfg[k] for k in DEFAULT_CFG if k in self.cfg})
            self.hk = TrayThread(self.q, icon_path=os.path.join(sw_resource_dir(),
                                                                "app_icon.ico"))
            self.hk.start()
            self.hk.set_hotkey(self.cfg["hotkey"])

    def record_hotkey(self):
        top = tk.Toplevel(self.root)
        top.title(T("录制热键"))
        top.configure(bg=C_BG)
        top.resizable(False, False)
        w, h = 360, 150
        top.geometry(f"{w}x{h}+{self.root.winfo_x() + 260}+{self.root.winfo_y() + 260}")
        top.transient(self.root)
        ttk.Label(top, text=T("请按下想用的组合键"), style="Title.TLabel",
                  font=(FONT, 12, "bold")).pack(pady=(24, 6))
        lb = ttk.Label(top, text=T("（Esc 取消，需含 Ctrl / Alt / Shift）"),
                   style="Sub.TLabel")
        lb.pack()

        modmap = {0x4: MOD_CONTROL, 0x20000: MOD_ALT, 0x1: MOD_SHIFT, 0x40000: MOD_WIN}
        names = {MOD_CONTROL: "ctrl", MOD_ALT: "alt", MOD_SHIFT: "shift", MOD_WIN: "win"}

        def on_key(e):
            mods = 0
            for mask, m in modmap.items():
                if e.state & mask:
                    mods |= m
            if mods == 0:
                lb.configure(text=T("必须按住 Ctrl / Alt / Shift / Win 之一"))
                return
            key = (e.keysym or "").lower()
            if key in ("control_l", "control_r", "alt_l", "alt_r", "shift_l",
                       "shift_r", "super_l", "super_r", "escape"):
                if key == "escape":
                    top.destroy()
                return
            if len(key) == 1:
                vk = ord(key.upper())
            elif key.startswith("f") and key[1:].isdigit():
                vk = VK_F1 + int(key[1:]) - 1
            else:
                lb.configure(text=T("不支持这个键：{key}", key=e.keysym))
                return
            parts = [n for m, n in names.items() if mods & m]
            spec = "+".join(parts + [key if len(key) == 1 else key.upper()])
            self.hk_var.set(spec)
            top.destroy()
            self.apply_hotkey()

        top.bind("<KeyPress>", on_key)
        top.after(60, top.focus_force)
        top.grab_set()

    def apply_hotkey(self):
        self._show_registered_hotkey = False
        spec = self.hk_var.get().strip()
        try:
            parse_hotkey(spec)
        except ValueError as e:
            self.hk_state.configure(text=f"✗ {e}", foreground=C_WARN)
            return
        # 这里**不写配置**：要等托盘线程真的注册成功（hk_ok）再落盘。
        # 以前是先 cfg["hotkey"]=spec + _save() 再注册，注册失败时配置里
        # 记的就是那个根本用不了的组合 —— 下次启动照样失败，用户还找不到原因。
        if self.hk is None:
            self.start_hotkey()
        else:
            self.hk.set_hotkey(spec)
        self.hk_state.configure(text=T("正在注册…"), foreground=C_DIM)

    # ---------- 权限（UAC 提权） ----------
    def update_perm_label(self):
        if is_elevated():
            self.perm_lbl.configure(text=T("权限：管理员 ✓"), foreground=C_OK)
            try:
                self.elev_btn.configure(state="disabled")
            except Exception:
                pass
        elif _supports_admin_task() and self.cfg.get("run_as_admin"):
            self.perm_lbl.configure(
                text=T("权限：普通用户（已设管理员模式，重启后生效）"),
                foreground=C_WARN)
        else:
            self.perm_lbl.configure(text=T("权限：普通用户（管理员窗口搬不动）"),
                                    foreground=C_WARN)

    def elevate(self):
        if is_elevated():
            messagebox.showinfo(APP_TITLE, T("当前已经是管理员权限。"), parent=self.root)
            return
        self._save()
        # 先释放热键再拉起新实例，否则新实例会因热键被自己占着而注册失败
        if self.hk:
            self.hk.stop()
            self.hk = None
            time.sleep(0.25)
        # 把单实例互斥体让出去：提权后的新实例和本进程是两份，不让位它会被守卫挡回去。
        _release_single_instance()
        if relaunch_as_admin():
            self.set_status(T("已请求提权，正在以管理员身份重启…"))
            self.root.after(250, self._exit_now)
        else:
            _acquire_single_instance()   # 提权没成功，互斥体得收回来
            messagebox.showwarning(
                APP_TITLE,
                T("提权没有成功（多数情况是你在 UAC 弹窗上点了「否」）。\n\n"
                  "也可以直接右键程序 →「以管理员身份运行」。"),
                parent=self.root)
            self.start_hotkey()        # 提权失败，把热键注册回来

    def _exit_now(self):
        self._save()
        try:
            self.root.destroy()
        except Exception:
            pass

    # ---------- 自启 ----------
    def set_autostart(self):
        on = self.auto_var.get()
        try:
            if on:
                os.makedirs(STARTUP_DIR, exist_ok=True)
                # 幂等：不管之前是什么内容，一律按当前 exe 的真实位置重写一次
                _write_ascii_file(AUTOSTART_CMD, _autostart_cmd_text())
                self.set_status(T("已设置开机自启：{path}", path=AUTOSTART_CMD))
            else:
                try:
                    os.remove(AUTOSTART_CMD)
                except FileNotFoundError:
                    pass
                self.set_status(T("已取消开机自启"))
        except Exception as e:  # noqa: BLE001
            self.auto_var.set(self.cfg.get("autostart", False))
            error = T("修改开机自启失败：{err}", err=e)
            self.set_status(error)
            messagebox.showwarning(APP_TITLE, error, parent=self.root)
            return
        self._save()

    # ---------- 记住管理员模式 ----------
    def set_run_as_admin(self):
        """勾选/取消「记住管理员模式」。

        开启时要建一个「最高权限」计划任务 —— 这一步本身需要管理员权限，
        所以未提权时就先引导用户以管理员身份重启一次，重启后自动完成创建。
        """
        if not _supports_admin_task():
            return
        on = self.admin_var.get()
        if on:
            if not is_elevated():
                self.admin_var.set(False)
                self._save()
                if self._prompt_elevate_for_admin():
                    return
                return
            ok, out = create_elevated_task()
            if ok:
                self.cfg["run_as_admin"] = True
                self._save()
                # 任务已经在「登录时」自动拉起，旧的 Startup\*.cmd 就成了重复入口，
                # 留着会拉起两个实例（一个普通一个管理员），必须清掉。
                self._remove_startup_cmd()
                self.auto_var.set(False)
                self.cfg["autostart"] = False
                self._save()
                self.set_status(T("已记住管理员模式：开机与双击都将是管理员（不再弹 UAC）"))
                self.update_perm_label()
            else:
                self.admin_var.set(False)
                self._save()
                messagebox.showwarning(
                    APP_TITLE,
                    T("创建「最高权限」计划任务失败。\n\n"
                      "常见原因：当前不是管理员，或系统策略禁止创建任务。\n\n"
                      "系统返回：{out}", out=out.strip()[:300]),
                    parent=self.root)
            return
        if task_exists():
            ok, out = delete_elevated_task()
            if not ok:
                self.admin_var.set(True)
                self.cfg["run_as_admin"] = True
                self._save()
                self.update_perm_label()
                error = T("删除计划任务失败：{out}", out=out.strip()[:200])
                self.set_status(error)
                messagebox.showwarning(APP_TITLE, error, parent=self.root)
                return
        self.cfg["run_as_admin"] = False
        self._save()
        self.update_perm_label()
        self.set_status(T("已关闭管理员模式，下次启动恢复为普通权限"))

    def _remove_startup_cmd(self):
        try:
            if os.path.exists(AUTOSTART_CMD):
                os.remove(AUTOSTART_CMD)
        except Exception:
            pass

    def _prompt_elevate_for_admin(self):
        """未提权时询问是否顺手提权重启以创建任务；返回 True 表示已发起重启。"""
        if not _supports_admin_task():
            return False
        if not messagebox.askyesno(
                APP_TITLE,
                T("「记住管理员模式」需要创建一条「以最高权限运行」的计划任务，"
                  "这一步本身需要管理员权限。\n\n"
                  "现在以管理员身份重启一次来完成设置吗？\n"
                  "（这次会弹一次 UAC，之后启动就再也不弹了）"),
                parent=self.root):
            self.set_status(T("已取消：未开启管理员模式"))
            return False
        # 标记"本次提权是为了落实管理员模式"，提权后的实例凭它自动补建任务。
        # 必须写进 cfg（会被 _save 落盘）—— 提权重启是**新进程**，配置从磁盘读；
        # 写成 self._pending_admin_setup（实例属性）只能活到本进程结束，
        # 新进程读不到，于是「第一次开管理员模式」永远补建不出任务
        # （v1.1.7 及之前就是这样：用户只看到重启了一次，开关还是关的）。
        self.cfg["_pending_admin_setup"] = True
        self._save()
        self.elevate()
        return True

    def _admin_selfheal(self):
        """启动时的管理员模式自愈，四种情况：

        1. 上次发起了「为管理员模式提权重启」，且这次真的拿到了管理员 → 补建任务
        2. 配置开着、任务却不在（被删/换机器）→ 以管理员身份补建
        3. 配置开着、任务在，但 exe 换了位置 → 按新位置更新任务
        4. 配置关了、任务还残留 → 删掉，免得下次登录又冒出个管理员实例

        注意 1 和 2 的区别：**pending 阶段 run_as_admin 还是 False**
        （`set_run_as_admin` 只在任务真的建成之后才把它置 True），
        所以这两件事必须分开判断，否则提权重启回来什么也不会发生。
        """
        if not _supports_admin_task():
            return
        want = bool(self.cfg.get("run_as_admin"))
        pending = bool(self.cfg.get("_pending_admin_setup"))

        if pending:
            # 待办一律就地清掉：不管这次提权成没成，都不能留个"永远待办"。
            self.cfg["_pending_admin_setup"] = False
            self._save()
            if not is_elevated():
                # 用户在 UAC 上点了「否」，或者提权被策略拦了 —— 保持关闭状态
                self.admin_var.set(False)
                self.cfg["run_as_admin"] = False
                self._save()
                self.set_status(T("未取得管理员权限，管理员模式未开启"))
                return
            ok, out = create_elevated_task()
            if ok:
                self.cfg["run_as_admin"] = True
                self.admin_var.set(True)
                # 任务已在「登录时」自动拉起，旧的 Startup\*.cmd 就成了重复入口，
                # 留着会拉起两个实例（一个普通一个管理员），必须清掉。
                self._remove_startup_cmd()
                self.auto_var.set(False)
                self.cfg["autostart"] = False
                self._save()
                self.update_perm_label()
                self.set_status(T("管理员模式已生效：开机与双击都将是管理员（不再弹 UAC）"))
            else:
                self.admin_var.set(False)
                self.cfg["run_as_admin"] = False
                self._save()
                self.set_status(T("管理员模式设置失败（已保持关闭）"))
                messagebox.showwarning(
                    APP_TITLE,
                    T("创建「最高权限」计划任务失败，管理员模式没有开启。\n\n"
                      "常见原因：系统策略禁止创建计划任务，或杀软拦截了 schtasks。\n\n"
                      "系统返回：{out}", out=str(out).strip()[:300]),
                    parent=self.root)
            return

        if want:
            if not task_exists():
                if is_elevated():
                    ok, _ = create_elevated_task()
                    if ok:
                        self._remove_startup_cmd()
                        self.auto_var.set(False)
                        self.cfg["autostart"] = False
                        self._save()
                        self.set_status(T("已重建管理员模式计划任务（之前缺失或已失效）"))
            elif sync_task_if_moved():
                self.set_status(T("计划任务已按程序新位置更新"))
        else:
            if task_exists() and is_elevated():
                delete_elevated_task()

    # ---------- 数据刷新 ----------
    def refresh(self):
        if self.busy:
            # 互换正在进行：这会儿读到的窗口位置本来就在变，刷出来是错的；
            # 更麻烦的是 run_with_args 里的 redirect_stdout 是**进程级**的，
            # 主线程这会儿进去会把 worker 的 JSON 抢到自己缓冲区（见 run_with_args）。
            self.set_status(T("上一次操作还在进行中…"))
            return None
        ns = self._make_args()
        ns.list = True
        data = run_with_args(ns)
        if not data or not data.get("ok"):
            self.set_status(T("读取屏幕/窗口信息失败"))
            return
        self.mons = data.get("monitors", [])
        self.wins = data.get("windows", [])
        self._ensure_perm()          # 屏数变了要重新校验老的映射
        self._sync_cards()
        self.tree.delete(*self.tree.get_children())
        for i, w in enumerate(sorted(self.wins, key=lambda x: (x["monitor"] or 9, x["left"]))):
            # 行 id 用 hwnd：预览时要靠它把 plan 里的每一项对回表格行。
            # 以前拿 (标题, 左边界) 当键，最大化窗口的 plan.from 是 rcNormalPosition、
            # 而表格里显示的是当前 rect，两边永远对不上，「互换后」那一列整片空着。
            self.tree.insert(
                "", "end",
                iid=(str(w["hwnd"]) if w.get("hwnd") is not None else None),
                values=(
                    T("屏{n}", n=w["monitor"]), w["state"],
                    f"{w['left']},{w['top']}  {w['width']}×{w['height']}",
                    w["proc"] or T("（管理员进程）"), w.get("label") or w["title"], ""),
                tags=("odd",) if i % 2 else ())
        self.count_lbl.configure(text=T("共 {count} 个窗口　·　{desc}",
                                        count=len(self.wins), desc=self._map_desc()))
        self.set_status(T("已刷新"))
        return data

    # ---------- 排列编辑器 ----------
    CARD_COLS = 2
    MARKS = "①②③④⑤⑥⑦⑧⑨⑩"

    def _map_desc(self):
        """映射方式说明。按对判断 —— 多屏混排时不同屏对的方式可能不一样。"""
        if not self.perm:
            return T("没有任何屏参与（全部不动）")
        forced = bool(self.scale_var.get())
        n = n_scale = 0
        for s, d in self.perm.items():
            if not (1 <= s <= len(self.mons) and 1 <= d <= len(self.mons)):
                continue
            a, b = self.mons[s - 1], self.mons[d - 1]
            n += 1
            if forced or (a["width"], a["height"]) != (b["width"], b["height"]):
                n_scale += 1
        if not n:
            return T("没有任何屏参与（全部不动）")
        if n_scale == 0:
            return T("{n} 对全为纯平移", n=n)
        if n_scale == n:
            return T("{n} 对全为等比缩放", n=n)
        return T("{n} 对中 {n_scale} 对缩放、{n_rest} 对平移",
                 n=n, n_scale=n_scale, n_rest=n - n_scale)

    def _is_involution(self):
        """排列是不是「自逆」的 —— 即作用两次回到原状（对换就是这样）。

        只有这种情况才可以说「再按一次换回」。三屏轮转 {1:2,2:3,3:1} 要转满 3 次才复位。
        """
        if not self.perm:
            return False
        return all(self.perm.get(d) == s for s, d in self.perm.items())

    def _stack_hint(self, perm):
        """找出「会被叠窗口」的目标屏，返回一句提醒；没有就返回空串。

        perm 是 {源屏: 目标屏}。{1: 2} 这种**部分排列**是合法的：屏1 的窗口搬到
        屏2，而屏2 自己没有去向、它的窗口留在原地 —— 两边就叠在一起了。对一个
        卖点是"布局不乱"的工具，这是语义陷阱，但改语义（自动补成对换）会让
        "只搬一块屏"这种正当需求没法表达，所以只提示、不动 perm。
        """
        n = len(self.mons)
        stuck = sorted({d for d in perm.values()
                        if isinstance(d, int) and 1 <= d <= n and d not in perm})
        if not stuck:
            return ""
        who = T("、").join(T("屏{n}", n=d) for d in stuck)
        return T("⚠ {who} 没有设置去向：它原有的窗口会留在原地，"
                 "与搬过来的窗口叠在一起", who=who)

    def _set_stack_hint(self, text):
        """显示/收起提醒条。用标志位而不是 winfo_ismapped()：窗口还没 map 时
        （启动中、测试里 withdraw 过）ismapped 恒为 0，会反复 pack。"""
        if text:
            self.perm_warn.configure(text=text)
            if not self._warn_shown:
                self.perm_warn.pack(anchor="w")
                self._warn_shown = True
        elif self._warn_shown:
            self.perm_warn.pack_forget()
            self._warn_shown = False

    def _ensure_perm(self):
        if self._perm_n == len(self.mons):
            return
        self._perm_n = len(self.mons)
        self.perm = self._load_perm(len(self.mons))
        self.cfg["permute"] = {str(k): v for k, v in sorted(self.perm.items())}

    def _load_perm(self, n):
        """读配置里的排列；任何一项不合法（屏号越界、目标重复）就整体退回默认。"""
        default = {1: 2, 2: 1} if n >= 2 else {}
        raw = self.cfg.get("permute")
        if not isinstance(raw, dict):
            return dict(default)
        perm = {}
        for k, v in raw.items():
            try:
                s, d = int(k), int(v)
            except (TypeError, ValueError):
                return dict(default)
            if not (1 <= s <= n and 1 <= d <= n) or s == d:
                return dict(default)
            perm[s] = d
        if len(set(perm.values())) != len(perm):     # 多块屏挤到同一块目标屏
            return dict(default)
        return perm

    def _sync_cards(self):
        """按屏数建/更新卡片。屏数变了才重建控件，否则只刷新文字和下拉项。"""
        n = len(self.mons)
        if n != len(self.card_widgets):
            for w in self.cards.winfo_children():
                w.destroy()
            self.card_widgets = []
            cols = min(self.CARD_COLS, max(1, n))
            for i in range(n):
                f = ttk.Frame(self.cards, style="Card.TFrame", padding=12)
                f.grid(row=i // cols, column=i % cols, sticky="nsew",
                       padx=(0 if i % cols == 0 else 10, 0), pady=(0, 8))
                tag = ttk.Label(f, text="—", style="Card.TLabel", font=(FONT, 11, "bold"))
                tag.pack(anchor="w")
                info = ttk.Label(f, text="", style="Dim.TLabel", font=(FONT, 9))
                info.pack(anchor="w", pady=(3, 0))
                r = ttk.Frame(f, style="Card.TFrame")
                r.pack(fill="x", pady=(9, 0))
                ttk.Label(r, text=T("送往"), style="Dim.TLabel").pack(side="left")
                var = tk.StringVar()
                cb = ttk.Combobox(r, textvariable=var, state="readonly", width=10,
                                  font=(FONT, 9))
                cb.pack(side="left", padx=(7, 0), fill="x", expand=True)
                cb.bind("<<ComboboxSelected>>", lambda e, i=i: self._on_perm_change(i))
                self.card_widgets.append({"frame": f, "tag": tag, "info": info,
                                          "var": var, "combo": cb, "nums": []})
            for c in range(cols):
                self.cards.columnconfigure(c, weight=1)

        for i, cw in enumerate(self.card_widgets):
            m = self.mons[i]
            mark = self.MARKS[i] if i < len(self.MARKS) else f"({i + 1})"
            star = T("　★主屏") if m["primary"] else ""
            dev = m["device"].split("\\")[-1]
            dest = self.perm.get(i + 1)
            # 整行当模板：中文用全角空格对开，英文换成普通空格（全角空格在英文
            # 界面里就是「漏翻的痕迹」，⑦ 的审计会把它当中文抓出来）
            cw["tag"].configure(text=T("{mark}　{dev}{star}",
                                       mark=mark, dev=dev, star=star))
            info = T("{w}×{h}　　左 {left}, 上 {top}",
                     w=m["width"], h=m["height"], left=m["left"], top=m["top"])
            cw["info"].configure(
                text=info + (T("　→　送往 {to}", to=T("屏{n}", n=dest)) if dest
                             else T("　→　不动（不参与）")))
            # 下拉的「显示文字」和「屏号」在这里一起定下来，屏号**单独存**在 nums 里。
            # 老代码是从显示文字里抠数字（`v.startswith("屏")` + `int(v[1:])`），
            # 那样显示文字就成了语义的一部分：文案一变（比如界面切成英文，
            # 变成 "Screen 2"），判定为假 → 整段跳过 → 不报错、不写配置，
            # 用户看到的就是「改了下拉没反应」。分开存之后文字随便改。
            opts = [(T(LABEL_NONE), 0)] + [(T("屏{n}", n=j + 1), j + 1)
                                           for j in range(n) if j != i]
            cw["nums"] = [num for _label, num in opts]
            cw["combo"].configure(values=[label for label, _num in opts])
            cw["var"].set(next((lb for lb, num in opts if num == (dest or 0)),
                               T(LABEL_NONE)))

        # 屏号走模板参数（`屏{src}→屏{dst}`），别用 f-string —— 那样每种屏号
        # 组合都会变成一条新词条。顿号同理：英文里该是逗号，它自己也是一条词条。
        self.perm_hint.configure(
            text=T("全部不动：按热键不会有任何窗口被移动") if not self.perm
            else T("、").join(T("屏{src}→屏{dst}", src=s, dst=d)
                             for s, d in sorted(self.perm.items())))
        self._set_stack_hint(self._stack_hint(self.perm))
        # 「恢复原状」只在对换时成立；轮转要说「再转一次」
        self.redo_btn.configure(
            text=T("恢复原状（再换一次）" if self._is_involution() else "再轮转一次"))

    @staticmethod
    def _card_choice(cw):
        """这张卡的下拉框当前选的是几号屏；0 = 不动。

        取值只看「选中第几项」，不看那项写的是什么字：nums 与 values 一一对应，
        current() 给下标。显示文字以后翻译成什么，这里都不受影响。
        """
        k = cw["combo"].current()
        return cw["nums"][k] if 0 <= k < len(cw["nums"]) else 0

    def _on_perm_change(self, idx):
        """用户改了某块屏的去向。同一块目标屏不能被两块源屏选走，撞车就把先来的让开。"""
        just = idx + 1
        chosen = {}
        for i, cw in enumerate(self.card_widgets):
            num = self._card_choice(cw)
            if num:
                chosen[i + 1] = num
        final, note = {}, None
        for s in sorted(chosen, key=lambda k: (k != just, k)):
            d = chosen[s]
            if d == s:               # 送往自己 = 不动。下拉里不会给出这种选项，
                continue             # 但配置可能被手改坏，兜一下免得把自环送给引擎
            owner = next((k for k, v in final.items() if v == d), None)
            if owner is not None:
                note = T("屏{dst} 已被屏{owner} 选为目标，屏{s} 改为不动",
                         dst=d, owner=owner, s=s)
                continue
            final[s] = d
        self.perm = final
        self._set_stack_hint(self._stack_hint(final))   # 立刻反映，不等 60ms 后的重建
        self.cfg["permute"] = {str(k): v for k, v in sorted(final.items())}
        self._save()
        if note:
            self.set_status(note)
        self.root.after(60, self.refresh)     # 等下拉收起再重建，避免自己销毁自己

    def _apply_perm(self, perm, msg):
        n = len(self.mons)
        clean, seen = {}, set()
        for s in sorted(perm):
            d = perm[s]
            if not (1 <= s <= n and 1 <= d <= n) or s == d or d in seen:
                continue
            clean[s] = d
            seen.add(d)
        self.perm = clean
        self.cfg["permute"] = {str(k): v for k, v in sorted(clean.items())}
        self._save()
        self.set_status(msg)
        self.refresh()

    def preset_rotate(self):
        n = len(self.mons)
        if n < 2:
            self.set_status(T("只有一块屏，无法轮转"))
            return
        ring = "→".join([T("屏{n}", n=i + 1) for i in range(n)]
                        + [T("屏{n}", n=1)])
        self._apply_perm({i + 1: (i + 1) % n + 1 for i in range(n)},
                         T("已设为环形轮转：{path}", path=ring))

    def preset_pair(self):
        if len(self.mons) < 2:
            self.set_status(T("只有一块屏，无法互换"))
            return
        self._apply_perm({1: 2, 2: 1}, T("已设为互换最左两块，其余不动"))

    def preset_none(self):
        self._apply_perm({}, T("已设为全部不动"))

    def _make_args(self, dry=False):
        class A:
            pass
        a = A()
        a.list = False
        a.dry_run = dry
        a.monitors = None
        a.rotate = None
        # "" 是合法的排列写法，表示「全部不动」；None 才是「没指定、用默认」
        a.permute = ",".join(f"{s}>{d}" for s, d in sorted(self.perm.items()))
        a.scale = bool(self.scale_var.get())
        a.translate_only = False
        a.exclude_title = self.ex_var.get().strip() or None
        a.only_title = None
        a.only_proc = None
        a.exclude_pid = str(os.getpid())      # 别把本窗口自己换走
        a.skip_minimized = bool(self.skipmin_var.get())
        # 以前这个勾选框只是存进配置、没人读 —— swap_windows 里无条件还原前台窗口，
        # 取消勾选也照样抢焦点。现在真的传给底层了。
        a.restore_focus = bool(self.focus_var.get())
        a.verbose = False
        a.quiet = True
        a.json = True
        a.gui = False
        return a

    # ---------- 执行 ----------
    def do_swap(self, dry=False):
        if self.busy:
            self.set_status(T("上一次操作还在进行中…"))
            return
        self.busy = True
        self.set_status(T("预览中…") if dry else T("正在互换窗口…"))

        def work():
            try:
                data = run_with_args(self._make_args(dry))
            except Exception as e:  # noqa: BLE001
                data = {"ok": False, "errors": [str(e)]}
            self.q.put(("swapped", (data, dry)))

        threading.Thread(target=work, daemon=True).start()

    def _on_swapped(self, data, dry):
        self.busy = False
        data = data or {}
        if not data.get("ok"):
            errs = data.get("errors") or [T("未知错误")]
            self.set_status(T("失败：{err}", err=errs[0]))
            denied = data.get("denied", 0)
            if dry:
                return
            if self.hidden:      # 界面收在托盘时不能用模态框（会弹在看不见的地方）
                if self.hk:
                    self.hk.notify(T("{title}：互换未完成", title=APP_TITLE),
                                   "\n".join(errs[:4]), warning=True)
                return
            if denied:
                if messagebox.askyesno(
                        APP_TITLE,
                        T("有 {denied} 个窗口属于管理员权限运行的程序，"
                          "普通权限搬不动它们。\n\n"
                          "是否以管理员身份重启本程序？\n"
                          "（会弹一次 UAC，界面会关闭后自动重开，热键会重新注册）",
                          denied=denied),
                        parent=self.root):
                    self.elevate()
                return
            messagebox.showwarning(
                APP_TITLE,
                T("部分窗口未能互换：\n\n{errs}", errs="\n".join(errs[:6])),
                parent=self.root)
            return

        if dry:
            plan = data.get("plan", [])
            for item in self.tree.get_children():
                self.tree.set(item, "to", "")
            # 按 hwnd 对齐：表格行 id 就是 hwnd，plan 里也带着同一个值。
            # 以前按 (标题, from.left) 对 —— 最大化窗口的 from 是还原位置，
            # 和表格里显示的当前 rect 根本不是一个数，最常用的状态下整列空白。
            info = {str(p["hwnd"]): p for p in plan if p.get("hwnd") is not None}
            for item in self.tree.get_children():
                p = info.get(item)
                if p:
                    r = p["to"]
                    self.tree.set(item, "to", f"{p['direction']} → {r['left']},{r['top']}")
            self.set_status(
                T("预览完成：{count} 个窗口将被互换（未做任何改动）", count=len(plan))
                if plan else T("没有需要互换的窗口（当前都在同一块屏上？）"))
            return

        moved = data.get("moved", 0)
        self.refresh()          # 注意顺序：refresh 会写状态栏，完成提示要放在它后面
        msg = T("完成：{count} 个窗口已互换", count=moved) + (
            T("（本次没有匹配的窗口）") if not moved else "")
        # 只有「对换」（排列是自逆的，作用两次回到原状）才谈得上「再按一次换回」；
        # 三屏轮转要按满一圈才复位，说「再按一次换回」是错的
        tail = (T("再按一次热键即可换回") if self._is_involution()
                else T("这是多屏轮转，继续按热键会一圈一圈地换下去"))
        self.set_status(T("{msg}　·　{tail}", msg=msg, tail=tail))
        if self.hidden and self.hk and self.notify_var.get():
            self.hk.notify(APP_TITLE, f"{msg}\n{tail}")

    # ---------- 托盘溢出区（Win11）----------
    def _overflow_left(self):
        """「隐藏的图标」面板左边界；拿不到返回 None。用它判断图标是不是被收进去了。"""
        try:
            h = u32.FindWindowW("TopLevelWindowForOverflowXamlIsland", None)
            if not h:
                return None
            r = wintypes.RECT()
            if not u32.GetWindowRect(h, ctypes.byref(r)):
                return None
            return r.left
        except Exception:
            return None

    def _overflow_hint(self, tip):
        """提示用户图标收在 ^ 里、以及想常显该怎么办。返回 True = **确实展示出去了**。

        实测结论（2026-10-11，Win11 + 自动隐藏任务栏）：
          * `IsPromoted=1` 写进 HKCU\\Control Panel\\NotifyIconSettings 后**不会立刻
            生效** —— explorer 在图标创建时读的是自己内存里的缓存，而且在图标被删掉
            时还会把缓存里的状态写回注册表，把我们写的值覆盖掉。
          * 所以别替用户决定图标放哪：v1.1.9 起默认一个字节都不写（见
            reset_tray_promotion 的注释）。这条提示只负责说清「图标去哪了」和
            「想让它常显该怎么做」，不再承诺任何自动效果。
        """
        if self.cfg.get("_overflow_hint_acked"):
            return False
        # ⚠️ 顺序很关键：**先展示成功、再记账**。
        # 反过来的话，只要展示这一步抛异常（v1.1.4 就是这么栽的：messagebox 没导入
        # → NameError），标记已经存盘了，这条「只出现一次」的提示就被永久吞掉，
        # 用户这辈子都看不到。宁可下次再试一遍，也不能丢。
        try:
            if self.hidden:
                # 开机自启、界面收在托盘里：只能发气泡，别弹窗打扰
                if self.hk:
                    self.hk.notify(APP_TITLE, tip, warning=True)
            else:
                messagebox.showinfo(
                    APP_TITLE, tip + "\n\n" + T("（这条提示只出现一次）"),
                    parent=self.root)
        except Exception:                      # noqa: BLE001
            return False                       # 没展示成功 → 不记账，留机会重试
        self.cfg["_overflow_hint_acked"] = True
        self._save()
        return True

    def _maybe_hint_overflow(self, attempt=0):
        """图标虽然注册成功，但 Win11 默认会把它塞进 ^ 溢出区。

        两个坑：
        - `TopLevelWindowForOverflowXamlIsland` 是**懒创建**的，程序刚起来时
          它还不存在，只查一次必然查不到 —— 所以要隔一会儿重试几轮。
        - 开机自启的实例界面是收进托盘的，状态栏文字用户根本看不见 ——
          所以要弹一次说明（隐藏状态下退化成气泡通知）。
        """
        if self._overflow_hinted:
            return
        rect = self.hk.icon_rect() if self.hk else None
        left = self._overflow_left()
        if rect is None or left is None:
            if attempt < 8:
                self.root.after(1500, lambda: self._maybe_hint_overflow(attempt + 1))
            return
        if rect.left < left:
            return                      # 已在可见区（用户自己固定出来的），不用管
        self._overflow_hinted = True
        # 老版本在这里无条件调 promote_icon()，等于把「用户只想让它待在托盘里」的
        # 处境又往反方向推了一把。现在只有配置里明确要了才写。
        if self.hk and self.cfg.get("promote_tray_icon"):
            self.hk.promote_icon()
        self.set_status(T("托盘图标已就绪（收在 ^ 隐藏区里，想常显就拖出来）"))
        # 只有**真的展示出去**了才算提示过。失败（比如弹窗那步抛异常）就留着机会，
        # 等下一次 tray_ok（explorer 重启重挂图标时还会再来一次）再试。
        self._overflow_hinted = self._overflow_hint(T(
                "托盘图标已经注册好了，按 Win11 的习惯收在任务栏的「^ 隐藏的图标」里，"
                "所以在托盘上暂时看不到它 —— 这不是没启动，热键随时可用。\n\n"
                "如果你更希望它一直显示在任务栏上：\n"
                "  1. 点任务栏右下角的  ^\n"
                "  2. 把「多屏窗口互换」拖到任务栏上\n"
                "也可以走设置：个性化 → 任务栏 → 其他系统托盘图标 → 打开「多屏窗口互换」\n\n"
                "拖（或打开）一次就够了，之后 Windows 自己会记住。"))

    # ---------- 事件循环 ----------
    def _poll(self):
        """80ms 一次的界面心跳：消费后台线程的消息、维护托盘图标。

        **任何异常都不许逃出去**，而且重排必须放在 finally —— 两件事缺一不可。
        Tk 的 after 回调抛出后，traceback 只进 stderr（--windowed 的 exe 连
        stderr 都没有），而末尾那句 after() 再也执行不到，心跳就**永久停摆**。
        用户看到的是：热键还响（RegisterHotKey 在 TrayThread 自己的消息循环里，
        不依赖这里），但托盘菜单点不动、状态栏冻住、双击图标叫不出窗口，
        只能重启程序 —— 而且没有任何线索。
        """
        try:
            self._poll_once()
        except Exception:                                    # noqa: BLE001
            try:
                self._on_poll_error()
            except Exception:                                # noqa: BLE001
                pass                    # 连报错都出错就彻底闭嘴，绝不能再抛
        else:
            self._poll_errors = 0       # 这一轮干净跑完，计数归零
        finally:
            # 无条件重排：上面哪一步炸了，心跳都得继续跳
            try:
                self.root.after(80, self._poll)
            except tk.TclError:
                pass                    # 窗口已销毁（退出流程），正常现象

    def _poll_once(self):
        # 第二个实例被单实例守卫挡下时会留下旗标，代表"用户又点了一次图标"，
        # 这里消费掉并把界面亮出来 —— 双击 exe 就等于把已运行的窗口叫到前台。
        if _consume_show_flag():
            self.show_window()
        # 托盘心跳：每 ~20 秒确认一次图标还在。开机自启那一份偶尔会赶上
        # explorer 还没就绪，图标要么没挂上、要么后面被系统悄悄清掉 ——
        # 这里发现「已经注册成功但现在查不到矩形」就重挂一次，用户不用手动重启程序。
        self._tray_beat += 1
        if self._tray_beat >= 250:                  # 250 × 80ms ≈ 20s
            self._tray_beat = 0
            if self.hk and (not self.tray_ok or self.hk.icon_rect() is None):
                if self._tray_reinit_left > 0:
                    self._tray_reinit_left -= 1
                    self.hk.reinit_tray()
        try:
            while True:
                ev, val = self.q.get_nowait()
                if ev == "hotkey":
                    self.hk_count += 1
                    if self._show_registered_hotkey:
                        self._hk_label(ok=True)
                    self.set_status(T("热键触发第 {count} 次，正在互换…", count=self.hk_count))
                    self.do_swap()
                elif ev == "hk_ok":
                    # 只有这里才把热键写进配置：注册成功 = 这个组合真的能用。
                    self._show_registered_hotkey = True
                    self.hk_shown, _spec = val
                    if self.cfg.get("hotkey") != _spec:
                        self.cfg["hotkey"] = _spec
                        self._save()
                    self._hk_label(ok=True)
                    self.set_status(T("热键 {hotkey} 已生效，随时按下即可互换；点 X 会收进托盘",
                                     hotkey=self.hk_shown))
                elif ev == "tray_ok":
                    self.tray_ok = bool(val)
                    if self._show_registered_hotkey:
                        self._hk_label(ok=True)
                    if val:
                        self._tray_reinit_left = 10
                        self._maybe_hint_overflow()
                    elif self._tray_reinit_left:
                        self.set_status(T("托盘图标创建失败（热键仍可用）"))
                    else:
                        self.set_status(T("托盘图标反复挂不上，热键照常可用（可试着重启一下资源管理器）"))
                elif ev == "tray_reinit":
                    # 收到的是 TrayThread 的回传，转成命令让它自己重挂
                    if self.hk:
                        self.hk.reinit_tray()
                elif ev == "hk_fail":
                    self._show_registered_hotkey = False
                    self.hk_state.configure(text=f"✗ {val}", foreground=C_WARN)
                elif ev == "tray_show":
                    self.show_window()
                elif ev == "tray_swap":
                    self.do_swap()
                elif ev == "tray_preview":
                    self.show_window()
                    self.do_swap(dry=True)
                elif ev == "tray_exit":
                    self.quit_app()
                elif ev == "swapped":
                    self._on_swapped(*val)
        except queue.Empty:
            pass

    def _on_poll_error(self):
        """心跳出错：写日志 + 提示一次。

        心跳 80ms 一次，坏掉的话一分钟能刷 750 条 —— 必须限流，否则
        error.log 会被自己冲爆（它有 200KB 上限，会整份清空，前面的线索全丢）。
        所以只记前 3 次和每 500 次，其余只累加计数。
        """
        self._poll_errors += 1
        if self._poll_errors <= 3 or self._poll_errors % 500 == 0:
            sw.log_error(f"界面心跳出错（第 {self._poll_errors} 次）：\n"
                         + traceback.format_exc())
        if self._poll_errors == 1:
            self.set_status(T("界面刷新出了点问题，已记入日志（热键仍可用）"))

    def _hk_label(self, ok=True):
        extra = ""
        if self.hk_count:
            extra += T("　·　已触发 {count} 次", count=self.hk_count)
        extra += T("　·　托盘已就绪") if self.tray_ok else T("　·　托盘未就绪")
        self.hk_state.configure(
            text=T("{mark} 已注册：{hotkey}{extra}", mark="✓" if ok else "✗",
                   hotkey=self.hk_shown, extra=extra),
            foreground=C_OK if ok else C_WARN)

    def set_status(self, text):
        self.status.configure(text=text)

    def _check_exclude_re(self, pat=None):
        """「排除的窗口标题」这段正则当场校验。

        不校验的后果：写错一个括号，程序里 `re.compile` 直接抛 re.error。
        而打包成 --windowed 的 exe 连 stderr 都没有 —— 用户看到的只是
        「窗口列表是空的」或者「排除没生效」，完全指不到真正原因。
        """
        if pat is None:
            pat = self.ex_var.get().strip()
        if not pat:
            return True
        try:
            re.compile(pat, re.I)
        except re.error as e:
            msg = T("「排除的窗口标题」这段正则写错了：\n\n{err}\n\n"
                    "收到的是：{pat}\n\n"
                    "已经保留上一次能用的值，改对之后才会生效。", err=e, pat=pat)
            self.set_status(T("排除标题的正则写错了：{err}", err=e))
            try:
                messagebox.showwarning(APP_TITLE, msg, parent=self.root)
            except Exception:                    # noqa: BLE001
                pass
            return False
        return True

    def _on_lang_change(self, _e=None):
        """用户选了新语言：存进配置，然后明说「要重启才生效」。

        为什么不做热切换：热切换要给每个静态控件登记一份「它的中文原文」，
        再在切的瞬间把它们全部 configure 一遍；已经画出来的状态栏、窗口列表、
        提醒条还得各自处理中间态。相比之下「关掉再点开」的代价小得多，
        而且不会有「一半换了、一半没换」这种最难解释的状态。
        """
        lang = dict(self._lang_choices).get(self.lang_var.get(), "zh")
        if lang == str(self.cfg.get("lang") or "zh").strip().lower():
            return                       # 选了个跟当前配置一样的，什么都不用做
        self.cfg["lang"] = lang
        self._save()
        # 这句提示**故意**不走 T()：它要按「刚选的那个语言」说，而此刻生效的
        # 还是旧语言。走 T() 的话，切成英文时这句反而会是中文。
        self.set_status("Interface language set to English — restart to apply."
                        if lang == "en"
                        else "界面语言已改为中文 —— 重启程序后生效。")

    def _save(self, *_):
        # 这里**绝对不能**弹框、也不能回写输入框。_save 挂在 ex_var 的 write trace
        # 上（每敲一个字符触发一次），一旦在里头弹模态框 + set() 回写，就变成
        # 「打字 → 弹框 → 值被改回去」：连 (Steam|Epic).* 这种正常正则都打不进去，
        # 用户只会看到输入被莫名吞掉。校验只放在 <FocusOut>（见 _check_exclude_re）。
        pat = self.ex_var.get().strip()
        self.cfg.update({
            # hotkey 故意不在这里写：只有「真的注册成功」时才落盘（见 _poll 的
            # hk_ok 分支）。否则用户敲了个用不了的组合，随便点一下开关就把坏值
            # 存进配置了，下次启动又失败一次。
            # 正则写错时保留上一个能用的值：坏值一旦落盘，下次启动
            # 每次互换都会失败，而界面上根本看不出为什么
            "exclude_title": pat if _re_ok(pat) else self.cfg.get("exclude_title", ""),
            "skip_minimized": bool(self.skipmin_var.get()),
            "scale": bool(self.scale_var.get()),
            "restore_focus": bool(self.focus_var.get()),
            "autostart": bool(self.auto_var.get()),
            "notify_on_swap": bool(self.notify_var.get()),
            "permute": {str(k): v for k, v in sorted(self.perm.items())},
        })
        if _supports_admin_task():
            self.cfg["run_as_admin"] = bool(self.admin_var.get())
        # 只落已知的键 —— 顺便把老版本留下的 start_minimized 之类陈旧配置清掉，
        # 否则它会一直躺在那儿让人误以为是有效的设置
        save_cfg({k: self.cfg[k] for k in DEFAULT_CFG if k in self.cfg})

    def on_close(self):
        """点 X：收进托盘（不占任务栏），热键继续有效。"""
        self.hide_to_tray()

    def _on_unmap(self, event):
        """点最小化（—）也收进托盘，而不是缩到任务栏。"""
        if event.widget is not self.root or self._hiding:
            return
        try:
            if self.root.state() == "iconic":
                self._hiding = True
                self.root.after(10, self._minimize_to_tray)
        except Exception:
            pass

    def _minimize_to_tray(self):
        try:
            self.hide_to_tray()
        finally:
            self._hiding = False

    def hide_to_tray(self):
        if self.hidden:
            return
        self._save()
        self.root.withdraw()
        self.hidden = True
        self.set_status(T("已收进托盘"))
        if not self.tray_hint_shown:
            self.tray_hint_shown = True
            if self.hk:
                self.hk.notify(APP_TITLE, T(
                    "已收进托盘，热键仍然有效。\n"
                    "左键点托盘图标显示界面，右键可互换 / 显示 / 退出。"))

    def show_window(self):
        """从托盘恢复主界面。"""
        try:
            self.root.deiconify()
            self.root.state("normal")
            # 隐藏期间 geometry 请求是被忽略的（开机自启那条路就是这样进来的），
            # 所以亮出来之后补一次尺寸校正，免得弹出来是个小方块。
            self._fit(recenter=False)
            self.root.lift()
            self.root.attributes("-topmost", True)
            self.root.after(300, lambda: self.root.attributes("-topmost", False))
            self.root.focus_force()
        except Exception:
            pass
        self.hidden = False

    def quit_app(self):
        self._save()
        if self.hk:
            self.hk.stop()
            time.sleep(0.15)          # 等托盘图标摘掉再退
        try:
            self.root.destroy()
        except Exception:
            pass


# ============================================================ 运行交换（同进程，但走函数调用）

def sw_resource_dir():
    return getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))


# swap() 全局只能有一个在跑。原因不是性能，是正确性：
# contextlib.redirect_stdout 换掉的是**进程级**的 sys.stdout，两个线程同时
# 进来就会互相写对方的缓冲区 —— 用户按下热键互换、顺手点一下「刷新」，
# 两边拿到的都是拼接过的垃圾，json.loads 直接失败，界面报「输出解析失败」，
# 可窗口其实已经动了。swap() 本身只有几十到几百毫秒，串行完全够用。
_SWAP_LOCK = threading.Lock()


def run_with_args(ns):
    """用命名空间直接跑 swap()（argparse 是按 argv 解析的，传对象更省事），回收 JSON。"""
    import contextlib
    import io
    buf = io.StringIO()
    with _SWAP_LOCK:
        with contextlib.redirect_stdout(buf):
            rc = sw.swap(ns)
    text = buf.getvalue().strip()
    try:
        data = json.loads(text.splitlines()[-1]) if text else {}
    except Exception:
        data = {"ok": False, "errors": [T("输出解析失败: {text}", text=text[:200])]}
    data["_rc"] = rc
    return data


# ============================================================ 入口


def _maybe_hand_over_to_admin(startup_min):
    """「记住管理员模式」的启动接管。

    配置里开着 run_as_admin，但当前实例是普通权限（比如用户直接双击了 exe，
    而不是走计划任务），就通过计划任务把真正的工作实例以管理员拉起，然后自己退出。
    这样"双击 exe"和"开机自启"两条路都能稳稳定在管理员模式。

    返回 True 表示已经交棒，调用方应当立刻结束本进程。
    """
    if not _supports_admin_task():
        return False
    cfg = load_cfg()
    if not cfg.get("run_as_admin"):
        return False
    if is_elevated():
        return False                 # 已经是管理员（多半就是任务拉起来的），正常跑
    if not task_exists():
        return False                 # 任务还没建好，先按普通权限跑，等自愈补建
    # 任务的动作固定带 --minimized（开机静默用）。手动双击时得让新实例
    # 知道"这次要显示界面"，所以先把旗标写进配置，交棒后再清掉。
    if not startup_min:
        cfg["_handover_show"] = True
        save_cfg({k: cfg[k] for k in DEFAULT_CFG if k in cfg})
    # 让位给即将被任务拉起的实例：不释放互斥体的话，它一启动就撞上单实例守卫，
    # 会以为"已经有一个在跑"然后自杀，结果谁也起不来。
    _release_single_instance()
    ok, _ = start_elevated_task()
    if not ok:
        cfg["_handover_show"] = False
        save_cfg({k: cfg[k] for k in DEFAULT_CFG if k in cfg})
        if _acquire_single_instance():
            return False
        # 交棒期间另一个实例已接管，当前进程应退出。
        if not startup_min:
            _signal_show_existing()
        return True
    # 给自己一点时间让新实例起来，避免托盘/热键出现空档
    time.sleep(0.6)
    return True


def main():
    # 窗口标题里有 GBK 编不出来的字符时，print 会把程序崩掉 —— 先给控制台打上补丁。
    # （GUI 本身不 print，但 --list/--diag 这些命令行路径会。）
    try:
        sw._harden_console()
    except Exception:
        pass
    # 语言要在任何输出**之前**定下来：--diag 和「带参数 → 透传给引擎」这两条路
    # 都不建 App，只能在这里设。App 里还会再设一次（同一个值，无副作用）。
    apply_language(load_cfg())
    argv = sys.argv[1:]
    if "--diag" in argv:
        return _diag_report()
    # --minimized 只由「开机自启」那个启动项传进来。
    # 手动双击**不带**这个参数，所以一定会看到界面 —— 不会出现「点了没反应、
    # 以为没启动」的情况。用户点 X 之后才收进托盘。
    startup_min = "--minimized" in argv
    argv = [a for a in argv if a != "--minimized"]
    if argv:                       # 带实际参数 → 命令行模式，透传给核心脚本
        return sw.main(argv)

    # 单实例守卫必须放在交棒**之前**：
    # 若「任务拉起的实例」已经在跑，交棒会扑空（任务策略是 IgnoreNew），
    # 结果是双击 exe 什么都不发生。先抢互斥体失败 → 直接把老实例叫到前台。
    if not _acquire_single_instance():
        if not startup_min:
            _signal_show_existing()
        return 0
    _consume_show_flag()           # 清掉可能残留的旧旗标，免得开机时莫名冒出窗口

    # 「记住管理员模式」：非管理员时交棒给计划任务拉起的实例
    if _maybe_hand_over_to_admin(startup_min):
        return 0

    root = tk.Tk()
    # 先藏起来再建界面。
    # 因为 App.__init__ 里为了量高度会调 update_idletasks()，那一下会把窗口映射出来，
    # 于是开机自启时会闪过一个窗口才收进托盘。先 withdraw 就彻底不闪。
    root.withdraw()
    app = App(root)
    app.start_hotkey()
    # 交棒过来的实例：任务动作带的是 --minimized，但这个旗标说明该显示界面
    if _supports_admin_task() and app.cfg.get("_handover_show"):
        app.cfg["_handover_show"] = False
        app._save()
        startup_min = False
    if startup_min:
        app.hidden = True            # 开机自启：静默待在托盘里
        app.tray_hint_shown = True
    else:
        root.deiconify()             # 手动启动：一定把界面亮出来
    # start_hotkey() 会往状态栏写「✓ 已注册…」，内容高度又变了，
    # 所以显示出来之后必须再校正一次尺寸（否则底部选项被裁）。
    app._fit()
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
