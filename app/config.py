#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""桌面整理 —— 统一配置（两个模块共用一份 config.ini）"""

import configparser
import os

import atomicio
import sysenv

CONFIG_DIR = sysenv.config_dir()
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.ini")
LOG_FILE = os.path.join(CONFIG_DIR, "moves.jsonl")

DEFAULTS = {
    # 任务栏
    "alpha": "0.600",
    "glass": "1",             # 玻璃质感常驻
    "blur_level": "3",        # 磨砂强度 1/2/3
    "protect_popup": "1",     # 菜单不跟着变透
    # 文件
    "auto_tidy": "0",         # 默认不自动整理，靠"一键整理"
    "min_age": "3",           # 3 秒内刚写过的文件不动
    # 桌面上放一个「桌面抽屉」联接（junction）。默认关：多一个图标总是要用户
    # 自己同意。开了以后第三方程序的「打开/上传」对话框能直接点进去，
    # 抽屉本身仍然是隐藏的（见 sysenv.make_dir_link 的说明）。
    "shelf_link": "0",
    # 桌面入口 / 抽屉用哪个图标。留空 = 用自带的 assets/icon.ico；
    # 也可以写别的程序图标，比如 "E:\01-comfyui\resources\icon.ico"
    # 或 "C:\某程序.exe,0"（逗号后是图标序号）。
    "shelf_link_icon": "",
    # Windows 公共桌面（C:\Users\Public\Desktop）默认纳入整理：
    # Office / 微信 / QQ 这些「所有用户」安装的软件把图标放在那里，不扫就永远收不干净。
    # 那个目录只给了删除权限、没给写入权限，所以撤销时退回用户自己的桌面
    # （见 organizer.apply 的 restore_dir），不必求管理员。
    "public_desktop": "1" if sysenv.IS_WINDOWS else "0",
    # 界面
    "tray_start": "1",        # 启动直接进托盘
    "show_edge": "1",         # 屏幕右侧入口条
    "hotkey": "<Ctrl><Alt>G",
    "hotkey_enabled": "1",
    # 截图（F1 截图 / Shift+F1 固定尺寸 / F3 贴图=显示隐藏循环）。
    # F2「截图并复制」已删：完成键（对号）本身就复制，单独一个热键没有意义。
    "snip_dir": "",                      # 空 = 自动选 ~/图片/截图
    "snip_hotkey": "F1",
    "snip_fixed_hotkey": "<Shift>F1",
    "pin_hotkey": "F3",
    "snip_fixed_w": "800",
    "snip_fixed_h": "600",
    # 截图热键总开关：关掉后 F1/F3 还给其它程序用（浏览器 F1 帮助、F3 查找下一个）
    "snip_hotkeys_on": "1",
    "snip_copy": "1",                    # 截完自动复制到剪贴板
    "snip_save": "0",                    # 截完自动存盘
    "pin_top": "1",                      # 贴图置顶
}

# 配置版本号。故意不放进 DEFAULTS：load() 第一行就 `dict(DEFAULTS)`，
# 放进去的话"老配置里有没有版本号"永远读成最新，"该迁移"就永远判不出来。
CFG_VER = "2"


def load():
    cfg = configparser.ConfigParser()
    cfg["general"] = dict(DEFAULTS)
    if os.path.isfile(CONFIG_FILE):
        try:
            cfg.read(CONFIG_FILE, encoding="utf-8")
        except (configparser.Error, OSError):
            pass
    if "general" not in cfg:
        cfg["general"] = dict(DEFAULTS)
    # 版本号必须在"填默认值"之前读：版本号一旦进了 DEFAULTS，
    # 这里读到的永远是当前版本，老配置会被当成已迁移（踩过一次）。
    old_ver = cfg["general"].get("cfg_ver")
    for k, v in DEFAULTS.items():
        if k not in cfg["general"]:
            cfg["general"][k] = v

    # 老配置（之前截图键是 Ctrl+Alt+A）迁移到现在的键位。
    # hotkey_scheme 只在迁移时写，用来判断"迁过了没有"。
    if "hotkey_scheme" not in cfg["general"] and os.path.isfile(CONFIG_FILE):
        cfg["general"]["snip_hotkey"] = "F1"
        cfg["general"]["snip_fixed_hotkey"] = "<Shift>F1"
        cfg["general"]["pin_hotkey"] = "F3"
        cfg["general"]["hotkey_scheme"] = "snipaste"
        save(cfg)       # 迁移结果立刻落盘，否则下次启动会反复迁移、覆盖用户改过的键位

    # 1.0.2 起 Windows 版把任务栏整块删掉（页面、透明、自动隐藏都没有了）：
    # 老配置里的 inject / fade 一律清成空，注入浓度那个键也一并删掉。
    # 用独立标记判断"迁过没有"，不去动 CFG_VER——动它会把下面的 public_desktop
    # 重置一起带出来，用户手动关过的设置会被顶掉。
    if "win_panel_v2" not in cfg["general"]:
        mode = str(cfg["general"].get("taskbar_mode") or "").strip().lower()
        if mode not in ("", "normal"):
            cfg["general"]["taskbar_mode"] = "normal"
        if "inject_tint" in cfg["general"]:
            del cfg["general"]["inject_tint"]
        cfg["general"]["win_panel_v2"] = "1"
        if os.path.isfile(CONFIG_FILE):
            save(cfg)       # 迁完立刻落盘，否则下次启动会重判一遍

    # 公共桌面从"默认不扫"改成"默认扫"。老配置里那个 0 是当年的默认值、不是用户的选择，
    # 不迁过来的话设置页开关显示为关，用户会以为"我的工具收不进这些图标"。
    migrate = os.path.isfile(CONFIG_FILE) and old_ver != CFG_VER
    if migrate:
        cfg["general"]["public_desktop"] = DEFAULTS["public_desktop"]
    cfg["general"]["cfg_ver"] = CFG_VER
    if migrate:
        save(cfg)       # 迁完立刻落盘，否则每次启动都会重判一遍
    return cfg


def atomic_write_text(path, text):
    """原子写文本：先写同目录的 .tmp，再 os.replace 顶上。

    实现在 atomicio 里（平台层也要用，放这里会和 sysenv 形成循环导入）：
    断电/崩溃只会留下一个孤立的 .tmp，不会被截断的 config.ini 或撤销日志，
    读端永远不会读到"写了一半"的文件。返回是否成功。
    """
    return atomicio.atomic_write_text(path, text)


def save(cfg):
    import io
    buf = io.StringIO()
    cfg.write(buf)
    return atomic_write_text(CONFIG_FILE, buf.getvalue())


def get(cfg, key, default=None):
    return cfg["general"].get(key, DEFAULTS.get(key, default))


def get_int(cfg, key, default=0):
    try:
        return int(float(cfg["general"].get(key, default)))
    except (TypeError, ValueError):
        return default


def flag(cfg, key):
    return cfg["general"].get(key, DEFAULTS.get(key, "0")) == "1"


def set_flag(cfg, key, on):
    cfg["general"][key] = "1" if on else "0"
