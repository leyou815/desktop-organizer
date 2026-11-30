#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""桌面新增文件夹哨兵（排查用，不属于发布内容）

用途：桌面上"删掉的文件夹过一阵又冒出来"这种问题，靠日志倒查很费劲。
这个脚本常驻轮询桌面顶层，一旦出现新的文件夹，立刻记下时间、名字，
并顺手记下那一刻"最近 2 分钟内启动的进程"，事后一眼就能对上是哪个程序干的。

用法：
    python tools\\watch_desktop_new.py

日志写在 %APPDATA%\\DesktopOrganizer\\desk-watch.log（故意不写桌面：
写桌面会被本程序自己的整理逻辑当成待归档文件搬走）。

Ctrl+C 结束。脚本只读，不改任何文件。
"""

import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))

try:
    import sysenv
except Exception:                                    # 纯标准库也能跑
    sysenv = None

INTERVAL = 1.0


def log_path():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    folder = os.path.join(base, "DesktopOrganizer")
    try:
        os.makedirs(folder, exist_ok=True)
    except OSError:
        folder = os.path.expanduser("~")
    return os.path.join(folder, "desk-watch.log")


def desktop_dir():
    if sysenv is not None:
        return sysenv.desktop_dir()
    return os.path.join(os.path.expanduser("~"), "Desktop")


def recent_procs():
    """最近两分钟启动的进程名。拿不到就返回空，不拖慢主循环。"""
    cmd = ("Get-Process | Where-Object { $_.StartTime -gt (Get-Date).AddMinutes(-2) } "
           "| Select-Object -ExpandProperty ProcessName")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", cmd],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             timeout=8, universal_newlines=True,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        names = sorted({n.strip() for n in (out.stdout or "").splitlines() if n.strip()})
        return ", ".join(names)
    except Exception:
        return ""


def take_snapshot(root):
    """{(名字, 是否目录)} 的快照。用 stat 的 st_ino 区分同名重建。"""
    snap = {}
    try:
        names = os.listdir(root)
    except OSError:
        return snap
    for n in names:
        p = os.path.join(root, n)
        try:
            st = os.lstat(p)
        except OSError:
            continue
        snap[n] = (os.path.isdir(p) and not os.path.islink(p), st.st_ino)
    return snap


def main():
    desk = desktop_dir()
    out = log_path()
    print("盯：%s" % desk)
    print("日志：%s" % out)
    print("新出现的文件夹会立刻记录下来，Ctrl+C 结束。\n")

    root = desk
    prev = take_snapshot(root)
    fh = open(out, "a", encoding="utf-8")
    fh.write("\n=== 开始监视 %s  桌面=%s ===\n"
             % (time.strftime("%Y-%m-%d %H:%M:%S"), desk))
    fh.flush()

    try:
        while True:
            time.sleep(INTERVAL)
            cur = take_snapshot(root)
            for name, (is_dir, ino) in cur.items():
                before = prev.get(name)
                if before is None:
                    kind = "文件夹" if is_dir else "文件"
                    line = "%s  新增%s  %s  | 近2分钟启动: %s" % (
                        time.strftime("%Y-%m-%d %H:%M:%S"), kind, name, recent_procs())
                    print(line)
                    fh.write(line + "\n")
                    fh.flush()
                elif before[1] != ino:
                    line = "%s  同名重建  %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), name)
                    print(line)
                    fh.write(line + "\n")
                    fh.flush()
            for name in prev:
                if name not in cur:
                    line = "%s  消失  %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), name)
                    print(line)
                    fh.write(line + "\n")
                    fh.flush()
            prev = cur
    except KeyboardInterrupt:
        fh.write("=== 结束 %s ===\n" % time.strftime("%Y-%m-%d %H:%M:%S"))
    finally:
        fh.close()


if __name__ == "__main__":
    main()
