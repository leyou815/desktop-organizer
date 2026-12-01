#!/usr/bin/env bash
# ============================================================
#  重打麒麟包：dist/kylin/DesktopOrganizer-<版本>-kylin.tar.gz
#
#  以前是手工 copy + tar，出过两次事故：
#    · dist/kylin/使用说明.txt 更新了，包里的 desktop-organizer/使用说明.txt
#      还是旧的（版本号写着上一版，新功能没写进去）；
#    · app/__pycache__ 被打进包里，白白多大几十 KB。
#  这个脚本把「同步 → 校验 → 打包 → 回验」一次做完，避免再漏。
#
#  用法：bash tools/build_kylin.sh
# ============================================================
set -euo pipefail
cd "$(dirname "$0")/.."

VER=$(python -c "import sys; sys.path.insert(0, 'app'); import version; print(version.VERSION)")
OUT=dist/kylin
STAGE=$OUT/desktop-organizer
NOTE=$OUT/使用说明.txt
PKG=$OUT/DesktopOrganizer-${VER}-kylin.tar.gz

echo "[1/5] 版本 $VER"

# 说明书必须是本版本写的：第一行带版本号，否则直接失败，别打出「新旧混装」的包
if ! head -1 "$NOTE" | grep -q "v${VER}"; then
    echo "!! $NOTE 第一行不是 v${VER}，先改说明书再打包" >&2
    head -1 "$NOTE" >&2
    exit 1
fi

echo "[2/5] 同步源码与资源到 $STAGE"
mkdir -p "$STAGE/app" "$STAGE/assets" "$STAGE/bin"
cp -f app/*.py "$STAGE/app/"
cp -f assets/* "$STAGE/assets/"
cp -f LICENSE README.md requirements.txt install.sh uninstall.sh "$STAGE/"
cp -f bin/zhengli "$STAGE/bin/" 2>/dev/null || true
# 说明书两份同源：包根一份（解压就看见）+ 程序目录一份（cd 进去也找得到）
cp -f "$NOTE" "$STAGE/使用说明.txt"
# 清缓存：不 spawn 子进程（Windows 的 Git Bash 上 -exec 会因环境变量过大直接失败）
while IFS= read -r d; do rm -rf "$d"; done < <(find "$STAGE" -name "__pycache__" -type d)
find "$STAGE" -name "*.pyc" -delete

echo "[3/5] 校验：包内 app/ 与源码逐字节一致"
bad=0
for f in app/*.py; do
    cmp -s "$f" "$STAGE/$f" || { echo "   不同: $f"; bad=1; }
done
[ "$bad" -eq 0 ] || { echo "!! 同步后仍有差异，中止" >&2; exit 1; }

echo "[4/5] 打包 $PKG"
rm -f "$PKG"
( cd "$OUT" && tar -czf "DesktopOrganizer-${VER}-kylin.tar.gz" 使用说明.txt desktop-organizer )

echo "[5/5] 回验压缩包"
TMP=_verify_kylin          # 用仓库内的相对路径：绝对 Windows 路径会被安全策略拦
rm -rf "$TMP"; mkdir -p "$TMP"
tar -xzf "$PKG" -C "$TMP"
grep -q "v${VER}" "$TMP/使用说明.txt" || { echo "!! 包根说明书版本不对" >&2; exit 1; }
grep -q "v${VER}" "$TMP/desktop-organizer/使用说明.txt" || { echo "!! 包内说明书版本不对" >&2; exit 1; }
find "$TMP" -name "__pycache__" | grep -q . && { echo "!! 包里混进 __pycache__" >&2; exit 1; }
for f in app/*.py; do
    cmp -s "$f" "$TMP/desktop-organizer/$f" || { echo "!! 包内 $f 与源码不一致" >&2; exit 1; }
done
rm -rf "$TMP"

echo "完成：$PKG  ($(du -h "$PKG" | cut -f1))"
