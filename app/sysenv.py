#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
桌面整理 —— 平台层

同一套逻辑在两个系统上跑，差异全部收在这里：
  桌面目录    麒麟 xdg-user-dir      Windows User Shell Folders（会跟着 OneDrive 重定向走）
  配置目录     ~/.config/...         %APPDATA%\\DesktopOrganizer
  自启         autostart/*.desktop   HKCU\\...\\Run 注册表项
  隐藏判定     . 开头                FILE_ATTRIBUTE_HIDDEN / SYSTEM 属性
  启动文件     xdg-open / Gio        os.startfile
  系统图标     此电脑/回收站/主目录   同左，但藏着的方式是 HideDesktopIcons 注册表

注意：Windows 分支的代码在麒麟上无法实测，所有调用都做了异常兜底，
失败时返回"不支持"而不是崩溃。详见 README 的验证情况。
"""

import os
import subprocess
import sys

IS_WINDOWS = sys.platform.startswith("win")
IS_LINUX = sys.platform.startswith("linux")

APP_ID = "DesktopOrganizer"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
HIDE_ICONS_KEY = (r"Software\Microsoft\Windows\CurrentVersion\Explorer"
                  r"\HideDesktopIcons\NewStartPanel")

# Windows 桌面系统图标的 CLSID
CLSID_COMPUTER = "{20D04FE0-3AEA-1069-A2D8-08002B30309D}"
CLSID_TRASH = "{645FF040-5081-101B-9F08-00AA002F954E}"
CLSID_USER = "{59031A47-3F72-44A7-89C5-5595FE6B30EE}"

FILE_ATTRIBUTE_HIDDEN = 0x2
FILE_ATTRIBUTE_SYSTEM = 0x4
FILE_ATTRIBUTE_REPARSE_POINT = 0x400

# 桌面上的「抽屉入口」名字。和归档目录同名，用户一眼能对上，
# 但它是个目录联接（junction），不是把抽屉整个搬到桌面。
SHELF_LINK_NAME = "桌面抽屉"


# --------------------------------------------------------------------------- #
# 系统设置原值台账
# --------------------------------------------------------------------------- #
# 实现在 atomicio（它反过来要 import 本模块，所以这里只能在函数内延迟导入）
def remember_system(kind, values):
    import atomicio
    return atomicio.remember_system(kind, values)


def recall_system(kind):
    import atomicio
    return atomicio.recall_system(kind)


def forget_system(kind):
    import atomicio
    return atomicio.forget_system(kind)


# --------------------------------------------------------------------------- #
# 目录
# --------------------------------------------------------------------------- #
def desktop_dir():
    """系统认定的桌面目录。环境变量 ORGANIZER_DESKTOP 可覆盖（测试用）。"""
    override = os.environ.get("ORGANIZER_DESKTOP") or os.environ.get("DESK_SHELF_DESKTOP")
    if override:
        return override

    if IS_WINDOWS:
        p = _win_desktop_from_registry()
        if p and os.path.isdir(p):
            return p
        for cand in (os.path.join(os.path.expanduser("~"), "Desktop"),
                     os.path.join(os.path.expanduser("~"), "OneDrive", "Desktop"),
                     os.path.join(os.path.expanduser("~"), "桌面")):
            if os.path.isdir(cand):
                return cand
        return os.path.join(os.path.expanduser("~"), "Desktop")

    # 麒麟 / 其他 Linux
    try:
        out = subprocess.run(["xdg-user-dir", "DESKTOP"], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, universal_newlines=True,
                             timeout=5).stdout.strip()
        if out and os.path.isdir(out):
            return out
    except (OSError, subprocess.SubprocessError):
        pass
    for name in ("桌面", "Desktop"):
        p = os.path.join(os.path.expanduser("~"), name)
        if os.path.isdir(p):
            return p
    return os.path.join(os.path.expanduser("~"), "桌面")


def _win_desktop_from_registry():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer"
                            r"\User Shell Folders") as k:
            val, _ = winreg.QueryValueEx(k, "Desktop")
        return os.path.expandvars(val)
    except Exception:
        return ""


def public_desktop_dir():
    """Windows 公共桌面（C:\\Users\\Public\\Desktop）；其它平台返回空串。"""
    if not IS_WINDOWS:
        return ""
    base = os.environ.get("PUBLIC")
    if not base:
        # 未设 PUBLIC 时按 <用户目录的父目录>\\Public 推：C:\\Users\\Admin → C:\\Users\\Public
        base = os.path.join(os.path.dirname(os.path.expanduser("~")), "Public")
    return os.path.join(base, "Desktop")


def desktop_dirs(include_public=False, primary=None):
    """所有要在桌面上整理的位置。

    primary 给了就用它当"用户桌面"（测试/自定义桌面走这条），
    没给就交给 desktop_dir() 现算。

    Windows 把「当前用户桌面」和「公共桌面」合并显示成一个桌面：
    各软件装在公共桌面（C:\\Users\\Public\\Desktop）的快捷方式，用户看得见，
    只扫用户桌面就会漏掉。但公共桌面是**系统级目录**：
      * 搬走会影响本机其它账号（他们桌面上的图标一起消失）
      * 写回权限不一定还在（ACL 允许"删自己可见的条目"未必允许"再写回去"）
      * 软件升级/重装往往会把快捷方式重新生成
    所以默认不纳入，只有用户在设置里显式打开 include_public 才扫。
    麒麟/Linux 只有一个桌面目录，永远返回单元素列表。
    """
    base = primary or desktop_dir()
    out = [base]
    if include_public:
        pub = public_desktop_dir()
        if (pub and os.path.isdir(pub) and
                os.path.normcase(os.path.abspath(pub)) !=
                os.path.normcase(os.path.abspath(base))):
            out.append(pub)
    return out


def dir_writable(path):
    """真的往目录里写一个临时文件试试（os.access 在 Windows 上不可靠）。

    用来在搬文件**之前**确认撤得回来：搬出去只需要读 + 删源目录条目，
    搬回来则需要写权限。公共桌面这类 ACL 特殊的目录正好会卡在后半段，
    所以宁可先探一次，也不要让用户拿到一个"搬得进去、搬不回来"的整理结果。
    """
    if not os.path.isdir(path):
        return False
    probe = None
    try:
        import tempfile
        fd, probe = tempfile.mkstemp(prefix=".do-probe-", dir=path)
        os.close(fd)
        return True
    except OSError:
        return False
    finally:
        if probe:
            try:
                os.remove(probe)
            except OSError:
                pass


def config_dir():
    if IS_WINDOWS:
        base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), "AppData",
                                                         "Roaming")
        return os.path.join(base, "DesktopOrganizer")
    return os.path.join(os.path.expanduser("~"), ".config", "desktop-organizer")


def shelf_dirname():
    """归档目录名。Windows 上不用点开头（隐藏靠属性），但保持一致更好认。"""
    return ".桌面抽屉"


# --------------------------------------------------------------------------- #
# 隐藏判定
# --------------------------------------------------------------------------- #
def is_hidden(path):
    """点开头 / Windows 隐藏或系统属性。"""
    name = os.path.basename(path)
    if name.startswith("."):
        return True
    if IS_WINDOWS:
        return _win_attrs_hidden(path)
    return False


def _win_attrs_hidden(path):
    try:
        import ctypes
        attrs = ctypes.windll.kernel32.GetFileAttributesW(str(path))
        if attrs == -1:
            return False
        return bool(attrs & (FILE_ATTRIBUTE_HIDDEN | FILE_ATTRIBUTE_SYSTEM))
    except Exception:
        return False


def set_hidden(path, hidden=True):
    """把归档根目录设成隐藏，免得在资源管理器里碍眼。"""
    if not IS_WINDOWS:
        return False
    try:
        import ctypes
        cur = ctypes.windll.kernel32.GetFileAttributesW(str(path))
        if cur == -1:
            return False
        new = (cur | FILE_ATTRIBUTE_HIDDEN) if hidden else (cur & ~FILE_ATTRIBUTE_HIDDEN)
        return bool(ctypes.windll.kernel32.SetFileAttributesW(str(path), new))
    except Exception:
        return False


# --------------------------------------------------------------------------- #
# 桌面入口（目录联接 / 符号链接）
# --------------------------------------------------------------------------- #
# 归档目录是隐藏的（点开头 + 隐藏属性），第三方程序的「打开 / 上传」对话框
# 只列桌面路径下真实存在的条目，所以那里永远是空的。解决办法是在桌面放一个
# **目录联接**指向归档目录：
#   - 快捷方式（.lnk）不行——那类对话框只把它当文件，双击才用默认程序打开；
#   - junction 在文件系统层等于目录本身，任何程序都当普通文件夹浏览；
#   - junction 不需要管理员权限（符号链接要开发者模式或提权）。
# 代价是桌面多一个图标，其余不变；抽屉本身照旧隐藏。

def is_reparse_point(path):
    """是不是 Windows 重解析点（junction / symlink / 云盘占位文件）。

    os.path.islink() 对 junction 一律返回 False，只能看属性位。
    """
    if not IS_WINDOWS:
        return False
    try:
        import ctypes
        attrs = ctypes.windll.kernel32.GetFileAttributesW(str(path))
        if attrs == -1:
            return False
        return bool(attrs & FILE_ATTRIBUTE_REPARSE_POINT)
    except Exception:
        return False


def is_link_dir(path):
    """目录形式的链接：符号链接，或 Windows 目录联接。"""
    try:
        if not os.path.isdir(path):
            return False
    except OSError:
        return False
    return os.path.islink(path) or is_reparse_point(path)


def _link_target_ok(link, target):
    """已有条目是不是就指向 target（junction 也能解出真实路径）。"""
    try:
        return os.path.normcase(os.path.realpath(str(link))) == \
            os.path.normcase(os.path.realpath(str(target)))
    except OSError:
        return False


def make_dir_link(link, target):
    """在 link 位置建一个指向 target 的目录联接，返回 (成功, 说明)。"""
    # mklink 会把参数里以 / 开头的部分当开关（"无效开关 - xxx"），
    # 所以先把路径规整成纯反斜杠的绝对路径，别让用户环境里的正斜杠漏进来
    link, target = os.path.abspath(str(link)), os.path.abspath(str(target))
    if not os.path.isdir(target):
        return False, "目标目录不存在：%s" % target
    if os.path.lexists(link):
        if is_link_dir(link) and _link_target_ok(link, target):
            return True, "已存在"
        # 同名但不是我们要的联接：绝不覆盖，报错让人自己处理
        return False, "同名条目已存在，不是本程序的联接：%s" % link
    try:
        parent = os.path.dirname(link)
        if parent:
            os.makedirs(parent, exist_ok=True)
        if IS_WINDOWS:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            r = subprocess.run(["cmd", "/c", "mklink", "/J", link, target],
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               creationflags=flags)
            if r.returncode == 0 and is_reparse_point(link):
                return True, "已创建"
            out = (r.stdout or b"").decode("mbcs", "replace").strip()
            return False, "建联接失败：%s" % (out or "退出码 %d" % r.returncode)
        os.symlink(target, link, target_is_directory=True)
        return True, "已创建"
    except Exception as e:
        return False, "建联接失败：%s" % e


def remove_dir_link(link):
    """只摘掉联接本身，绝不碰它指向的内容，返回 (成功, 说明)。"""
    link = str(link)
    if not os.path.lexists(link):
        return True, "本来就没有"
    try:
        if os.path.islink(link):        # 麒麟的符号链接；Windows 的符号链接也走这里
            os.unlink(link)
            return True, "已移除"
        if is_reparse_point(link):
            # junction 用 rmdir 摘链接点：目标目录原样保留，不是删内容
            os.rmdir(link)
            return True, "已移除"
    except OSError as e:
        return False, "移除失败：%s" % e
    return False, "不是联接，拒绝删除：%s" % link


def shelf_link_path(desktop):
    return os.path.join(desktop, SHELF_LINK_NAME)


def shelf_link_state(desktop, root):
    """桌面入口的现状：missing / ok / broken / foreign。

    broken = 联接还在但目标没了（抽屉被搬走或删掉），要重建。
    foreign = 同名的是真目录/文件，不是联接——绝不能动。
    """
    link = shelf_link_path(desktop)
    if not os.path.lexists(link):
        return "missing"
    if not is_link_dir(link):
        return "foreign"
    return "ok" if _link_target_ok(link, root) else "broken"


# --------------------------------------------------------------------------- #
# 自启
# --------------------------------------------------------------------------- #
def autostart_path():
    if IS_WINDOWS:
        return "HKCU\\%s\\%s" % (RUN_KEY, APP_ID)
    return os.path.join(os.path.expanduser("~"), ".config", "autostart",
                        "desktop-organizer.desktop")


def autostart_on():
    if IS_WINDOWS:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
                winreg.QueryValueEx(k, APP_ID)
            return True
        except Exception:
            return False
    return os.path.isfile(autostart_path())


def set_autostart(on, exec_cmd):
    """exec_cmd：要写进自启的完整命令。"""
    if IS_WINDOWS:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                                winreg.KEY_SET_VALUE) as k:
                if on:
                    winreg.SetValueEx(k, APP_ID, 0, winreg.REG_SZ, exec_cmd)
                else:
                    try:
                        winreg.DeleteValue(k, APP_ID)
                    except FileNotFoundError:
                        pass
            return True
        except Exception:
            return False

    path = autostart_path()
    try:
        if on:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            text = ("[Desktop Entry]\n"
                    "Type=Application\n"
                    "Name=桌面整理\n"
                    "Comment=启动后驻留托盘：任务栏透明度 + 桌面一键整理\n"
                    "Exec=%s\n"
                    "X-UKUI-Autostart-enabled=true\n"
                    "X-GNOME-Autostart-enabled=true\n"
                    "Hidden=false\n"
                    "NoDisplay=true\n"
                    "StartupNotify=false\n" % exec_cmd)
            # 原子写：先写同目录 .tmp 再 os.replace。
            # 直接 open(path, "w") 会先截断再写，若此时正好登录/崩溃，
            # 桌面会话读到的是一个 0 字节或半截的 .desktop，自启就静默失效了。
            return atomicio.atomic_write_text(path, text)
        if os.path.isfile(path):
            os.remove(path)
        return True
    except OSError:
        return False


# --------------------------------------------------------------------------- #
# 打开 / 启动
# --------------------------------------------------------------------------- #
def open_path(path):
    """用系统默认程序打开文件或文件夹。"""
    if IS_WINDOWS:
        try:
            os.startfile(path)          # noqa: S606  仅 Windows 存在
            return True
        except Exception:
            return False
    try:
        from PyQt5.QtCore import QUrl
        from PyQt5.QtGui import QDesktopServices
        return bool(QDesktopServices.openUrl(QUrl.fromLocalFile(path)))
    except Exception:
        try:
            subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
            return True
        except OSError:
            return False


# --------------------------------------------------------------------------- #
# 桌面系统图标（此电脑 / 回收站 / 主目录）
# --------------------------------------------------------------------------- #
if IS_WINDOWS:
    VIRTUAL = [
        ("此电脑", "shell:MyComputerFolder", None),
        ("回收站", "shell:RecycleBinFolder", None),
        ("用户文件夹", "shell:Profile", None),
    ]
    _VIRTUAL_KEYS = [CLSID_COMPUTER, CLSID_TRASH, CLSID_USER]
else:
    VIRTUAL = [
        ("计算机", "computer:///", "computer"),
        ("回收站", "trash:///", "user-trash"),
        ("主目录", os.path.expanduser("~"), "user-home"),
    ]
    _VIRTUAL_KEYS = ["computer-icon-visible", "trash-icon-visible", "home-icon-visible"]


def open_virtual(target):
    """打开虚拟位置：shell:xxx / computer:/// / 绝对路径。"""
    if IS_WINDOWS:
        try:
            os.startfile(target)
            return True
        except Exception:
            try:
                subprocess.Popen(["explorer.exe", target], close_fds=True)
                return True
            except OSError:
                return False
    if target.startswith("computer://") or target.startswith("trash://"):
        for cmd in (["peony", target], ["gio", "open", target]):
            try:
                subprocess.Popen(cmd, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
                return True
            except OSError:
                continue
        return False
    return open_path(target)


def virtual_hidden():
    """三个系统图标是不是都藏起来了。"""
    if IS_WINDOWS:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, HIDE_ICONS_KEY) as k:
                vals = []
                for clsid in _VIRTUAL_KEYS:
                    try:
                        v, _ = winreg.QueryValueEx(k, clsid)
                        vals.append(int(v) == 1)
                    except FileNotFoundError:
                        vals.append(False)
            return bool(vals) and all(vals)
        except Exception:
            return False
    return _kylin_virtual_hidden()


def set_virtual_hidden(hide):
    if IS_WINDOWS:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, HIDE_ICONS_KEY, 0,
                                winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE) as k:
                if hide:
                    # 藏之前先把每个图标的原值记下来：用户可能本来就只显示
                    # 其中一两个（比如自己把"网络"关掉过），直接写 1 再写
                    # 回 0 会把他的个人偏好一并抹掉。
                    saved = {}
                    for clsid in _VIRTUAL_KEYS:
                        try:
                            v, _ = winreg.QueryValueEx(k, clsid)
                            saved[clsid] = int(v)
                        except FileNotFoundError:
                            saved[clsid] = None      # 原来没有这个值，还原时删掉
                    remember_system("virtual_icons_win", saved)
                    plan = dict((clsid, 1) for clsid in _VIRTUAL_KEYS)
                else:
                    saved = recall_system("virtual_icons_win")
                    plan = {}
                    for clsid in _VIRTUAL_KEYS:
                        if clsid in saved:
                            # None 表示原来就没这个值 → 还原成"没有"
                            plan[clsid] = saved[clsid]
                        else:
                            plan[clsid] = 0        # 没有台账（旧版本改过）只能退回系统默认
                for clsid, val in plan.items():
                    if val is None:
                        try:
                            winreg.DeleteValue(k, clsid)
                        except FileNotFoundError:
                            pass
                    else:
                        winreg.SetValueEx(k, clsid, 0, winreg.REG_DWORD, int(val))
            if not hide:
                forget_system("virtual_icons_win")
            _refresh_desktop()
            return True
        except Exception:
            return False
    return _kylin_set_virtual_hidden(hide)


def _refresh_desktop():
    """让资源管理器立刻刷新桌面。"""
    try:
        import ctypes
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)  # SHCNE_ASSOCCHANGED
    except Exception:
        pass


# -- 麒麟：peony 的三个 gsettings -------------------------------------------- #
PEONY_SCHEMA = "org.ukui.peony.settings"


def _kylin_get(key):
    try:
        out = subprocess.run(["/usr/bin/gsettings", "get", PEONY_SCHEMA, key],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             universal_newlines=True, timeout=5).stdout.strip()
        return out == "true"
    except (OSError, subprocess.SubprocessError):
        return None


def _kylin_virtual_hidden():
    states = [_kylin_get(k) for k in _VIRTUAL_KEYS]
    return all(v is False for v in states)


def _kylin_raw(key):
    """原始 gsettings 值（'true' / 'false' / 自定义），读不到返回 None。"""
    try:
        out = subprocess.run(["/usr/bin/gsettings", "get", PEONY_SCHEMA, key],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             universal_newlines=True, timeout=5).stdout.strip()
        return out or None
    except (OSError, subprocess.SubprocessError):
        return None


def _kylin_set_virtual_hidden(hide):
    if hide:
        saved = {}
        for k in _VIRTUAL_KEYS:
            raw = _kylin_raw(k)
            if raw is not None:
                saved[k] = raw
        remember_system("virtual_icons_kylin", saved)
        plan = dict((k, "false") for k in _VIRTUAL_KEYS)
    else:
        saved = recall_system("virtual_icons_kylin")
        plan = dict((k, saved.get(k) or "true") for k in _VIRTUAL_KEYS)

    ok = True
    for k, val in plan.items():
        try:
            p = subprocess.run(["/usr/bin/gsettings", "set", PEONY_SCHEMA, k, val],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               universal_newlines=True, timeout=5)
            ok = (p.returncode == 0 and "failed to commit" not in (p.stderr or "")) and ok
        except (OSError, subprocess.SubprocessError):
            ok = False
    if ok and not hide:
        forget_system("virtual_icons_kylin")
    return ok


# --------------------------------------------------------------------------- #
# 杂项
# --------------------------------------------------------------------------- #
def pythonw():
    """Windows 上自启不该弹黑框，优先用 pythonw.exe。"""
    exe = sys.executable or "python"
    if IS_WINDOWS:
        cand = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.isfile(cand):
            return cand
    return exe


def startup_command(entry_py):
    """拼自启命令：Windows 用 pythonw 直跑入口；Linux 用 bin 启动器。"""
    if IS_WINDOWS:
        if getattr(sys, "frozen", False):      # PyInstaller 打的 exe
            return '"%s" run' % sys.executable
        return '"%s" "%s" run' % (pythonw(), entry_py)
    root = os.path.dirname(os.path.dirname(os.path.abspath(entry_py)))
    return os.path.join(root, "bin", "zhengli") + " run"
