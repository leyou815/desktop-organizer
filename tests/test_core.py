#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""桌面整理 —— 纯逻辑回归测试

不依赖 PyQt5、不碰真实桌面：所有用例都在临时目录里跑，撤销日志也被重定向。
改完 organizer / rules / bulkops / atomicio 之后跑一遍，比手工点界面可靠：

    python -m unittest discover -s tests -v
"""

import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))

import atomicio          # noqa: E402
import bulkops           # noqa: E402
import config as appcfg  # noqa: E402
import fuzzy             # noqa: E402
import organizer         # noqa: E402
import rules             # noqa: E402
import sysenv            # noqa: E402


def make_cfg(**kw):
    """直接拿 DEFAULTS 造配置，避免读写用户真实的 config.ini。"""
    cfg = appcfg.configparser.ConfigParser()
    cfg["general"] = dict(appcfg.DEFAULTS)
    cfg["general"]["min_age"] = "0"
    cfg["general"]["public_desktop"] = "0"
    for k, v in kw.items():
        cfg["general"][k] = v
    return cfg


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="do-test-")
        self.desk = os.path.join(self.tmp, "desk")
        os.makedirs(self.desk)
        self._saved = (organizer.LOG_FILE, bulkops.OP_FILE)
        organizer.LOG_FILE = os.path.join(self.tmp, "moves.jsonl")
        bulkops.OP_FILE = os.path.join(self.tmp, "ops.jsonl")
        self.cfg = make_cfg()
        self.org = organizer.Organizer(desktop=self.desk, cfg=self.cfg)

    def tearDown(self):
        organizer.LOG_FILE, bulkops.OP_FILE = self._saved
        shutil.rmtree(self.tmp, ignore_errors=True)

    def touch(self, name, text="x"):
        p = os.path.join(self.desk, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return p


# --------------------------------------------------------------------------- #
# 分类规则
# --------------------------------------------------------------------------- #
class RulesTest(unittest.TestCase):
    def test_office_docs_go_into_subfolder(self):
        self.assertEqual(rules.classify("报告.docx"), ("文档", "Word"))
        self.assertEqual(rules.classify("预算.XLSX"), ("文档", "Excel"))
        self.assertEqual(rules.classify("讲稿.pptx"), ("文档", "PPT"))

    def test_shortcuts_are_apps(self):
        self.assertEqual(rules.classify("微信.lnk")[0], "应用")
        self.assertEqual(rules.classify("某网站.url")[0], "应用")
        self.assertEqual(rules.classify("WPS.desktop")[0], "应用")

    def test_unknown_goes_to_other(self):
        self.assertEqual(rules.classify("数据.xyz")[0], "其他")

    def test_office_lock_files_never_move(self):
        """~$ 和 .~ 都是 Office 的临时锁文件，搬走会让 Office 报错。"""
        for name in ("~$计划.docx", ".~计划.docx", ".DS_Store", "desktop.ini"):
            skip, why = rules.should_skip(name)
            self.assertTrue(skip, "%s 应该被跳过（%s）" % (name, why))

    def test_finished_download_moving(self):
        d = tempfile.mkdtemp(prefix="do-dl-")
        try:
            part = os.path.join(d, "电影.mp4.crdownload")
            done = os.path.join(d, "电影.mp4")
            for p in (part, done):
                open(p, "w").close()
            self.assertTrue(rules.should_skip(part)[0])
            self.assertFalse(rules.should_skip(done)[0])
        finally:
            shutil.rmtree(d, ignore_errors=True)


# --------------------------------------------------------------------------- #
# 搬运：不覆盖、可撤销
# --------------------------------------------------------------------------- #
class MoveTest(Base):
    def test_move_into_never_overwrites(self):
        shelf = os.path.join(self.tmp, "shelf")
        os.makedirs(shelf)
        a = self.touch("同名.txt", "first")
        b = os.path.join(self.desk, "sub", "同名.txt")
        os.makedirs(os.path.dirname(b))
        with open(b, "w", encoding="utf-8") as f:
            f.write("second")

        dst1 = organizer.move_into(a, os.path.join(shelf, "同名.txt"))
        dst2 = organizer.move_into(b, os.path.join(shelf, "同名.txt"))
        self.assertEqual(os.path.basename(dst1), "同名.txt")
        self.assertEqual(os.path.basename(dst2), "同名 (2).txt")
        with open(dst1, encoding="utf-8") as f:
            self.assertEqual(f.read(), "first")
        with open(dst2, encoding="utf-8") as f:
            self.assertEqual(f.read(), "second")

    def test_apply_then_undo_round_trip(self):
        self.touch("报告.docx")
        self.touch("照片.png")
        self.touch("脚本.py")

        moved = self.org.apply()
        self.assertEqual(len(moved), 3)
        self.assertTrue(os.path.isfile(
            os.path.join(self.org.root, "文档", "Word", "报告.docx")))
        self.assertTrue(os.path.isfile(
            os.path.join(self.org.root, "代码", "脚本.py")))
        # 桌面上已经搬空
        self.assertEqual(len(self.org.scan_pending()), 0)

        back = self.org.undo()
        self.assertEqual(len(back), 3)
        self.assertTrue(os.path.isfile(os.path.join(self.desk, "报告.docx")))
        self.assertTrue(os.path.isfile(os.path.join(self.desk, "脚本.py")))
        # 撤销过的记录不再参与下一轮撤销
        self.assertIsNone(self.org.last_batch_info())

    def test_dry_run_moves_nothing(self):
        self.touch("报告.docx")
        planned = self.org.apply(dry_run=True)
        self.assertEqual(len(planned), 1)
        self.assertTrue(os.path.isfile(os.path.join(self.desk, "报告.docx")))
        self.assertFalse(os.path.isdir(os.path.join(self.org.root, "文档", "Word", "报告.docx")))

    def test_scan_only_looks_at_given_desktop(self):
        """构造参数 desktop 必须真的生效（多桌面扫描重构后的回归点）。"""
        self.touch("只在这个桌面.txt")
        names = [os.path.basename(p) for p, _, _ in self.org.scan_pending()]
        self.assertEqual(names, ["只在这个桌面.txt"])

    def test_skip_program_own_directory(self):
        """从桌面跑源码时，项目文件夹不能被自己搬走。"""
        own = os.path.join(self.desk, "my-project")
        os.makedirs(own)
        self.touch("普通文件.txt")
        saved = organizer.own_root
        organizer.own_root = lambda: own
        try:
            names = [os.path.basename(p) for p, _, _ in self.org.scan_pending()]
        finally:
            organizer.own_root = saved
        self.assertEqual(names, ["普通文件.txt"])


# --------------------------------------------------------------------------- #
# 桌面入口：能被第三方「打开/上传」对话框看到，整理时绝不能被搬走
# --------------------------------------------------------------------------- #
class DuplicateBombTest(Base):
    """2026-12-01：桌面出现 200 多个同名目录的回归点。

    成因是"把文件夹搬进它自己所在的目录"——每轮改名成「(2)」「(3)」，
    自动整理不停重试就无限增殖。这里钉住三条防线。
    """

    def test_move_into_same_dir_is_refused(self):
        d = os.path.join(self.desk, "x.0")
        os.makedirs(d)
        with self.assertRaises(OSError):
            organizer.move_into(d, os.path.join(self.desk, "x.0"))
        self.assertTrue(os.path.isdir(d))       # 原目录一个字节都不能少

    def test_apply_never_touches_drawer_internally(self):
        """抽屉内部的东西不该被「再整理一次」，否则就是原地改名增殖。"""
        self.org.ensure_dirs()
        cat = rules.category_dir(self.org.root, rules.FOLDER, "")
        inner = os.path.join(cat, "已经在抽屉里")
        os.makedirs(inner)
        moved = self.org.apply()
        self.assertEqual(moved, [])
        self.assertEqual(os.listdir(cat), ["已经在抽屉里"])

    def test_unique_path_keeps_dir_name_whole(self):
        """目录名不能被 splitext 拆成「名字 (2).0」。"""
        d = os.path.join(self.desk, "项目 v1.0")
        os.makedirs(d)
        got = organizer.unique_path(d, is_dir=True)
        self.assertEqual(os.path.basename(got), "项目 v1.0 (2)")

    def test_program_root_is_never_moved(self):
        """程序自己所在的目录（这里是仓库根）永远跳 过。"""
        skip, why = rules.should_skip(ROOT)
        self.assertTrue(skip)
        self.assertIn("程序", why)


class ShelfEntryTest(Base):
    def setUp(self):
        super(ShelfEntryTest, self).setUp()
        self.org.ensure_dirs()
        self.entry = sysenv.shelf_link_path(self.desk)

    def test_entry_is_a_real_folder_with_category_links(self):
        """入口必须是**真文件夹**：联接换不了自定义图标（实测）。"""
        ok, msg = sysenv.make_shelf_entry(self.desk, self.org.root, rules.CATEGORY_ORDER)
        self.assertTrue(ok, msg)
        self.assertTrue(os.path.isdir(self.entry))
        self.assertFalse(sysenv.is_link_dir(self.entry), "入口不该是联接")
        self.assertTrue(sysenv.is_shelf_entry(self.entry), "缺标记文件就认不出来")
        self.assertEqual(sysenv.shelf_link_state(self.desk, self.org.root,
                                                 rules.CATEGORY_ORDER), "ok")
        # 从入口里看得到分类（等于对话框里也能看见），且每个分类都通到抽屉
        for cat in (rules.DOC, rules.IMG):
            p = os.path.join(self.entry, cat)
            self.assertTrue(os.path.isdir(p), "%s 没接上" % cat)
            self.assertTrue(sysenv.is_link_dir(p))
            probe = os.path.join(p, "x.txt")
            with open(probe, "w", encoding="utf-8") as f:
                f.write("y")
            self.assertTrue(os.path.isfile(os.path.join(self.org.root, cat, "x.txt")))

    def test_entry_never_moved_by_tidy(self):
        ok, msg = sysenv.make_shelf_entry(self.desk, self.org.root, rules.CATEGORY_ORDER)
        self.assertTrue(ok, msg)
        self.assertTrue(rules.should_skip(self.entry)[0])

        self.touch("报告.docx")
        moved = self.org.apply()
        self.assertEqual(len(moved), 1)                      # 只搬走那个 docx
        self.assertTrue(os.path.isdir(self.entry))            # 入口还在
        self.assertEqual(os.listdir(self.desk).count(sysenv.SHELF_LINK_NAME), 1)
        self.assertTrue(os.path.isfile(
            os.path.join(self.org.root, "文档", "Word", "报告.docx")))

    def test_removing_entry_keeps_files(self):
        """删入口只是删链接——抽屉里的文件一个都不能少。"""
        self.touch("报告.docx")
        self.org.apply()
        keep = os.path.join(self.org.root, "文档", "Word", "报告.docx")
        self.assertTrue(os.path.isfile(keep))
        self.assertTrue(sysenv.make_shelf_entry(self.desk, self.org.root,
                                                rules.CATEGORY_ORDER)[0])
        ok, msg = sysenv.remove_shelf_entry(self.desk)
        self.assertTrue(ok, msg)
        self.assertFalse(os.path.lexists(self.entry))
        self.assertTrue(os.path.isfile(keep), "删入口把文件删了")

    def test_foreign_folder_is_never_touched(self):
        """桌面上本来就有个真「桌面抽屉」文件夹（不是我们建的）时，只报错。"""
        real = self.entry
        os.makedirs(real)
        open(os.path.join(real, "我的东西.txt"), "w").close()

        self.assertEqual(sysenv.shelf_link_state(self.desk, self.org.root),
                         "foreign")
        self.assertFalse(sysenv.make_shelf_entry(self.desk, self.org.root,
                                                 rules.CATEGORY_ORDER)[0])
        self.assertFalse(sysenv.remove_shelf_entry(self.desk)[0])
        self.assertTrue(os.path.isfile(os.path.join(real, "我的东西.txt")))

    def test_legacy_single_link_is_upgraded(self):
        """1.0.2 早期版本在桌面建的是单个联接，要能自动换成真文件夹。"""
        self.assertTrue(sysenv.make_dir_link(self.entry, self.org.root)[0])
        self.assertEqual(sysenv.shelf_link_state(self.desk, self.org.root), "legacy")
        ok, msg = sysenv.make_shelf_entry(self.desk, self.org.root, rules.CATEGORY_ORDER)
        self.assertTrue(ok, msg)
        self.assertFalse(sysenv.is_link_dir(self.entry))
        self.assertTrue(sysenv.is_shelf_entry(self.entry))


# --------------------------------------------------------------------------- #
# 公共桌面：搬得出来、写不回去 → 撤销退回用户自己的桌面
# --------------------------------------------------------------------------- #
class UnwritableRootTest(Base):
    """C:\\Users\\Public\\Desktop 的默认 ACL 给了普通用户 DE/DC（删除、删子项），
    没给 WD/AD（写入、建文件），所以「搬得出来、搬不回去」是权限模型的必然结果。
    早先的做法是整批不搬（图标永远收不进抽屉），现在改成照搬 + 撤销改道。"""

    def _public_lnk(self):
        pub = os.path.join(self.tmp, "pub")
        os.makedirs(pub, exist_ok=True)
        f = os.path.join(pub, "微信.lnk")
        with open(f, "w", encoding="utf-8") as fh:
            fh.write("x")
        self.cfg["general"]["public_desktop"] = "1"
        return pub, f

    def test_moved_out_and_undo_goes_to_own_desktop(self):
        pub, f = self._public_lnk()
        saved_pub, saved_w = sysenv.public_desktop_dir, sysenv.dir_writable
        sysenv.public_desktop_dir = lambda: pub
        sysenv.dir_writable = lambda p: False
        try:
            moved = self.org.apply()
            self.assertEqual(len(moved), 1, self.org.last_errors)
            self.assertFalse(os.path.isfile(f), "公共桌面的图标应该被收进抽屉")
            self.assertTrue(os.path.isfile(
                os.path.join(self.org.root, rules.APP, "微信.lnk")))

            back = self.org.undo()
            self.assertEqual(len(back), 1, self.org.last_errors)
        finally:
            sysenv.public_desktop_dir, sysenv.dir_writable = saved_pub, saved_w

        # 撤到用户自己的桌面，而不是没有写权限的公共桌面
        self.assertTrue(os.path.isfile(os.path.join(self.desk, "微信.lnk")))
        self.assertFalse(os.path.isfile(f))
        self.assertFalse(self.org.last_errors, self.org.last_errors)
        self.assertTrue(self.org.last_notes, "退回用户桌面这件事必须告诉用户")

    def test_writable_root_restores_in_place(self):
        """目录可写时（普通桌面）撤销必须原路退回，不能顺手改道。"""
        self.touch("报告.pdf")
        self.org.apply()
        self.org.undo()
        self.assertTrue(os.path.isfile(os.path.join(self.desk, "报告.pdf")))
        self.assertFalse(self.org.last_notes)


# --------------------------------------------------------------------------- #
# 日志：原子写 + 裁剪
# --------------------------------------------------------------------------- #
class AtomicioTest(unittest.TestCase):
    def test_trim_jsonl_keeps_newest(self):
        d = tempfile.mkdtemp(prefix="do-log-")
        try:
            p = os.path.join(d, "log.jsonl")
            with open(p, "w", encoding="utf-8") as f:
                for i in range(6000):
                    f.write(json.dumps({"i": i}) + "\n")
            self.assertTrue(atomicio.trim_jsonl(p, keep=500, max_bytes=1024))
            with open(p, encoding="utf-8") as f:
                lines = f.read().splitlines()
            self.assertEqual(len(lines), 500)
            self.assertEqual(json.loads(lines[-1])["i"], 5999)

            # 没超过阈值就不动它
            self.assertFalse(atomicio.trim_jsonl(p, keep=500, max_bytes=10 ** 9))
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_atomic_write_leaves_no_tmp(self):
        d = tempfile.mkdtemp(prefix="do-aw-")
        try:
            p = os.path.join(d, "config.ini")
            self.assertTrue(atomicio.atomic_write_text(p, "a=1\n"))
            self.assertEqual(os.listdir(d), ["config.ini"])
        finally:
            shutil.rmtree(d, ignore_errors=True)


# --------------------------------------------------------------------------- #
# 批量操作：改名 + 撤销
# --------------------------------------------------------------------------- #
class BulkTest(Base):
    def test_rename_then_undo(self):
        p = self.touch("2024-旧报告.docx")
        ops = bulkops.BulkOps(self.org, self.cfg)
        done, failed = ops.rename([p], "旧", "新")
        self.assertEqual(failed, [])
        self.assertTrue(os.path.isfile(os.path.join(self.desk, "2024-新报告.docx")))

        _label, n, _note = ops.undo_last()
        self.assertEqual(n, 1)
        self.assertTrue(os.path.isfile(p))

    def test_refuse_to_move_category_root(self):
        ops = bulkops.BulkOps(self.org, self.cfg)
        self.org.ensure_dirs()
        cat_dir = os.path.join(self.org.root, "文档")
        done, failed = ops.move([cat_dir], os.path.join(self.org.root, "图片"))
        self.assertEqual(done, [])
        self.assertTrue(failed and "归档结构" in failed[0][1])
        self.assertTrue(os.path.isdir(cat_dir))


# --------------------------------------------------------------------------- #
# 搜索
# --------------------------------------------------------------------------- #
class FuzzyTest(unittest.TestCase):
    def test_pinyin_initials(self):
        self.assertIsNotNone(fuzzy.match("wx", "微信.lnk"))
        self.assertIsNotNone(fuzzy.match("sls", "商洛市项目.docx"))

    def test_substring_beats_incidental_match(self):
        entries = [("微信.lnk", "微信"), ("_cgi-bin_webwx-bin_abc.lnk", "webwx")]
        hits = fuzzy.search("wx", entries)
        self.assertEqual(hits[0][0], "微信.lnk")


if __name__ == "__main__":
    unittest.main(verbosity=2)
