"""词库导出: 隔离临时词库, 不碰用户数据, 不弹真实保存对话框。"""
import csv
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from PyQt5.QtWidgets import QApplication

from vocabulary_store import VocabularyStore
from vocabulary_export import export_vocabulary, render_csv
from vocabulary_ui import VocabularyWindow

_APP = QApplication.instance() or QApplication([])


def no_fetch(word):
    return None


class ExportCase(unittest.TestCase):
    def setUp(self):
        root = Path("artifacts") / "test-temp"
        root.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=root)
        self.dir = Path(self.temp.name)
        self.store = VocabularyStore(self.dir / "words.db")

    def tearDown(self):
        self.temp.cleanup()

    def read_csv(self, path):
        with open(path, encoding="utf-8-sig", newline="") as f:
            return list(csv.reader(f))


class TestExportFile(ExportCase):
    def test_csv_has_every_entry_with_multiline_meaning_intact(self):
        meaning = "n. 时间; 次\nvt. 安排时间"
        self.store.add("time", meaning, "百度翻译")
        self.store.add("word", "n. 单词")
        self.store.set_example("time", "Time flies.", "光阴似箭。")
        out = self.dir / "out.csv"
        self.assertEqual(export_vocabulary(self.store, out), 2)
        rows = self.read_csv(out)
        self.assertEqual(rows[0], ["单词", "释义", "例句", "例句译文", "收藏时间"])
        by_word = {r[0]: r for r in rows[1:]}
        self.assertEqual(by_word["time"][1], meaning)          # 字段内换行没把一行拆成两行
        self.assertEqual(by_word["time"][2:4], ["Time flies.", "光阴似箭。"])
        self.assertEqual(len(rows), 3)

    def test_csv_starts_with_bom_so_excel_reads_utf8(self):
        self.store.add("time", "n. 时间")
        out = self.dir / "out.csv"
        export_vocabulary(self.store, out)
        self.assertTrue(out.read_bytes().startswith(b"\xef\xbb\xbf"))

    def test_formula_like_cells_are_neutralised(self):
        csv_text = render_csv([("word", "=HYPERLINK(\"http://x\")", "", "", "")])
        self.assertIn("'=HYPERLINK", csv_text)

    def test_txt_export_is_readable_list(self):
        self.store.add("time", "n. 时间")
        out = self.dir / "out.txt"
        self.assertEqual(export_vocabulary(self.store, out), 1)
        text = out.read_text(encoding="utf-8-sig")
        self.assertIn("共 1 个词条", text)
        self.assertIn("time\nn. 时间", text)

    def test_legacy_chinese_entry_exported_as_displayed(self):
        # 旧版把中文原词当词头存; 列表里显示为英文词头, 导出也必须一致
        with self.store._connection() as db:
            db.execute("INSERT INTO vocabulary (word_key, word, meaning, engine, created_at) "
                       "VALUES ('收获', '收获', 'harvest; gain', '', '2026-01-01T00:00:00')")
        out = self.dir / "out.csv"
        export_vocabulary(self.store, out)
        self.assertEqual(self.read_csv(out)[1][:2], ["harvest", "收获"])

    def test_failed_write_keeps_previous_export(self):
        self.store.add("time", "n. 时间")
        out = self.dir / "out.csv"
        out.write_bytes(b"previous")
        with mock.patch("vocabulary_export.os.replace", side_effect=PermissionError("被占用")):
            with self.assertRaises(PermissionError):
                export_vocabulary(self.store, out)
        self.assertEqual(out.read_bytes(), b"previous")
        self.assertEqual([p.name for p in self.dir.iterdir() if p.suffix == ".tmp"], [])


class TestExportButton(ExportCase):
    def test_button_exports_all_even_when_search_filters(self):
        self.store.add("time", "n. 时间")
        self.store.add("word", "n. 单词")
        out = self.dir / "btn.csv"
        window = VocabularyWindow(self.store, fetcher=no_fetch, ask_save_path=lambda: str(out))
        window.search_edit.setText("time")                  # 列表只剩 1 条
        self.assertEqual(window.word_list.count(), 1)
        window.export_btn.click()
        self.assertEqual(len(self.read_csv(out)) - 1, 2)    # 导出仍是全部 2 条
        self.assertIn("已导出 2 个词条", window.status.text())
        self.assertEqual(window.status.toolTip(), str(out))

    def test_cancel_writes_nothing(self):
        self.store.add("time", "n. 时间")
        window = VocabularyWindow(self.store, fetcher=no_fetch, ask_save_path=lambda: "")
        before = window.status.text()
        window.export_btn.click()
        self.assertEqual(window.status.text(), before)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["words.db"])

    def test_error_is_shown_not_raised(self):
        self.store.add("time", "n. 时间")
        window = VocabularyWindow(self.store, fetcher=no_fetch,
                                  ask_save_path=lambda: str(self.dir / "x.csv"))
        with mock.patch("vocabulary_ui.export_vocabulary", side_effect=PermissionError("被占用")):
            window.export_btn.click()
        self.assertIn("导出失败", window.status.text())


if __name__ == "__main__":
    unittest.main()
