#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
桌面整理 —— Windows 任务栏后端

Windows 版**只提供系统原生的「自动隐藏」**，不提供任务栏透明。

为什么不提供透明（这段留着，免得以后又有人去踩）：

Win11 的任务栏（build 22000 起）由 explorer 进程内的 XAML 视觉树绘制，背景和
图标在同一个视觉树里，进程外改不动。以下方案全部实测无效（Win11 10.0.26200 /
25H2，取样任务栏 2560x60 物理像素，均亮度 / 标准差 / 图标对比度三指标都不动）：
  - SetWindowCompositionAttribute：AccentState 0~5 × 各种 GradientColor，零变化
  - DwmSetWindowAttribute(DWMWA_SYSTEMBACKDROP_TYPE = 2 / 3 / 4)：HRESULT=0 但无变化
  - 注册表 TaskbarAcrylicOpacity：重启 explorer 后依然无变化
  - 隐藏 XAML 子窗口 DesktopWindowContentBridge：整条变纯色，图标一起消失
  - 色键透明（WS_EX_LAYERED + LWA_COLORKEY）：无变化，DComp 内容不走重定向表面
  - WS_EX_LAYERED + SetLayeredWindowAttributes 整窗 alpha：确实能透，但图标和
    文字等比变淡，55% 以下基本看不清 —— 那不是「背景透明」，是整条任务栏变淡

唯一接近的做法是往 explorer 注入 DLL、直接改 XAML 元素的画刷（第三方任务栏美化
工具走这条路）。它需要无签名 DLL、依赖 explorer 内部结构、杀软会拦，而且在
25H2 上无法稳定复现。1.0.2 起从 Windows 版移除这条功能线，只保留自动隐藏；
麒麟版走 gsettings，不受影响。

自动隐藏是系统原生能力：整条让位给壁纸，图标零损失，可逆，实测立即生效。
"""

import ctypes
import sys
from ctypes import wintypes

IS_WINDOWS = sys.platform.startswith("win")

# -- 自动隐藏 ---------------------------------------------------------------
ABM_GETSTATE = 4
ABM_SETSTATE = 10
ABS_AUTOHIDE = 0x1
ABS_ALWAYSONTOP = 0x2


class APPBARDATA(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND),
                ("uCallbackMessage", wintypes.UINT), ("uEdge", wintypes.UINT),
                ("rc", wintypes.RECT), ("lParam", wintypes.LPARAM)]


if IS_WINDOWS:
    _user32 = ctypes.windll.user32
    _user32.FindWindowW.restype = wintypes.HWND
    _user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]


def _taskbars():
    """主任务栏 + 所有副屏任务栏的窗口句柄。"""
    if not IS_WINDOWS:
        return []
    out = []
    hwnd = _user32.FindWindowW("Shell_TrayWnd", None)
    if hwnd:
        out.append(hwnd)

    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _cb(h, _l):
        buf = ctypes.create_unicode_buffer(64)
        _user32.GetClassNameW(h, buf, 64)
        if buf.value == "Shell_SecondaryTrayWnd":
            found.append(h)
        return True

    try:
        _user32.EnumWindows(_cb, 0)
    except Exception:
        pass
    return out + found


def _appbar(state=None):
    """state 为 None 时只读取当前状态，否则下发 ABM_SETSTATE。"""
    bar = _taskbars()
    if not bar:
        return None
    abd = APPBARDATA()
    abd.cbSize = ctypes.sizeof(APPBARDATA)
    abd.hWnd = bar[0]
    shell32 = ctypes.windll.shell32
    shell32.SHAppBarMessage.restype = ctypes.c_size_t
    shell32.SHAppBarMessage.argtypes = [wintypes.DWORD, ctypes.POINTER(APPBARDATA)]
    if state is None:
        return int(shell32.SHAppBarMessage(ABM_GETSTATE, ctypes.byref(abd)))
    abd.lParam = state
    shell32.SHAppBarMessage(ABM_SETSTATE, ctypes.byref(abd))
    return int(abd.lParam)


class PanelWin(object):
    """接口与 panel_core.PanelCore 保持一致，UI 层无感知换后端。

    Windows 侧只有「自动隐藏 / 常驻」两态。透明度相关的接口（alpha / 玻璃 /
    磨砂档位）不实现 —— 界面在 Windows 上也不会去调它们，见 ui_main 的平台分支。
    """

    MODE_NORMAL = "normal"
    MODE_AUTOHIDE = "autohide"

    def __init__(self, cfg):
        self.cfg = cfg

    # -- 能力 ---------------------------------------------------------------
    def available(self):
        return IS_WINDOWS

    def supports_blur_level(self):
        return False          # Windows 只有系统统一的一档磨砂，没有三级可调

    def supports_autohide(self):
        return bool(IS_WINDOWS and _taskbars())

    def info(self):
        hwnds = _taskbars()
        auto = self.get_autohide() if hwnds else False
        return {
            "平台": "Windows",
            "任务栏窗口": "%d 个" % len(hwnds) if hwnds else "未找到",
            "形态": "自动隐藏" if auto else "常驻",
            "自动隐藏": "已开启" if auto else "未生效",
        }

    # -- 形态 ---------------------------------------------------------------
    def taskbar_mode(self):
        """老配置里可能留着 inject / fade（1.0.2 之前的透明档位），一律当常驻。"""
        v = str(self.cfg["general"].get("taskbar_mode") or "").strip().lower()
        return self.MODE_AUTOHIDE if v == self.MODE_AUTOHIDE else self.MODE_NORMAL

    def get_autohide(self):
        state = _appbar(None)
        return bool(state is not None and (state & ABS_AUTOHIDE))

    def set_autohide(self, on):
        """开关任务栏自动隐藏。即时生效，写回系统设置本身（重启后保留）。"""
        if not IS_WINDOWS:
            return False
        cur = _appbar(None)
        base = cur if cur is not None else (ABS_AUTOHIDE | ABS_ALWAYSONTOP)
        if on:
            state = base | ABS_AUTOHIDE
        else:
            # 关掉时连同 always-on-top 一起复位，回到系统默认的常驻顶栏
            state = (base & ~ABS_AUTOHIDE) | ABS_ALWAYSONTOP
        _appbar(state)
        return self.get_autohide() == bool(on)

    def set_taskbar_mode(self, mode):
        mode = self.MODE_AUTOHIDE if mode == self.MODE_AUTOHIDE else self.MODE_NORMAL
        self.cfg["general"]["taskbar_mode"] = mode
        self.set_autohide(mode == self.MODE_AUTOHIDE)
        return mode

    def keep_alive(self):
        """explorer 重启、或用户在系统设置里手动关掉时，补一次自动隐藏。

        只在自动隐藏模式下动手：常驻是系统默认状态，不需要盯着。
        """
        if not IS_WINDOWS or self.taskbar_mode() != self.MODE_AUTOHIDE:
            return
        try:
            if not self.get_autohide():
                self.set_autohide(True)
        except Exception:
            pass

    # -- 兼容接口 -----------------------------------------------------------
    # 主程序启动时会无条件走一遍"把外观按配置贴上去"，Windows 侧没有可贴的东西，
    # 这里给空实现，保证调用点不用逐个判断平台。
    def probe_write(self):
        return True

    def apply_glass(self):
        return True, ""

    def pin_popups(self):
        return

    def restore(self):
        """退出时不动系统设置。

        自动隐藏是用户自己选的一项系统设置（写回系统本身、重启后保留），
        退出程序不该把它改回常驻。透明相关的东西已经不存在了，无需还原。
        """
        return True
