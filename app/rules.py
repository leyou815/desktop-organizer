#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
桌面抽屉 —— 分类规则

设计原则：
  1. 宁可不归类，也不归错类。拿不准的一律进「其他」。
  2. 绝不碰两类东西：.desktop（桌面启动器，移走快捷方式就废了）、
     以及任何临时/锁文件——Office 的 `~$文档.docx`、WPS 的 `.~文档.docx`、
     以 . 开头的隐藏文件。这些是"程序还开着"的标记，搬走会让 Office 报错。
  3. 分类要粗不要碎：图标（svg/ico/icns）并进「图片」，不再单开一栏；
     指向别处的快捷方式也不单列，按它实际的扩展名归类。
"""

import os
import sys

import sysenv

# 归档根目录（放在桌面目录下的隐藏文件夹里）
SHELF_DIRNAME = sysenv.shelf_dirname()

DOC = "文档"
FOLDER = "文件夹"
APP = "应用"
IMG = "图片"
VIDEO = "视频"
AUDIO = "音频"
ARCHIVE = "压缩包"
PKG = "安装包"
CODE = "代码"
OTHER = "其他"

# 面板里的显示顺序
CATEGORY_ORDER = [DOC, FOLDER, APP, IMG, VIDEO, AUDIO,
                  ARCHIVE, PKG, CODE, OTHER]

# 每个分类的说明（面板里做副标题，也用来自检）
CATEGORY_DESC = {
    DOC: "Word / Excel / PPT / PDF / 文本",
    FOLDER: "桌面上的文件夹，整包搬进来",
    APP: "桌面图标背后的启动器，点一下就开",
    IMG: "照片、截图、位图素材、图标（svg / ico / icns）",
    VIDEO: "视频文件",
    AUDIO: "录音、音频",
    ARCHIVE: "zip / rar / 7z 等",
    PKG: "deb / rpm / AppImage 等",
    CODE: "脚本、源码、配置文件",
    OTHER: "认不出类型的东西",
}

# 扩展名 -> (分类, 子目录)；子目录为空表示直接放在分类根下
EXT_MAP = {}

def _reg(cat, exts, sub=""):
    for e in exts:
        EXT_MAP[e] = (cat, sub)

_reg(DOC, [".doc", ".docx", ".wps", ".rtf", ".odt", ".dot", ".dotx", ".docm"], "Word")
_reg(DOC, [".xls", ".xlsx", ".xlsm", ".et", ".ett", ".csv", ".ods", ".numbers"], "Excel")
_reg(DOC, [".ppt", ".pptx", ".pps", ".ppsx", ".dps", ".odp", ".key"], "PPT")
_reg(DOC, [".pdf", ".ofd", ".xps"], "PDF")
_reg(DOC, [".txt", ".md", ".markdown", ".log", ".tex", ".epub", ".mobi", ".azw3",
           ".pages", ".rtfd", ".chm"], "文本")

_reg(IMG, [".jpg", ".jpeg", ".jpe", ".png", ".bmp", ".gif", ".webp", ".tif", ".tiff",
           ".heic", ".heif", ".avif", ".psd", ".xcf", ".raw", ".cr2", ".nef", ".arw",
           ".dng", ".jfif", ".jxl"])
# 图标类直接并进图片：单独开一栏反而把「图片」拆碎了
_reg(IMG, [".svg", ".svgz", ".ico", ".icns", ".cur"])

# Windows 桌面图标：.lnk 快捷方式、.url 网页链接
_reg(APP, [".lnk", ".url", ".pif"])

_reg(VIDEO, [".mp4", ".mkv", ".avi", ".mov", ".flv", ".wmv", ".webm", ".m4v",
             ".mpg", ".mpeg", ".ts", ".rmvb", ".3gp"])
_reg(AUDIO, [".mp3", ".wav", ".flac", ".aac", ".ogg", ".oga", ".m4a", ".wma",
             ".ape", ".opus", ".amr", ".mid", ".midi"])

_reg(ARCHIVE, [".zip", ".rar", ".7z", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".zst",
               ".cab", ".iso", ".lz", ".lzma"])

_reg(PKG, [".deb", ".rpm", ".appimage", ".apk", ".exe", ".msi", ".run", ".bin",
           ".flatpakref", ".flatpak", ".snap", ".pkg", ".dmg"])

_reg(CODE, [".py", ".pyw", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".json", ".jsonc",
            ".sh", ".bash", ".zsh", ".bat", ".ps1", ".c", ".h", ".cpp", ".hpp", ".cc",
            ".java", ".kt", ".go", ".rs", ".rb", ".php", ".lua", ".pl", ".swift",
            ".html", ".htm", ".css", ".scss", ".less", ".sql", ".yml", ".yaml",
            ".toml", ".ini", ".conf", ".cfg", ".xml", ".vue", ".svelte", ".ipynb"])

# 系统占位 / 未完成下载，永远不动
SKIP_EXT = {".directory", ".trashinfo", ".part", ".crdownload", ".tmp"}
# 按文件名跳过（.ini 本身要按扩展名归到代码里，只有 desktop.ini 这类是系统文件）
SYS_PLACEHOLDERS = {"desktop.ini", "thumbs.db", ".ds_store"}
# Office 系列的属主锁文件前缀：Word/Excel/PPT 打开文件时生成 `~$文件名.docx`，
# 用不着点开头也藏不住，但它跟 `.~` 一样是"程序还开着"的标记。
# 搬走轻则 Office 提示"文件已被他人占用"，重则写入失败丢内容。
LOCK_PREFIXES = ("~$",)


def shelf_root(desktop):
    return os.path.join(desktop, SHELF_DIRNAME)


def category_dir(root, cat, sub=""):
    return os.path.join(root, cat, sub) if sub else os.path.join(root, cat)


def rel_target(cat, sub=""):
    return (cat, sub) if sub else (cat,)


# --------------------------------------------------------------------------- #
# 文件判定
# --------------------------------------------------------------------------- #
def _program_roots():
    """可能装着「正在运行的这份程序」的目录。

    出现的背景（2026-12-01 查到的）：把程序自己的源码目录放在桌面，
    自动整理会把它当普通文件夹往抽屉里搬。目录里的 python 进程、日志、
    编译产物是打开的，同卷改名失败，于是 1.2 秒重试一次、每次都多一份
    98MB 的副本，一分钟能刷出两百多份。
    """
    roots = []
    here = os.path.dirname(os.path.abspath(__file__))      # …/app
    roots.append(os.path.dirname(here))                    # 仓库根 / 安装根
    packed = getattr(sys, "_MEIPASS", "")                  # PyInstaller 解包目录
    if packed:
        roots.append(os.path.abspath(packed))
    local = os.environ.get("LOCALAPPDATA")
    if local:
        roots.append(os.path.join(local, "DesktopOrganizer"))
    return roots


def _holds_program(path):
    """path 是不是「程序自己所在的目录」或它的上级。"""
    def norm(p):
        try:
            return os.path.normcase(os.path.realpath(p))
        except OSError:
            return os.path.normcase(os.path.abspath(p))

    p = norm(path)
    for root in _program_roots():
        r = norm(root)
        if p == r or r.startswith(p + os.sep):
            return True
    return False


def should_skip(path):
    """返回 (是否跳过, 原因)。"""
    name = os.path.basename(path)
    if name.startswith("."):
        # .~xxx.docx 是 Word/WPS 的锁文件，隐藏文件也不该被搬走
        return True, "隐藏/临时文件"
    if name.startswith(LOCK_PREFIXES):
        # ~$xxx.docx：Office 的属主锁文件，程序关掉才会消失
        return True, "Office 临时锁文件（文件正在被打开）"
    if sysenv.is_hidden(path):
        # Windows 上隐藏/系统属性的文件（desktop.ini 等）同样不动
        return True, "隐藏或系统文件"
    if _holds_program(path):
        # 程序自己就住在这个目录里（或它上级）：搬走 = 把自己连同正在写的文件
        # 一起搬走，改名必然失败，然后就是"复制一份又删不掉源"的无限重试。
        return True, "程序自身目录（整理它等于把运行中的程序一起搬走）"
    if sysenv.is_shelf_entry(path):
        # 桌面上的「桌面抽屉」入口是真文件夹（为了能套图标），里面每个分类
        # 都是连到抽屉的联接。它不能被当普通文件夹搬走，否则一搬就散了。
        return True, "桌面抽屉入口（入口本身不整理）"
    if sysenv.is_link_dir(path):
        # 目录联接 / 指向目录的符号链接：搬进抽屉就指错地方；而且桌面上的
        # 「桌面抽屉」入口本身就是这种联接，搬它等于把抽屉搬进自己。
        return True, "目录联接或符号链接（留在原地）"
    if os.path.islink(path):
        # 绝对目标的链接搬到哪都能用；相对目标的搬走就断，原地留着
        try:
            target = os.readlink(path)
        except OSError:
            return True, "读不出链接目标"
        if not os.path.isabs(target):
            return True, "相对路径符号链接（搬走会断）"
        return False, ""
    if os.path.isdir(path):
        if os.path.ismount(path):
            return True, "挂载点（搬不动，也不该搬）"
        return False, ""          # 普通文件夹：归到「文件夹」分类
    if not os.path.isfile(path):
        return True, "不是普通文件"
    if name.lower() in SYS_PLACEHOLDERS:
        return True, "系统占位文件"
    ext = os.path.splitext(name)[1].lower()
    if ext in SKIP_EXT:
        return True, "未完成下载/系统占位文件"
    return False, ""


def classify(path):
    """返回 (分类, 子目录)。认不出就给「其他」。"""
    if os.path.isdir(path):
        return FOLDER, ""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".desktop":
        return APP, ""
    cat, sub = EXT_MAP.get(ext, (OTHER, ""))
    return cat, sub


def count_items(cat, items):
    """统计口径：文件夹/应用数「几个条目」，其他分类数文件个数。"""
    if cat in (FOLDER, APP):
        return len(items)
    return sum(i[3] if (len(i) > 3 and i[2]) else 1 for i in items)


def explain(name, path=None):
    """给 CLI / 面板用：解释一个文件会被归到哪。

    传了 path 才能对 png 做尺寸/透明判定，否则只按扩展名说。
    """
    ext = os.path.splitext(name)[1].lower()
    if name.lower() in SYS_PLACEHOLDERS:
        return "跳过（系统占位文件）"
    if ext in SKIP_EXT:
        return "跳过（未完成下载）"
    if name.startswith("."):
        return "跳过（隐藏/临时文件）"
    if name.startswith(LOCK_PREFIXES):
        return "跳过（Office 锁文件）"
    if path and os.path.isdir(path):
        return FOLDER
    if ext == ".desktop":
        return APP
    cat, sub = EXT_MAP.get(ext, (OTHER, ""))
    return "%s/%s" % (cat, sub) if sub else cat


if __name__ == "__main__":
    import sys
    for n in sys.argv[1:]:
        print("%-40s -> %s" % (n, explain(n)))
