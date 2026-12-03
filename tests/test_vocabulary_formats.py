"""多格式导出 + 导入: 往返测试锁死 JSON / CSV 格式, 合并规则按「保留本地、只补空字段」。

全部用隔离临时词库, 不碰用户数据, 不弹真实对话框。
"""
import csv
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from PyQt5.QtWidgets import QApplication

from vocabulary_store import VocabularyStore
from vocabulary_export import FORMATS, JSON_FORMAT, export_vocabulary, render_markdown, render_html, file_filter
from vocabulary_import import ImportFormatError, import_vocabulary, parse_csv, parse_json
from vocabulary_ui import VocabularyWindow, with_format_suffix

_APP = QApplication.instance() or QApplication([])

TRICKY_MEANING = "n. 时间; 次\nvt. =安排 <b>时间</b> | *重点*"


def no_fetch(word):
    return None


class FormatCase(unittest.TestCase):
    def setUp(self):
        root = Path("artifacts") / "test-temp"
        root.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=root)
        self.dir = Path(self.temp.name)
        self.store = VocabularyStore(self.dir / "words.db")

    def tearDown(self):
        self.temp.cleanup()

    def new_store(self, name="other.db"):
        return VocabularyStore(self.dir / name)

    def fill(self, store):
        store.add("time", TRICKY_MEANING, "百度翻译")
        store.add("word", "n. 单词")
        store.set_example("time", "Time flies.", "光阴似箭。")
        with store._connection() as db:   # 旧版中文词头, 导入必须原样还原
            db.execute("INSERT INTO vocabulary (word_key, word, meaning, engine, created_at) "
                       "VALUES ('收获', '收获', 'harvest; gain', '', '2026-01-01T08:00:00')")
        store.invalidate()

    @staticmethod
    def snapshot(store):
        return sorted((e["word_key"], e["word"], e["meaning"], e["example"],
                       e["example_translation"], e["engine"], e["created_at"]) for e in store.search())


class TestExportFormats(FormatCase):
    def test_every_format_writes_a_file_with_all_entries(self):
        self.fill(self.store)
        for suffix in FORMATS:
            with self.subTest(suffix=suffix):
                out = self.dir / f"all{suffix}"
                self.assertEqual(export_vocabulary(self.store, out), 3)
                self.assertGreater(out.stat().st_size, 0)
        self.assertEqual([p.name for p in self.dir.iterdir() if p.suffix == ".tmp"], [])

    def test_unknown_suffix_is_rejected_without_writing(self):
        self.store.add("time", "n. 时间")
        out = self.dir / "words.pdf"
        with self.assertRaises(ValueError):
            export_vocabulary(self.store, out)
        self.assertFalse(out.exists())

    def test_json_is_versioned_lossless_and_without_bom(self):
        self.fill(self.store)
        out = self.dir / "sync.json"
        export_vocabulary(self.store, out)
        raw = out.read_bytes()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
        doc = json.loads(raw.decode("utf-8"))
        self.assertEqual((doc["format"], doc["version"], doc["count"]), (JSON_FORMAT, 1, 3))
        by_id = {e["id"]: e for e in doc["entries"]}
        self.assertEqual(by_id["收获"]["word"], "收获")          # 原值, 不是展示用的 harvest
        self.assertEqual(by_id["time"]["meaning"], TRICKY_MEANING)
        self.assertEqual(by_id["time"]["updated_at"], by_id["time"]["created_at"])
        self.assertIn("时间", raw.decode("utf-8"))                # ensure_ascii=False, 中文可读

    def test_xlsx_has_styled_header_frozen_row_and_text_cells(self):
        from openpyxl import load_workbook
        self.store.add("time", "=1+1")                           # 公式样子的释义
        out = self.dir / "book.xlsx"
        export_vocabulary(self.store, out)
        ws = load_workbook(out).active
        self.assertEqual([c.value for c in ws[1]], ["序号", "单词", "释义", "例句", "例句译文", "收藏时间"])
        self.assertTrue(ws["A1"].font.bold)
        self.assertEqual(ws.freeze_panes, "A2")
        self.assertEqual(ws["C2"].value, "=1+1")
        self.assertEqual(ws["C2"].data_type, "s")                # 文本, 不是公式

    def test_html_escapes_meaning_and_has_no_script(self):
        self.store.add("time", "<script>alert(1)</script>")
        out = self.dir / "book.html"
        export_vocabulary(self.store, out)
        html = out.read_text(encoding="utf-8")
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("共 1 个词条", html)

    def test_markdown_one_bullet_per_meaning_line_and_escaped(self):
        md = render_markdown([("time", "n. 时间\n- *强调* | 表格", "Time flies.", "光阴似箭。",
                               "2026-12-03T10:00:00")])
        self.assertIn("## 1. time", md)
        self.assertIn("- n. 时间", md)
        self.assertIn("- \\- \\*强调\\* \\| 表格", md)
        self.assertIn("> *Time flies.*", md)
        self.assertIn("收藏于 2026-12-03", md)

    def test_separator_line_splits_groups_instead_of_becoming_an_item(self):
        rows = [("overdue", "adj. 过期的\n————\n逾期的", "", "", "")]
        md = render_markdown(rows)
        self.assertNotIn("————", md)
        self.assertIn("- adj. 过期的\n\n- 逾期的", md)
        html = render_html(rows)
        self.assertNotIn("————", html)
        self.assertEqual(html.count('<ul class="meaning">'), 2)

    def test_anki_tsv_one_line_per_card(self):
        self.fill(self.store)
        out = self.dir / "cards.tsv"
        export_vocabulary(self.store, out)
        lines = out.read_text(encoding="utf-8").splitlines()
        cards = [line for line in lines if not line.startswith("#")]
        self.assertEqual(len(cards), 3)                          # 多行释义没把一张卡拆成两行
        self.assertTrue(all(line.count("\t") == 2 for line in cards))
        time_card = next(line for line in cards if line.startswith("time\t"))
        self.assertIn("<br>", time_card)
        self.assertIn("<i>Time flies.</i>", time_card)


class TestRoundTrip(FormatCase):
    def test_json_round_trip_restores_every_field(self):
        self.fill(self.store)
        out = self.dir / "sync.json"
        export_vocabulary(self.store, out)
        target = self.new_store()
        result = import_vocabulary(target, out)
        self.assertEqual(result, {"added": 3, "filled": 0, "unchanged": 0, "skipped": 0})
        self.assertEqual(self.snapshot(target), self.snapshot(self.store))

    def test_csv_round_trip_keeps_reading_fields(self):
        self.fill(self.store)
        self.store.add("equal", "=SUM(A1)")                      # 导出加 ' 前缀, 导入要去掉
        out = self.dir / "book.csv"
        export_vocabulary(self.store, out)
        target = self.new_store()
        result = import_vocabulary(target, out)
        self.assertEqual(result["added"], 4)
        by_key = {e["word_key"]: e for e in target.search()}
        self.assertEqual(by_key["time"]["meaning"], TRICKY_MEANING)
        self.assertEqual(by_key["time"]["example"], "Time flies.")
        self.assertEqual(by_key["equal"]["meaning"], "=SUM(A1)")
        self.assertIn("harvest", by_key)                         # CSV 是展示形态: 旧词条变成英文词头

    def test_reimporting_own_export_changes_nothing(self):
        self.fill(self.store)
        before = self.snapshot(self.store)
        for name in ("a.json", "a.csv"):
            with self.subTest(name=name):
                export_vocabulary(self.store, self.dir / name)
                result = import_vocabulary(self.store, self.dir / name)
                self.assertEqual((result["added"], result["filled"]), (0, 0))
                self.assertEqual(self.snapshot(self.store), before)


class TestMergeRule(FormatCase):
    def write_json(self, entries, **extra):
        doc = {"format": JSON_FORMAT, "version": 1, "entries": entries, **extra}
        out = self.dir / "in.json"
        out.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        return out

    def test_local_meaning_wins_and_empty_example_is_filled(self):
        self.store.add("time", "本地释义")
        out = self.write_json([{"word": "time", "meaning": "文件释义", "example": "Time flies.",
                                "example_translation": "光阴似箭。", "created_at": "2020-01-01T00:00:00"}])
        result = import_vocabulary(self.store, out)
        self.assertEqual((result["filled"], result["added"]), (1, 0))
        entry = self.store.search()[0]
        self.assertEqual(entry["meaning"], "本地释义")
        self.assertEqual((entry["example"], entry["example_translation"]), ("Time flies.", "光阴似箭。"))
        self.assertNotEqual(entry["created_at"], "2020-01-01T00:00:00")   # 本地收藏时间也保留

    def test_local_example_is_not_overwritten(self):
        self.store.add("time", "n. 时间")
        self.store.set_example("time", "Local sentence.", "本地译文")
        out = self.write_json([{"word": "time", "meaning": "x", "example": "File sentence.",
                                "example_translation": "文件译文"}])
        self.assertEqual(import_vocabulary(self.store, out)["unchanged"], 1)
        self.assertEqual(self.store.search()[0]["example"], "Local sentence.")

    def test_missing_translation_only_filled_for_same_sentence(self):
        self.store.add("time", "n. 时间")
        self.store.add("word", "n. 单词")
        self.store.set_example("time", "Time flies.")
        self.store.set_example("word", "A word.")
        out = self.write_json([
            {"word": "time", "meaning": "x", "example": "Time flies.", "example_translation": "光阴似箭。"},
            {"word": "word", "meaning": "x", "example": "Other.", "example_translation": "别的句子"},
        ])
        import_vocabulary(self.store, out)
        by_key = {e["word_key"]: e for e in self.store.search()}
        self.assertEqual(by_key["time"]["example_translation"], "光阴似箭。")
        self.assertEqual(by_key["word"]["example_translation"], "")   # 不把别句的译文配上来

    def test_local_only_words_are_kept(self):
        self.store.add("keep", "本地独有")
        import_vocabulary(self.store, self.write_json([{"word": "new", "meaning": "新词"}]))
        self.assertEqual({e["word_key"] for e in self.store.search()}, {"keep", "new"})

    def test_csv_display_word_matches_local_legacy_entry(self):
        with self.store._connection() as db:
            db.execute("INSERT INTO vocabulary (word_key, word, meaning, engine, created_at) "
                       "VALUES ('收获', '收获', 'harvest; gain', '', '2026-01-01T08:00:00')")
        self.store.invalidate()
        out = self.dir / "in.csv"
        out.write_text("单词,释义\nharvest,收获\n", encoding="utf-8-sig")
        result = import_vocabulary(self.store, out)
        self.assertEqual((result["added"], result["unchanged"]), (0, 1))
        self.assertEqual(len(self.store.search()), 1)

    def test_bad_rows_are_skipped_not_fatal(self):
        out = self.write_json([
            {"word": "good", "meaning": "好"},
            {"word": "", "meaning": "缺词头"},
            {"word": "nomeaning", "meaning": ""},
            {"word": 123, "meaning": "不是文本"},
            "not an object",
            {"word": "good", "meaning": "重复"},
            {"word": "x" * 10, "meaning": "m" * 5000},
        ])
        result = import_vocabulary(self.store, out)
        self.assertEqual((result["added"], result["skipped"]), (1, 6))

    def test_timezone_and_bad_timestamp_are_normalised(self):
        items, _ = parse_json(json.dumps({"format": JSON_FORMAT, "version": 1, "entries": [
            {"word": "a", "meaning": "甲", "created_at": "2026-12-03T02:00:00+00:00"},
            {"word": "b", "meaning": "乙", "created_at": "昨天"},
        ]}).encode())
        for item in items:
            self.assertRegex(item["created_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d$")

    def test_failed_write_rolls_back_whole_batch(self):
        out = self.write_json([{"word": "a", "meaning": "甲"}, {"word": "b", "meaning": "乙"}])
        real = self.store._connection

        def failing():
            ctx = real()
            db = ctx.__enter__()
            calls = {"n": 0}
            original = db.execute

            class Proxy:
                def __getattr__(self, name):
                    return getattr(db, name)

                def execute(self, sql, *args):
                    if sql.startswith("INSERT"):
                        calls["n"] += 1
                        if calls["n"] == 2:
                            raise RuntimeError("磁盘满")
                    return original(sql, *args)

            class Ctx:
                def __enter__(self):
                    return Proxy()

                def __exit__(self, *exc):
                    return ctx.__exit__(*exc)
            return Ctx()

        with mock.patch.object(self.store, "_connection", failing):
            with self.assertRaises(RuntimeError):
                import_vocabulary(self.store, out)
        self.assertEqual(self.store.search(), [])                # 第一条也被回滚


class TestRejectedFiles(FormatCase):
    def test_foreign_or_future_json_is_rejected(self):
        for doc, message in (({"entries": []}, "不是翻译助手"),
                             ({"format": JSON_FORMAT, "version": 99, "entries": []}, "更新版本"),
                             ({"format": JSON_FORMAT, "version": 1}, "entries")):
            with self.subTest(message=message):
                with self.assertRaisesRegex(ImportFormatError, message):
                    parse_json(json.dumps(doc).encode())
        with self.assertRaises(ImportFormatError):
            parse_json(b"{not json")

    def test_csv_without_required_header_is_rejected(self):
        with self.assertRaisesRegex(ImportFormatError, "表头"):
            parse_csv("time,时间\n".encode("utf-8"))

    def test_gbk_csv_from_excel_is_accepted(self):
        items, skipped = parse_csv("单词,释义\ntime,时间\n".encode("gbk"))
        self.assertEqual(([i["meaning"] for i in items], skipped), (["时间"], 0))

    def test_csv_skips_non_english_words(self):
        items, skipped = parse_csv("单词,释义\n时间,time\nhello world,你好\nok,好\n".encode("utf-8"))
        self.assertEqual(([i["word"] for i in items], skipped), (["ok"], 2))

    def test_unsupported_suffix_and_oversized_file(self):
        bad = self.dir / "a.xlsx"
        bad.write_bytes(b"x")
        with self.assertRaisesRegex(ImportFormatError, "只支持"):
            import_vocabulary(self.store, bad)
        big = self.dir / "big.json"
        big.write_bytes(b"x")
        with mock.patch("vocabulary_import.MAX_FILE_BYTES", 0):
            with self.assertRaisesRegex(ImportFormatError, "20MB"):
                import_vocabulary(self.store, big)


class TestWindow(FormatCase):
    def test_import_button_merges_and_reports(self):
        self.store.add("time", "本地释义")
        source = self.new_store()
        self.fill(source)
        out = self.dir / "sync.json"
        export_vocabulary(source, out)
        window = VocabularyWindow(self.store, fetcher=no_fetch, ask_open_path=lambda: str(out))
        window.import_btn.click()
        self.assertIn("新增 2 个", window.status.text())
        self.assertIn("补充例句 1 个", window.status.text())
        self.assertEqual(window.status.toolTip(), str(out))
        self.assertEqual(self.store.lookup("time")["meaning"], "本地释义")
        self.assertEqual(window.word_list.count(), 3)   # 收获 有英文词头 harvest, 默认视图可见

    def test_import_cancel_and_error(self):
        window = VocabularyWindow(self.store, fetcher=no_fetch, ask_open_path=lambda: "")
        before = window.status.text()
        window.import_btn.click()
        self.assertEqual(window.status.text(), before)
        bad = self.dir / "bad.json"
        bad.write_text("{}", encoding="utf-8")
        window = VocabularyWindow(self.store, fetcher=no_fetch, ask_open_path=lambda: str(bad))
        window.import_btn.click()
        self.assertIn("导入失败", window.status.text())

    def test_export_button_writes_chosen_format(self):
        self.store.add("time", "n. 时间")
        out = self.dir / "book.html"
        window = VocabularyWindow(self.store, fetcher=no_fetch, ask_save_path=lambda: str(out))
        window.export_btn.click()
        self.assertIn("<!DOCTYPE html>", out.read_text(encoding="utf-8"))

    def test_missing_openpyxl_is_reported_not_raised(self):
        self.store.add("time", "n. 时间")
        out = self.dir / "book.xlsx"
        window = VocabularyWindow(self.store, fetcher=no_fetch, ask_save_path=lambda: str(out))
        with mock.patch.dict("sys.modules", {"openpyxl": None}):    # None 让 import 抛 ImportError
            window.export_btn.click()
        self.assertIn("缺少 openpyxl", window.status.text())
        self.assertFalse(out.exists())

    def test_suffix_follows_chosen_filter_when_missing(self):
        md_filter = next(f for f in file_filter().split(";;") if "*.md" in f)
        self.assertEqual(with_format_suffix("C:/x/book", md_filter), "C:/x/book.md")
        self.assertEqual(with_format_suffix("C:/x/book.json", md_filter), "C:/x/book.json")
        self.assertEqual(with_format_suffix("", md_filter), "")


if __name__ == "__main__":
    unittest.main()
