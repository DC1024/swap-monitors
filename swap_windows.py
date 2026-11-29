#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
swap_windows.py —— 一键互换两块显示器上的全部窗口，保持贴附好的相对布局不变。

原理：把每块屏上的窗口矩形按「源屏 → 目标屏」做坐标映射（同尺寸=纯平移，
异尺寸=等比缩放），两块屏的窗口集合互为镜像地整体搬家，所以相对布局天然不乱。
最大化/最小化窗口走 window placement，不丢状态。

用法：
    python swap_windows.py --list            # 看显示器编号 + 会被交换的窗口
    python swap_windows.py --dry-run         # 只打印计划，不动窗口
    python swap_windows.py                   # 真换（默认前两块屏，左右顺序）
    python swap_windows.py --monitors 1,2    # 指定互换哪两块屏（编号见 --list）
    python swap_windows.py --scale           # 强制等比缩放（默认：等尺寸自动平移）

依赖：无。仅 Python 标准库 + Win32 API（ctypes）。
注意：任务管理器、部分杀软等窗口默认就跑在「高完整性级别」（管理员权限），
      本程序必须同样以管理员身份运行才搬得动它们（Windows 的 UIPI 限制）。
      v1.1.6 起任务管理器已从默认跳过名单里移除 —— 它只是个普通窗口。
"""

import argparse
import ctypes
import json
import os
import re
import sys
import time
from ctypes import wintypes

# 界面语言。swap_gui 会先 apply_language() 再在**同一个进程**里调 sw.main()/sw.swap()，
# 所以这里拿到的就是 GUI 选定的语言；独立跑 CLI 时没人设过，_ACTIVE 是默认的中文。
from swap_i18n import T

# ---------------------------------------------------------------- Win32 基础

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
try:
    dwmapi = ctypes.WinDLL("dwmapi")
except OSError:
    dwmapi = None


def _set_dpi_awareness():
    """让进程按物理像素取坐标，避免缩放屏上坐标错位。"""
    try:
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):  # PMv2
            return "PMv2"
    except Exception:
        pass
    try:
        shcore = ctypes.WinDLL("shcore")
        if shcore.SetProcessDpiAwareness(2) == 0:  # PER_MONITOR_AWARE
            return "PM"
    except Exception:
        pass
    try:
        user32.SetProcessDPIAware()
        return "system"
    except Exception:
        return "none"


DPI_MODE = _set_dpi_awareness()


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    def as_tuple(self):
        return (self.left, self.top, self.right, self.bottom)

    @property
    def width(self):
        return self.right - self.left

    @property
    def height(self):
        return self.bottom - self.top

    def __repr__(self):
        return f"({self.left},{self.top})-({self.right},{self.bottom})"


class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", RECT),
                ("rcWork", RECT), ("dwFlags", wintypes.DWORD),
                ("szDevice", ctypes.c_wchar * 32)]


class WINDOWPLACEMENT(ctypes.Structure):
    _fields_ = [("length", wintypes.UINT), ("flags", wintypes.UINT),
                ("showCmd", wintypes.UINT), ("ptMinPosition", POINT),
                ("ptMaxPosition", POINT), ("rcNormalPosition", RECT)]


MONITORINFOF_PRIMARY = 0x1
MONITOR_DEFAULTTONEAREST = 0x2

user32.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.c_void_p,
                                       ctypes.c_void_p, wintypes.LPARAM]
user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MONITORINFOEXW)]
user32.GetMonitorInfoW.restype = wintypes.BOOL
user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.MonitorFromWindow.restype = wintypes.HANDLE
user32.MonitorFromPoint.argtypes = [POINT, wintypes.DWORD]
user32.MonitorFromPoint.restype = wintypes.HANDLE

user32.EnumWindows.argtypes = [ctypes.c_void_p, wintypes.LPARAM]
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindow.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.GetWindowPlacement.argtypes = [wintypes.HWND, ctypes.POINTER(WINDOWPLACEMENT)]
user32.SetWindowPlacement.argtypes = [wintypes.HWND, ctypes.POINTER(WINDOWPLACEMENT)]
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongW.restype = ctypes.c_long
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetForegroundWindow.restype = wintypes.HWND
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                                wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

GWL_STYLE, GWL_EXSTYLE = -16, -20
WS_POPUP, WS_VISIBLE, WS_EX_TOOLWINDOW = 0x80000000, 0x10000000, 0x00000080
WS_CAPTION = 0x00C00000          # 有标题栏 = 是"能拖动的正常窗口"的最强信号
# 无标题窗口（Electron 主窗、部分游戏/工具壳）只有够大才当窗口看，
# 免得把输入法候选框、隐形辅助窗这类小尺寸伪窗口也搬走。
UNTITLED_MIN_W, UNTITLED_MIN_H = 160, 120
SW_MAXIMIZE, SW_MINIMIZE = 3, 6   # SW_MINIMIZE 只有 tests/test_selftest.py 在用
SW_HIDE, SW_SHOWNORMAL, SW_SHOWMINIMIZED, SW_SHOWMAXIMIZED = 0, 1, 2, 3
SW_SHOWNOACTIVATE, SW_RESTORE = 4, 9
SWP_NOZORDER, SWP_NOACTIVATE, SWP_NOOWNERZORDER = 0x0004, 0x0010, 0x0200
DWMWA_CLOAKED = 14

# shell / 输入法 / 覆盖层之类的伪窗口，默认不参与交换
# 不该被搬的窗口：桌面壳层、输入体验宿主、DWM。
#
# ⚠️ **任务管理器（Task Manager / 任务管理器）不能在这里**。
# v1.0 首版就把它写进了黑名单，后果是用户开着的任务管理器永远不跟着屏走，
# 而它只是一个再普通不过的窗口：手动拖得动、Win+Shift+←/→ 也搬得动，
# 既不是壳层也不是 DWM。2026-10-20 移除。
DEFAULT_SKIP_TITLE = re.compile(
    r"^(Program Manager|Windows 输入体验|Windows Input Experience|"
    r"Microsoft Text Input Application|Windows Shell Experience Host|"
    r"DWM)$", re.I)
SKIP_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
                "Windows.UI.Core.CoreWindow", "XamlExplorerHostIslandWindow",
                "MultitaskingViewFrame", "ForegroundStaging"}


# ---------------------------------------------------------------- 日志
#
# 为什么要有这个文件：程序里到处是 `except Exception: pass`，而打包成
# --windowed 的 exe 连 stderr 都没有 —— 一旦出问题是**完全没有线索**的。
# 尤其是 EnumWindows 的 ctypes 回调（异常无法向外传播，只能静默丢窗口）。
# 所以宁可在这里记一行，也不要让用户拿着「有些窗口不跟着走」来猜。
LOG_PATH = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"),
                        "SwapMonitors", "error.log")
LOG_MAX = 200_000          # 超过就截断，别让它无限长


def log_error(msg):
    """写一行日志。写不进去也不许把程序带崩（这是兜底，不是主流程）。"""
    try:
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
        try:
            if os.path.getsize(LOG_PATH) > LOG_MAX:
                open(LOG_PATH, "w", encoding="utf-8").close()
        except OSError:
            pass
        with open(LOG_PATH, "a", encoding="utf-8", errors="replace") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {msg}\n")
    except Exception:                            # noqa: BLE001
        pass


def is_cloaked(hwnd):
    """被 DWM 隐藏的窗口（含"其他虚拟桌面"上的窗口）。"""
    if dwmapi is None:
        return False
    val = ctypes.c_int(0)
    try:
        hr = dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), DWMWA_CLOAKED,
                                          ctypes.byref(val), ctypes.sizeof(val))
        return hr == 0 and val.value != 0
    except Exception:
        return False


def proc_name(pid):
    """取进程名；权限不足（管理员进程）时返回 None。"""
    h = kernel32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
    if not h:
        return None
    try:
        n = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(n.value)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
            return buf.value.rsplit("\\", 1)[-1]
        return None
    finally:
        kernel32.CloseHandle(h)


class Monitor:
    __slots__ = ("hmon", "device", "rect", "work", "primary")

    def __init__(self, hmon, mi):
        self.hmon = hmon
        self.device = mi.szDevice
        self.rect = mi.rcMonitor
        self.work = mi.rcWork
        self.primary = bool(mi.dwFlags & MONITORINFOF_PRIMARY)

    @property
    def label(self):
        return T("{device}{star}", device=self.device,
                 star=T(" (主屏)") if self.primary else "")


def enumerate_monitors():
    out = []
    CB = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HANDLE, wintypes.HDC,
                            ctypes.POINTER(RECT), wintypes.LPARAM)

    def cb(hmon, hdc, lprc, lparam):
        mi = MONITORINFOEXW()
        mi.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            out.append(Monitor(hmon, mi))
        return True

    user32.EnumDisplayMonitors(None, None, CB(cb), 0)
    out.sort(key=lambda m: (m.rect.left, m.rect.top))  # 左 → 右
    return out


class Win:
    __slots__ = ("hwnd", "title", "cls", "pid", "proc", "rect", "mon", "place")

    def __init__(self, hwnd, title, cls, pid, proc, rect, mon, place):
        self.hwnd, self.title, self.cls = hwnd, title, cls
        self.pid, self.proc = pid, proc
        self.rect, self.mon, self.place = rect, mon, place

    @property
    def state(self):
        return self.place.showCmd

    @property
    def label(self):
        """显示用名字：标题为空（Electron 主窗）时退回进程名，免得列表里一片空白。"""
        if self.title.strip():
            return self.title
        return T("[无标题] {name}", name=self.proc or self.cls)

    def state_name(self):
        """状态的**显示**名字（会进 JSON 的 "state"，GUI 表格直接显示）。

        只用来显示，别拿它判断状态 —— 判断用 self.state（showCmd 原值）。
        """
        return {SW_SHOWMINIMIZED: T("最小化"), SW_SHOWMAXIMIZED: T("最大化"),
                SW_SHOWNORMAL: T("普通")}.get(self.state, str(self.state))


def _mon_index(hmon, monitors):
    for i, m in enumerate(monitors):
        if m.hmon == hmon:
            return i
    return None


def _title_hits(pat, title):
    """标题是否命中这个正则 —— 排除和只处理两条路径共用同一套判定。

    以前这里两边不一致：排除走 `skip_title.match()`（**只从标题开头**匹配），
    只处理走 `only_title.search()`（任意位置）。于是 --exclude-title Steam 只
    排除「Steam 开头的窗口」，标题叫「打开 Steam 商店」的照样被搬走 —— 而
    README 只好教用户写成 `.*Steam.*` 绕过去。

    现在统一用 search：写 Steam 就是「标题里含 Steam」。默认的
    DEFAULT_SKIP_TITLE 自带 ^...$，锚定语义不受影响（^ 在 search 下仍然指
    字符串开头）。顺手把 strip 也统一了：带前导空格的标题两边判定一致。

    注意这里**不**替调用方判断「标题是否为空」：排除那条路径的 `title and`
    守卫留在原处，行为才和改动前一模一样（比如排除正则写成 `.*` 时，无标题
    窗口不该被一起排掉）。
    """
    return pat.search((title or "").strip()) is not None


def enumerate_windows(monitors, skip_title, only_title=None, only_proc=None,
                      include_minimized=True, exclude_pids=()):
    wins = []
    me = kernel32.GetCurrentProcessId()
    CB = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _cb(hwnd, lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n > 0:
            tbuf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, tbuf, n + 1)
            title = tbuf.value
        else:
            # 标题为空不代表不是窗口：Electron（如 DSH Desktop）主窗常常不设标题。
            # 这类窗口照样要能跟着屏一起搬家，所以不能一律丢掉 —— 改成用
            # 「有标题栏 + 尺寸够大 + 不是工具窗」来判断它是不是一个正常窗口。
            title = ""
        cbuf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cbuf, 256)
        cls = cbuf.value

        if cls in SKIP_CLASSES or (title and _title_hits(skip_title, title)):
            return True
        exstyle = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if exstyle & WS_EX_TOOLWINDOW:
            return True
        if is_cloaked(hwnd):
            return True

        if not title:
            style = user32.GetWindowLongW(hwnd, GWL_STYLE)
            r0 = RECT()
            if not user32.GetWindowRect(hwnd, ctypes.byref(r0)):
                return True
            if not (style & WS_CAPTION):
                return True
            if r0.width < UNTITLED_MIN_W or r0.height < UNTITLED_MIN_H:
                return True

        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == me or pid.value in exclude_pids:
            return True
        pname = proc_name(pid.value)

        if only_title and not _title_hits(only_title, title):
            return True
        if only_proc and not (pname and only_proc.search(pname)):
            return True

        r = RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
            return True
        if not include_minimized and r.left <= -30000:
            return True

        wp = WINDOWPLACEMENT()
        wp.length = ctypes.sizeof(WINDOWPLACEMENT)
        if not user32.GetWindowPlacement(hwnd, ctypes.byref(wp)):
            return True

        hmon = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
        idx = _mon_index(hmon, monitors)
        # 最小化窗口的矩形是 (-32000,-32000)，不能拿它判所属屏 —— 改用"还原位置"的中心点
        if r.left <= -30000 or wp.showCmd == SW_SHOWMINIMIZED:
            hmon = user32.MonitorFromPoint(
                POINT((wp.rcNormalPosition.left + wp.rcNormalPosition.right) // 2,
                      (wp.rcNormalPosition.top + wp.rcNormalPosition.bottom) // 2),
                MONITOR_DEFAULTTONEAREST)
            idx = _mon_index(hmon, monitors)
        if idx is None:
            hmon = user32.MonitorFromPoint(
                POINT((r.left + r.right) // 2, (r.top + r.bottom) // 2),
                MONITOR_DEFAULTTONEAREST)
            idx = _mon_index(hmon, monitors)

        wins.append(Win(hwnd, title, cls, pid.value, pname, r, idx, wp))
        return True

    def cb(hwnd, lparam):
        """ctypes 回调外壳：里面**任何**异常都不能让它跑出去。

        原因：ctypes 回调抛出的异常无法向上传播，Python 只能在 stderr 打一行
        然后继续；而打包成 `--windowed` 的 exe 根本没有 stderr。于是「某个窗口
        的属性读不出来」这种小问题会表现成「枚举静默地少掉一部分窗口」——
        用户看到的是「有些窗口不跟着走」，我们却连一行线索都拿不到。
        所以：记下来，然后**照常返回 True 继续枚举**，绝不截断整份列表。
        """
        try:
            return _cb(hwnd, lparam)
        except Exception as e:                  # noqa: BLE001
            log_error(f"枚举窗口 0x{hwnd if isinstance(hwnd, int) else 0:X} 时出错："
                      f"{type(e).__name__}: {e}")
            return True

    user32.EnumWindows(CB(cb), 0)
    return wins


def map_rect(r, src, dst, mode="auto"):
    """把矩形从 src 屏映射到 dst 屏。"""
    sw, sh = src.rect.width or 1, src.rect.height or 1
    dw, dh = dst.rect.width or 1, dst.rect.height or 1
    if mode == "translate" or (mode == "auto" and (sw, sh) == (dw, dh)):
        dx, dy = dst.rect.left - src.rect.left, dst.rect.top - src.rect.top
        return RECT(r.left + dx, r.top + dy, r.right + dx, r.bottom + dy)
    sx, sy = dw / sw, dh / sh
    return RECT(round(dst.rect.left + (r.left - src.rect.left) * sx),
                round(dst.rect.top + (r.top - src.rect.top) * sy),
                round(dst.rect.left + (r.right - src.rect.left) * sx),
                round(dst.rect.top + (r.bottom - src.rect.top) * sy))


def clamp_into(r, area):
    """整块塞进目标工作区（异尺寸时才需要）。"""
    w, h = min(r.width, area.width), min(r.height, area.height)
    left = max(area.left, min(r.left, area.right - w))
    top = max(area.top, min(r.top, area.bottom - h))
    return RECT(left, top, left + w, top + h)


def fully_outside(r, area):
    """矩形是否与目标屏**完全不相交**（这种窗口用户会以为丢了，必须救回来）。"""
    return (r.right <= area.left or r.left >= area.right
            or r.bottom <= area.top or r.top >= area.bottom)


def pair_mode(src, dst, mode="auto"):
    """按 (源, 目标) 这一对决定映射方式。

    不能全局用一个开关：四块屏混排时，屏1→屏2 可能要缩放，而屏1→屏3 恰好同尺寸
    只需平移。多屏下「按对判断」才是对的。
    """
    if mode in ("scale", "translate"):
        return mode
    return ("translate" if (src.rect.width, src.rect.height)
            == (dst.rect.width, dst.rect.height) else "scale")


def parse_permute(spec, n):
    """解析 '1>2,2>3,3>1' → {0: 1, 1: 2, 2: 0}（内部索引用 0 起）。

    规则：编号 1 起、源的编号不得重复、目标的编号也不得重复（否则多个屏的窗口会
    挤到同一块屏上）。空串是合法的，表示「都不动」。非法就抛 ValueError。
    """
    perm = {}
    for part in re.split(r"[,\s]+", (spec or "").strip()):
        if not part:
            continue
        m = re.match(r"^(\d+)\s*>\s*(\d+)$", part)
        if not m:
            raise ValueError(T("看不懂这一段：{part}（应形如 1>2）", part=repr(part)))
        s, d = int(m.group(1)) - 1, int(m.group(2)) - 1
        if not (0 <= s < n and 0 <= d < n):
            raise ValueError(T("屏号 {src}>{dst} 超出范围（本机有 {n} 块屏）",
                               src=s + 1, dst=d + 1, n=n))
        if s == d:
            raise ValueError(T("屏{n} 不能送往自己", n=s + 1))
        if s in perm:
            raise ValueError(T("屏{n} 指定了两次", n=s + 1))
        perm[s] = d
    dsts = list(perm.values())
    if len(set(dsts)) != len(dsts):
        dup = [d + 1 for d in dsts if dsts.count(d) > 1]
        raise ValueError(T("屏{n} 被多块屏同时选为目标，会挤在一起",
                           n=sorted(set(dup))[0]))
    return perm


def rotate_perm(order):
    """[0,1,2] → {0:1, 1:2, 2:0}，即「窗口沿这个顺序往前推一格」。"""
    return {order[i]: order[(i + 1) % len(order)] for i in range(len(order))}


def perm_to_spec(perm):
    """{0:1, 1:0} → '1>2,2>1'。"""
    return ",".join(f"{s + 1}>{d + 1}" for s, d in sorted(perm.items()))


def _center_in(r, area):
    cx, cy = (r.left + r.right) // 2, (r.top + r.bottom) // 2
    return area.left <= cx < area.right and area.top <= cy < area.bottom


# move_window 的**失败原因**，和给人看的 note 分开。
#
# 为什么非分开不可：swap() 原来用 `"拒绝访问" in note` 判断「是不是权限不够」，
# 再拿这个计数决定要不要提示用户「以管理员身份重启」。note 是要显示给用户的，
# 界面一切成英文它就不是那四个字了 —— 而 `in` 判断**不会报错**，只会恒为假：
# 用户照样看到「部分窗口未能互换」，但再也看不到「要不要用管理员重开」那一步，
# 等于把一个功能悄悄关掉。这和 B1 的下拉框是同一类错：拿显示文字当语义用。
#
# 所以判定改走 why（机器可读、永不翻译），note 只负责好看。
WHY_DENIED = "denied"          # err=5：UIPI 拒绝，对方权限更高
WHY_PLACEMENT = "placement"    # 读/写 window placement 失败
WHY_SETPOS = "setpos"          # SetWindowPos 其他失败
WHY_NOCHANGE = "nochange"      # 调用成功但位置没动（窗口自己拒绝了）
WHY_MAXIMIZED = "maximized"    # 最大化窗口没能落到目标屏


def move_window_detail(win, target, dst):
    """按窗口状态安全落位，返回 (ok, note, why)。

    note 是**给人看的**（要过 T()，会被翻译）；why 是给代码判断的
    （见上面 WHY_* 那一组，永不翻译）。调用方要判断失败原因就读 why，
    别去 note 里找字 —— 那句话哪天改个说法，判断就静默失效了。
    """
    hwnd, state = win.hwnd, win.state
    flags = SWP_NOZORDER | SWP_NOACTIVATE | SWP_NOOWNERZORDER

    if state == SW_SHOWMINIMIZED:
        wp = WINDOWPLACEMENT()
        wp.length = ctypes.sizeof(WINDOWPLACEMENT)
        if not user32.GetWindowPlacement(hwnd, ctypes.byref(wp)):
            return False, T("读 placement 失败"), WHY_PLACEMENT
        wp.rcNormalPosition = target
        wp.showCmd = SW_SHOWMINIMIZED  # 保持最小化，只改"将来还原到哪"
        ok = bool(user32.SetWindowPlacement(hwnd, ctypes.byref(wp)))
        return ok, T("已更新还原位置"), (None if ok else WHY_PLACEMENT)

    if state == SW_SHOWMAXIMIZED:
        # 1) 就地取消最大化（用 SHOWNOACTIVATE 避免抢焦点）
        # 2) 把"还原位置"挪到目标屏
        # 3) 在新屏重新最大化
        # 直接给最大化窗口改 placement 在 Windows 上经常不生效，必须走这条序列
        wp = WINDOWPLACEMENT()
        wp.length = ctypes.sizeof(WINDOWPLACEMENT)
        user32.GetWindowPlacement(hwnd, ctypes.byref(wp))
        wp.showCmd = SW_SHOWNOACTIVATE
        user32.SetWindowPlacement(hwnd, ctypes.byref(wp))
        user32.SetWindowPos(hwnd, None, target.left, target.top,
                            target.width, target.height, flags)
        user32.ShowWindow(hwnd, SW_MAXIMIZE)
        cur = RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(cur))
        if not _center_in(cur, dst.rect):
            # 少数程序第一次不认账，再来一遍
            user32.ShowWindow(hwnd, SW_RESTORE)
            user32.SetWindowPos(hwnd, None, target.left, target.top,
                                target.width, target.height, flags)
            user32.ShowWindow(hwnd, SW_MAXIMIZE)
            user32.GetWindowRect(hwnd, ctypes.byref(cur))
            if _center_in(cur, dst.rect):
                return True, T("最大化窗口（重试后成功）"), None
            return False, T("最大化窗口未能移动: {rect}", rect=str(cur)), WHY_MAXIMIZED
        return True, T("最大化窗口"), None

    before = RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(before))
    ctypes.set_last_error(0)
    ok = bool(user32.SetWindowPos(hwnd, None, target.left, target.top,
                                 target.width, target.height, flags))
    err = ctypes.get_last_error()
    after = RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(after))
    if not ok:
        # UIPI：低完整性进程不能动高完整性进程的窗口，系统一律返回
        # ERROR_ACCESS_DENIED(5)。这是唯一能确诊「权限不够」的信号 ——
        # 别再拿「读不到进程名」当判据，同样权限时进程名照样读得到，
        # 但窗口仍然可能被拒绝（比如对方的窗口被保护）。
        if err == 5:
            return False, T("拒绝访问（err=5）：对方进程权限更高，"
                            "勾选「记住管理员模式」后重试"), WHY_DENIED
        return False, T("SetWindowPos 失败 err={err}", err=err), WHY_SETPOS
    if (after.left, after.top) == (before.left, before.top) \
            and (before.left, before.top) != (target.left, target.top):
        return False, T("位置未发生变化（窗口自己拒绝了这次移动）"), WHY_NOCHANGE
    return True, "", None


def move_window(win, target, dst):
    """按窗口状态安全落位，返回 (ok, note)。

    注意这里**不收 verbose**：逐条打印由 swap() 自己按 args.verbose 决定，
    参数传进来也没人用（以前确实有一个，是死的）。

    这只是 move_window_detail 的薄壳，保留二元组返回值 —— 判断失败原因请直接
    调 move_window_detail 拿 why，别拿 note 做字符串匹配。
    """
    ok, note, _why = move_window_detail(win, target, dst)
    return ok, note


def swap(args):
    monitors = enumerate_monitors()
    if len(monitors) < 2:
        print(T("只检测到 1 块显示器，无法互换。"), file=sys.stderr)
        return 1

    n = len(monitors)

    def bad(msg):
        print(msg, file=sys.stderr)
        return 1

    # ---- 先把「哪块屏 → 哪块屏」的排列解析出来 ----
    # perm 的键是源屏（0 起），值=目标屏。两块屏时它就是一次互换。
    try:
        if getattr(args, "permute", None) is not None:
            perm = parse_permute(args.permute, n)         # "" 合法 = 都不动
        elif getattr(args, "rotate", None) is not None:
            spec = args.rotate
            if spec in ("*", ""):
                order = list(range(n))
            else:
                raw = [x for x in re.split(r"[,\s]+", spec) if x.strip()]
                try:
                    order = [int(x) - 1 for x in raw]
                except ValueError:
                    return bad(T("--rotate 的屏号必须是数字：{spec}", spec=repr(spec)))
                if any(not (0 <= i < n) for i in order):
                    return bad(T("--rotate 的屏号超出范围（本机有 {n} 块屏）", n=n))
                if len(set(order)) != len(order):
                    return bad(T("--rotate 的屏号有重复"))
            if len(order) < 2:
                return bad(T("--rotate 至少需要两块屏"))
            perm = rotate_perm(order)
        elif args.monitors:
            raw = [x for x in re.split(r"[,\s]+", args.monitors) if x.strip()]
            try:
                idx = [int(x) - 1 for x in raw]
            except ValueError:
                return bad(T("--monitors 的屏号必须是数字：{spec}",
                             spec=repr(args.monitors)))
            if len(idx) != 2 or any(not (0 <= i < n) for i in idx) or idx[0] == idx[1]:
                return bad(T("--monitors 应为两块不同的屏，例如 --monitors 1,2"))
            perm = {idx[0]: idx[1], idx[1]: idx[0]}
        else:
            perm = {0: 1, 1: 0}       # 不带参数：沿用老行为，互换最左两块
    except ValueError as e:
        return bad(str(e))

    # 用户给的正则：编译失败必须给一句人话。
    # 直接 re.compile 的话，一个 `(` 就会抛未捕获的 re.error 把程序崩掉 ——
    # 而其他参数写错都有干干净净的提示，这里不该是例外。
    def user_re(pat, what):
        try:
            return re.compile(pat, re.I)
        except re.error as e:
            raise ValueError(T("{what} 的正则写错了：{err}（收到的是 {pat}）",
                               what=what, err=e, pat=repr(pat)))

    try:
        skip = DEFAULT_SKIP_TITLE
        if args.exclude_title:
            skip = re.compile(
                f"({DEFAULT_SKIP_TITLE.pattern})|"
                f"({user_re(args.exclude_title, '--exclude-title').pattern})", re.I)
        only_title = (user_re(args.only_title, "--only-title")
                      if args.only_title else None)
        only_proc = (user_re(args.only_proc, "--only-proc")
                     if args.only_proc else None)
    except ValueError as e:
        return bad(str(e))
    excl_pids = {int(x) for x in re.split(r"[,\s]+", args.exclude_pid or "") if x.strip().isdigit()}

    wins = enumerate_windows(monitors, skip, only_title, only_proc,
                             not args.skip_minimized, excl_pids)

    jmode = getattr(args, "json", False)

    def say(*a, **kw):
        if not jmode:
            print(*a, **kw)

    def rect_json(r):
        return {"left": r.left, "top": r.top, "right": r.right, "bottom": r.bottom,
                "width": r.width, "height": r.height}

    def mon_json(i, m):
        return {"index": i + 1, "device": m.device, "primary": m.primary,
                **rect_json(m.rect)}

    if args.list:
        if jmode:
            print(json.dumps({
                "ok": True, "dpi_mode": DPI_MODE,
                "monitors": [mon_json(i, m) for i, m in enumerate(monitors)],
                "mapping": [{"from": s + 1, "to": d + 1} for s, d in sorted(perm.items())],
                # swap_pair 是旧字段，两块屏时仍给出，老脚本不至于断
                "swap_pair": sorted(s + 1 for s in perm) if len(perm) == 2 else [],
                "windows": [{
                    # hwnd 是窗口的稳定身份。GUI 的「预览计划」要拿它把 plan 里的
                    # 每一项对回表格行 —— 以前用 (标题, 左边界) 当键，最大化窗口的
                    # from 是 rcNormalPosition、表格里显示的是当前 rect，两边永远对不上。
                    "hwnd": int(w.hwnd),
                    "monitor": (w.mon + 1) if w.mon is not None else None,
                    "state": w.state_name(), "state_code": w.state,
                    "title": w.title, "label": w.label,
                    "proc": w.proc, "pid": w.pid, **rect_json(w.rect),
                } for w in sorted(wins, key=lambda w: (w.mon if w.mon is not None else 9,
                                                       w.rect.left))],
            }, ensure_ascii=True))
            return 0
        print(T("DPI 感知模式: {mode}", mode=DPI_MODE) + "\n")
        print(T("=== 显示器 ==="))
        for i, m in enumerate(monitors):
            mark = T("  <== 送往 屏{n}", n=perm[i] + 1) if i in perm else ""
            print(f"  [{i + 1}] {m.label}  "
                  + T("区域 {rect}  {w}x{h}{mark}", rect=m.rect.as_tuple(),
                      w=m.rect.width, h=m.rect.height, mark=mark))
        print("\n" + T("=== 会被互换的窗口（{n} 个）===", n=len(wins)))
        for w in sorted(wins, key=lambda w: (w.mon if w.mon is not None else 9, w.rect.left)):
            tag = T("屏{n}", n=w.mon + 1) if w.mon is not None else T("屏?")
            print(f"  {tag} {w.state_name():<4s} {w.rect!s:<28s} "
                  f"{(w.proc or T('管理员进程?')):<22s} {w.label[:48]!r}")
        return 0

    mode = "scale" if args.scale else ("translate" if args.translate_only else "auto")

    # 先把**全部**目标位置算完再统一落地。多屏轮转必须这样：否则屏1 的窗口搬到屏2 后，
    # 处理屏2 时会被当成屏2 的窗口再搬一次，级联堆到同一块屏上。
    plan = []
    for w in wins:
        if w.mon is None or w.mon not in perm:
            continue                     # 没被指定去向的屏：一个窗口都不动
        si, di = w.mon, perm[w.mon]
        src, dst = monitors[si], monitors[di]
        # 最大化/最小化窗口用"还原位置"参与映射，状态才不会丢
        base = (w.place.rcNormalPosition
                if w.state in (SW_SHOWMINIMIZED, SW_SHOWMAXIMIZED) else w.rect)
        pm = pair_mode(src, dst, mode)   # 按对判断，不是全局一个开关
        target = map_rect(base, src, dst, pm)
        if pm == "scale":
            target = clamp_into(target, dst.work)
        elif fully_outside(target, dst.rect):
            # 尺寸不同的屏之间被强制纯平移时可能整块跑出去；救回来，
            # 否则用户会以为窗口丢了。（部分出界的不动，保持"布局原样"的语义）
            target = clamp_into(target, dst.work)
        plan.append({"w": w, "si": si, "di": di, "src": src, "dst": dst,
                     "base": base, "to": target, "pm": pm})

    pair_modes = {f"{s + 1}→{d + 1}": pair_mode(monitors[s], monitors[d], mode)
                  for s, d in sorted(perm.items())}
    n_scale = sum(1 for v in pair_modes.values() if v == "scale")
    overall = ("scale" if pair_modes and n_scale == len(pair_modes)
               else "translate" if n_scale == 0 else "mixed")

    payload = {
        "ok": True, "dry_run": bool(args.dry_run), "mode": overall,
        "modes": pair_modes,             # 每一对用什么方式，GUI 直接拿来显示
        "monitors": [mon_json(i, m) for i, m in enumerate(monitors)],
        "mapping": [{"from": s + 1, "to": d + 1} for s, d in sorted(perm.items())],
        # swap_pair 是旧字段，两块屏时仍给出，老脚本不至于断
        "swap_pair": sorted(s + 1 for s in perm) if len(perm) == 2 else [],
        "plan": [{
            # 与 windows[].hwnd 同一个值，GUI 靠它把「互换后」这一列对回表格行
            "hwnd": int(p["w"].hwnd),
            "title": p["w"].title, "proc": p["w"].proc, "pid": p["w"].pid,
            "state": p["w"].state_name(), "state_code": p["w"].state, "mode": p["pm"],
            "from_monitor": p["si"] + 1, "to_monitor": p["di"] + 1,
            "direction": T("屏{src}→屏{dst}", src=p["si"] + 1, dst=p["di"] + 1),
            "from": rect_json(p["base"]), "to": rect_json(p["to"]),
        } for p in plan],
        "moved": 0, "failed": 0, "errors": [],
    }

    if not plan:
        say(T("没有需要互换的窗口。"))
        payload["note"] = T("没有需要互换的窗口")
        if jmode:
            print(json.dumps(payload, ensure_ascii=True))
        return 0

    say(T("映射：{pairs}", pairs=T("、").join(
        T("屏{src}→屏{dst}（{mode}）", src=s + 1, dst=d + 1,
          mode=T("等比缩放") if pair_modes[f"{s + 1}→{d + 1}"] == "scale"
          else T("纯平移"))
        for s, d in sorted(perm.items()))))
    say("")
    for p in plan:
        say(f"  [{T('屏{src}→屏{dst}', src=p['si'] + 1, dst=p['di'] + 1)}] "
            f"{p['w'].label[:44]!r} "
            f"{p['w'].state_name()} {p['base']!s} → {p['to']!s}")

    if args.dry_run:
        say("\n" + T("[dry-run] 共 {n} 个窗口，未做任何改动。", n=len(plan)))
        if jmode:
            print(json.dumps(payload, ensure_ascii=True))
        return 0

    # 互换过程会短暂改变前台窗口，结束后还原。
    # GUI 里「互换后把焦点还给原来的窗口」取消勾选时整段跳过（fg 置 0，下面的
    # `if fg` 自然不成立）。getattr 默认 True 是为了让不带这个字段的老命令行不变。
    fg = user32.GetForegroundWindow() if getattr(args, "restore_focus", True) else 0
    ok_n = warn = denied = 0
    for p in plan:
        w, target, dst = p["w"], p["to"], p["dst"]
        ok, note, why = move_window_detail(w, target, dst)
        if not ok:
            warn += 1
            msg = f"{w.label[:40]!r} {note}"
            payload["errors"].append(msg)
            # 判「权限不够」只认 why：note 是给人看的、会跟着界面语言变，
            # 拿它做 `in` 匹配的话，界面一切英文这个计数就恒为 0 了
            # （不报错、也不再有「要不要以管理员重启」那一步）。
            if why == WHY_DENIED or w.proc is None:
                denied += 1
            say(f"  ! {T('失败')}: {msg}")
        else:
            ok_n += 1
            if args.verbose:
                say(f"  ✓ {w.label[:40]!r} → {target!s} {note}")
    if fg and user32.IsWindow(fg) and user32.GetForegroundWindow() != fg:
        try:
            user32.SetForegroundWindow(fg)
        except Exception:
            pass

    payload["moved"], payload["failed"] = ok_n, warn
    payload["denied"] = denied          # 因权限（管理员进程）失败的个数
    payload["ok"] = warn == 0
    if jmode:
        print(json.dumps(payload, ensure_ascii=True))
    elif warn:
        print("\n" + T("完成：{ok}/{total} 个窗口已互换，{bad} 个失败。",
                       ok=ok_n, total=len(plan), bad=warn))
    else:
        print("\n" + T("完成：{ok}/{total} 个窗口已互换。",
                       ok=ok_n, total=len(plan)))
    return 0 if warn == 0 else 2


def _harden_console():
    """让 print 永远别把程序搞崩，也别把中文输出成 `?????`。

    踩过的坑（2026-10-11 实测，v1.1.3 的 exe 就是这么崩的）：
    打包成 --windowed 的 exe 从 cmd 里跑时，`sys.stdout` 的编码是 **GBK(cp936)**。
    窗口标题里只要有 GBK 编不出来的字符 —— 比如 Edge 标签页标题里的零宽空格
    U+200B（`"Microsoft\\u200b Edge"`）—— `print` 就抛 UnicodeEncodeError 直接退出，
    用户看到的是「exe 一闪而过 / 挂住不动」，而我们看到的是
    `File "swap_windows.py", line 544, in swap`。

    `errors="replace"` 解决崩溃：编不出来的字符退化成 `?`，绝不崩。机器可读的
    `--json` 另外用 `ensure_ascii=True` 输出纯 ASCII，从根上免疫编码问题。

    ⚠️ 但**只加 errors="replace" 不够**，这是 v1.1.9 之前一直没发现的一处：
    输出被重定向到文件/管道时，Python 用的是**系统 ANSI 代码页**
    （英文系统 = cp1252），那个编码里根本没有汉字 —— 于是整份中文输出全变成
    `?????`，一句都读不出来。界面切成英文时更明显：译文是英文、编码是 cp1252，
    看着没问题，可只要还有一句中文（比如窗口标题），它就成了一串问号。

    所以这里做两件事，顺序不能反：
      1. 先确保编码是 UTF-8（控制台已经能显示中文时不动它，免得改坏中文控制台）；
      2. 再加 errors="replace" 兜底，保证任何情况下都不抛异常。
    """
    for s in (sys.stdout, sys.stderr):
        try:
            if s is None or not hasattr(s, "reconfigure"):
                continue
            enc = (getattr(s, "encoding", "") or "").lower().replace("-", "")
            # 只有「不是 UTF-8 且编不了中文」时才改。中文控制台（gbk/cp936）
            # 能显示汉字，改它反而可能让用户看到乱码，所以放过。
            if enc not in ("utf8", "utf8sig", "gbk", "cp936", "gb18030", "cp54936"):
                s.reconfigure(encoding="utf-8", errors="replace")
            else:
                s.reconfigure(errors="replace")
        except Exception:
            pass


def main(argv=None):
    _harden_console()
    p = argparse.ArgumentParser(
        description=T("互换两块显示器上的全部窗口，保持相对布局。"))
    p.add_argument("--list", action="store_true",
                   help=T("列出显示器与待交换窗口"))
    p.add_argument("--dry-run", action="store_true", help=T("只打印计划"))
    p.add_argument("--monitors", help=T("要互换的两块屏编号，如 1,2（见 --list）"))
    p.add_argument("--rotate", nargs="?", const="*", default=None,
                   metavar="1,2,3",
                   help=T("环形轮转：窗口沿这个顺序往前推一格，如 --rotate 1,2,3 "
                          "表示 1→2→3→1；不带值则按全部屏的左右顺序轮转"))
    p.add_argument("--permute", metavar="1>2,2>3,3>1",
                   help=T("自定义排列：逐条写「源屏>目标屏」，编号见 --list"))
    p.add_argument("--scale", action="store_true",
                   help=T("不同分辨率时按比例缩放"))
    p.add_argument("--translate-only", action="store_true", help=T("强制纯平移"))
    p.add_argument("--exclude-title",
                   help=T("额外排除的窗口标题正则（标题里含匹配片段就排除，如 Steam）"))
    p.add_argument("--only-title",
                   help=T("只处理标题里含匹配片段的窗口（测试用）"))
    p.add_argument("--only-proc", help=T("只处理进程名匹配的窗口"))
    p.add_argument("--exclude-pid",
                   help=T("排除这些进程（逗号分隔），如 GUI 自己"))
    p.add_argument("--skip-minimized", action="store_true",
                   help=T("不处理最小化窗口"))
    # store_false 的默认值就是 True：不写这个参数时行为和以前完全一样
    p.add_argument("--no-restore-focus", dest="restore_focus", action="store_false",
                   help=T("互换后不把原来的前台窗口切回来"))
    p.add_argument("-v", "--verbose", action="store_true", help=T("逐个打印结果"))
    p.add_argument("-q", "--quiet", action="store_true", help=T("静默模式"))
    p.add_argument("--json", action="store_true",
                   help=T("以 JSON 输出（给 GUI 用）"))
    p.add_argument("--gui", action="store_true",
                   help=T("静默运行，仅出错时弹窗提示（给热键快捷方式用）"))
    args = p.parse_args(argv)
    if args.scale and args.translate_only:
        print(T("--scale 与 --translate-only 不能同时用。"), file=sys.stderr)
        return 1
    rc = swap(args)
    if args.gui and rc != 0:
        try:
            user32.MessageBoxW(
                None,
                T("屏幕互换未完全成功（返回码 {rc}）。\n"
                  "部分窗口可能属于管理员权限进程，\n"
                  "请改用管理员身份运行，或先关闭这些窗口。", rc=rc),
                T("屏幕互换"), 0x30)  # MB_ICONWARNING
        except Exception:
            pass
    return rc


if __name__ == "__main__":
    sys.exit(main())
