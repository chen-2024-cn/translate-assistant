"""词库例句: 解析/取例句/入库迁移/详情展示/只在点击时朗读。

所有用例都把网络调用和 TTSEngine 换成 mock 或注入的假函数, 不真的发请求、不出声。
"""
import sqlite3
from contextlib import closing
from pathlib import Path
import tempfile
import time
import unittest
from unittest import mock

from PyQt5.QtCore import QEventLoop, QTimer
from PyQt5.QtWidgets import QApplication

from tests.test_vocabulary import StoreCase
from translator.example_sentence import lookup_example, parse_example
from vocabulary_store import VocabularyStore
from vocabulary_ui import VocabularyWindow

_APP = QApplication.instance() or QApplication([])


def wait_signal(signal, timeout_ms=3000, trigger=None):
    """等一个跨线程信号; 超时返回 False, 让断言给出具体失败而不是挂住。

    trigger 必须在 connect 之后执行: 假 fetcher 几十微秒就返回,
    先触发再连接必然错过信号(这就是本文件第一版测试踩的坑)。
    """
    loop = QEventLoop()
    hit = []
    signal.connect(lambda *args: (hit.append(args), loop.quit()))
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(loop.quit)
    timer.start(timeout_ms)
    if trigger is not None:
        trigger()
    loop.exec_()
    return bool(hit)


class TestParseExample(unittest.TestCase):
    def test_takes_english_sentence_with_translation(self):
        payload = {"blng_sents_part": {"sentence-pair": [
            {"sentence": "It took a long <b>time</b> to finish the work.",
             "sentence-translation": "完成这项工作花了很长时间。"},
        ]}}
        got = parse_example(payload, "time")
        self.assertEqual(got["sentence"], "It took a long time to finish the work.")
        self.assertEqual(got["translation"], "完成这项工作花了很长时间。")

    def test_skips_chinese_sentence_and_sentence_without_word(self):
        payload = {"blng_sents_part": {"sentence-pair": [
            {"sentence": "时间像一头野驴呀,跑起来就不停。", "sentence-translation": "Time runs."},
            {"sentence": "This has nothing to do with it.", "sentence-translation": "无关。"},
            {"sentence": "Time is money.", "sentence-translation": "时间就是金钱。"},
        ]}}
        self.assertEqual(parse_example(payload, "time")["sentence"], "Time is money.")

    def test_matches_word_case_insensitively_as_whole_word(self):
        payload = {"blng_sents_part": {"sentence-pair": [
            {"sentence": "The timer broke.", "sentence-translation": "计时器坏了。"},
            {"sentence": "Time flies.", "sentence-translation": "时光飞逝。"},
        ]}}
        self.assertEqual(parse_example(payload, "TIME")["sentence"], "Time flies.")

    def test_falls_back_to_english_only_part(self):
        payload = {"auth_sents_part": {"sent": [
            {"foreign": "Investors have been betting for some <b>time</b> that the worst is over."},
        ]}}
        got = parse_example(payload, "time")
        self.assertEqual(got["sentence"],
                         "Investors have been betting for some time that the worst is over.")
        self.assertEqual(got["translation"], "")

    def test_prefers_short_complete_sentence_over_long_clause_stack(self):
        """接口返回顺序不代表质量: 长句套从句的排在前面也要让位给 6~16 词的整句。"""
        long_one = ("It works in compression to divert the weight above it out to the sides, "
                    "where the weight is borne by the walls and the load is spread evenly "
                    "across the whole structure.")
        short_one = "Even a hands-free device can divert a driver's attention."
        payload = {"blng_sents_part": {"sentence-pair": [
            {"sentence": long_one, "sentence-translation": "长句。"},
            {"sentence": short_one, "sentence-translation": "短句。"},
        ]}}
        self.assertEqual(parse_example(payload, "divert")["sentence"], short_one)

    def test_prefers_complete_sentence_over_truncated_one(self):
        """接口会把超长例句截断, 截断句没有句末标点, 不该当成好例句。"""
        truncated = ("The list can be filtered, showing only tasks that are due today, "
                     "overdue, high priority, or finished")
        complete = "We stand to lose 10 percent for each week of overdue delivery."
        payload = {"blng_sents_part": {"sentence-pair": [
            {"sentence": truncated, "sentence-translation": "截断。"},
            {"sentence": complete, "sentence-translation": "完整。"},
        ]}}
        self.assertEqual(parse_example(payload, "overdue")["sentence"], complete)

    def test_prefers_plain_sentence_over_quoted_line(self):
        """带引号的台词脱离语境不好理解, 同分时让位给普通陈述句。"""
        quoted = 'He said "this is an obvious mistake" to the whole team.'
        plain = "The obvious choice is to wait for the next train."
        payload = {"blng_sents_part": {"sentence-pair": [
            {"sentence": quoted, "sentence-translation": "台词。"},
            {"sentence": plain, "sentence-translation": "陈述。"},
        ]}}
        self.assertEqual(parse_example(payload, "obvious")["sentence"], plain)

    def test_still_returns_something_when_every_candidate_is_poor(self):
        """全是长句/无标点时也要给一条, 空手而归比句不完美更糟。"""
        only = ("Machine translation engines of the late fifties relied on hand written "
                "rules and dictionaries maintained by teams of linguists")
        payload = {"blng_sents_part": {"sentence-pair": [
            {"sentence": only, "sentence-translation": "唯一。"},
        ]}}
        self.assertEqual(parse_example(payload, "linguists")["sentence"], only)

    def test_short_punchy_sentence_is_not_penalised(self):
        """5 词短句("We then allocate the memory.")是学习者的好例句, 不该被 11 词句子挤掉。"""
        short_one = "He makes unpredictable, arbitrary decisions."
        longer = "The choice of players for the team seemed completely arbitrary."
        payload = {"blng_sents_part": {"sentence-pair": [
            {"sentence": short_one, "sentence-translation": "短。"},
            {"sentence": longer, "sentence-translation": "长。"},
        ]}}
        self.assertEqual(parse_example(payload, "arbitrary")["sentence"], short_one)

    def test_ties_keep_original_order(self):
        a = "The secretary typed the letter this morning."
        b = "A new secretary joined the office last week."
        payload = {"blng_sents_part": {"sentence-pair": [
            {"sentence": a, "sentence-translation": "甲。"},
            {"sentence": b, "sentence-translation": "乙。"},
        ]}}
        self.assertEqual(parse_example(payload, "secretary")["sentence"], a)

    def test_returns_none_for_empty_or_broken_payload(self):
        for payload in ({}, None, {"blng_sents_part": {}},
                        {"blng_sents_part": {"sentence-pair": "oops"}},
                        {"auth_sents_part": {"sent": []}}):
            self.assertIsNone(parse_example(payload, "time"))

    def test_lookup_swallows_network_errors(self):
        with mock.patch("translator.example_sentence.requests.get",
                        side_effect=OSError("boom")):
            self.assertIsNone(lookup_example("time"))

    def test_lookup_swallows_non_json_body(self):
        resp = mock.Mock()
        resp.raise_for_status = mock.Mock()
        resp.json = mock.Mock(side_effect=ValueError("not json"))
        with mock.patch("translator.example_sentence.requests.get", return_value=resp):
            self.assertIsNone(lookup_example("time"))

    def test_lookup_passes_headword_as_query(self):
        resp = mock.Mock()
        resp.raise_for_status = mock.Mock()
        resp.json = mock.Mock(return_value={"blng_sents_part": {"sentence-pair": [
            {"sentence": "Time flies.", "sentence-translation": "时光飞逝。"}]}})
        with mock.patch("translator.example_sentence.requests.get",
                        return_value=resp) as get:
            got = lookup_example(" time ")
        self.assertEqual(got["sentence"], "Time flies.")
        self.assertEqual(get.call_args.kwargs["params"]["q"], "time")

    def test_lookup_rejects_non_word_input(self):
        with mock.patch("translator.example_sentence.requests.get") as get:
            self.assertIsNone(lookup_example("   "))
            self.assertIsNone(lookup_example("这是一句话"))
        self.assertFalse(get.called)


class TestStoreExample(StoreCase):
    def test_new_database_has_example_columns(self):
        self.store.add("time", "n. 时间")
        self.assertEqual(self.store.search()[0]["example"], "")
        self.assertEqual(self.store.search()[0]["example_translation"], "")

    def test_v1_database_migrates_without_losing_rows(self):
        path = Path(self.temp.name) / "legacy.db"
        with closing(sqlite3.connect(str(path))) as db, db:
            db.execute("CREATE TABLE vocabulary (word_key TEXT PRIMARY KEY, "
                       "word TEXT NOT NULL, meaning TEXT NOT NULL, engine TEXT NOT NULL, "
                       "created_at TEXT NOT NULL)")
            db.execute("INSERT INTO vocabulary VALUES ('time','time','n. 时间','百度','2026-01-01')")
            db.execute("PRAGMA user_version = 1")
        store = VocabularyStore(path)
        rows = store.search()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["meaning"], "n. 时间")
        self.assertEqual(rows[0]["example"], "")
        with closing(sqlite3.connect(str(path))) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 2)

    def test_unknown_future_version_still_refused(self):
        path = Path(self.temp.name) / "future.db"
        with closing(sqlite3.connect(str(path))) as db, db:
            db.execute("CREATE TABLE vocabulary (word_key TEXT PRIMARY KEY, "
                       "word TEXT NOT NULL, meaning TEXT NOT NULL, engine TEXT NOT NULL, "
                       "created_at TEXT NOT NULL)")
            db.execute("PRAGMA user_version = 99")
        with self.assertRaises(RuntimeError):
            VocabularyStore(path).search()

    def test_set_example_persists_and_updates_cache(self):
        self.store.add("time", "n. 时间")
        self.store.lookup("time")  # 先让缓存加载
        self.assertTrue(self.store.set_example("time", "Time flies.", "时光飞逝。"))
        self.assertEqual(self.store.lookup("time")["example"], "Time flies.")
        reopened = VocabularyStore(self.path)
        self.assertEqual(reopened.lookup("time")["example_translation"], "时光飞逝。")

    def test_set_example_unknown_word_returns_false(self):
        self.store.add("time", "n. 时间")
        self.assertFalse(self.store.set_example("nosuch", "Time flies.", "时光飞逝。"))

    def test_set_example_does_not_fire_changed(self):
        """例句是详情页局部更新, 广播 changed 会让列表重建、打断用户当前选中。"""
        self.store.add("time", "n. 时间")
        fired = []
        self.store.changed.connect(lambda: fired.append(1))
        self.store.set_example("time", "Time flies.", "时光飞逝。")
        self.assertFalse(fired)


class TestWindowExample(StoreCase):
    def window(self, fetcher=None):
        win = VocabularyWindow(self.store, fetcher=fetcher)
        win.refresh()
        return win

    def test_detail_shows_example_and_translation(self):
        self.store.add("time", "n. 时间")
        self.store.set_example("time", "Time flies.", "时光飞逝。")
        win = self.window(fetcher=lambda w: None)
        text = win.detail_edit.toPlainText()
        self.assertIn("例句:", text)
        self.assertIn("Time flies.", text)
        self.assertIn("时光飞逝。", text)
        self.assertIn("中文释义:\nn. 时间", text)
        win.close()

    def test_speak_example_button_disabled_without_example(self):
        self.store.add("time", "n. 时间")
        win = self.window(fetcher=lambda w: {"sentence": "", "translation": ""})
        self.assertFalse(win.speak_example_btn.isEnabled())
        win.close()

    def test_click_speaks_example_only_once_clicked(self):
        self.store.add("time", "n. 时间")
        self.store.set_example("time", "Time flies.", "时光飞逝。")
        win = self.window(fetcher=lambda w: None)
        with mock.patch("vocabulary_ui.TTSEngine") as tts:
            win.refresh()
            win.word_list.setCurrentRow(0)
            self.assertFalse(tts.return_value.speak.called)
            win.speak_example_btn.click()
        self.assertEqual([c.args[0] for c in tts.return_value.speak.call_args_list],
                         ["Time flies."])
        win.close()

    def test_fetch_runs_in_background_and_lands_in_detail(self):
        self.store.add("time", "n. 时间")
        win = VocabularyWindow(self.store,
                               fetcher=lambda w: {"sentence": "Time flies.", "translation": "时光飞逝。"})
        self.assertTrue(wait_signal(win.example_ready, trigger=win.refresh))
        QApplication.processEvents()
        self.assertIn("Time flies.", win.detail_edit.toPlainText())
        self.assertTrue(win.speak_example_btn.isEnabled())
        self.assertEqual(self.store.lookup("time")["example"], "Time flies.")
        win.close()

    def test_fetch_failure_shows_hint_and_keeps_button_disabled(self):
        self.store.add("time", "n. 时间")
        win = VocabularyWindow(self.store, fetcher=lambda w: None)
        self.assertTrue(wait_signal(win.example_ready, trigger=win.refresh))
        QApplication.processEvents()
        self.assertIn("未找到例句", win.detail_edit.toPlainText())
        self.assertFalse(win.speak_example_btn.isEnabled())
        win.close()

    def test_legacy_entry_without_headword_not_fetched(self):
        self.store.search()
        with closing(sqlite3.connect(str(self.path))) as db, db:
            db.execute("INSERT INTO vocabulary (word_key, word, meaning, engine, created_at) "
                       "VALUES ('旧记录','旧记录','There is no single translation','百度','2026-01-01')")
        called = []
        win = self.window(fetcher=lambda w: called.append(w))
        win.legacy_box.setChecked(True)
        QApplication.processEvents()
        self.assertFalse(called)
        win.close()

    def test_example_is_cache_readable_offline_after_first_fetch(self):
        """第二次打开详情不该再发请求。"""
        self.store.add("time", "n. 时间")
        self.store.set_example("time", "Time flies.", "时光飞逝。")
        called = []
        win = self.window(fetcher=lambda w: called.append(w))
        win.refresh()
        win.word_list.setCurrentRow(0)
        time.sleep(0.2)
        QApplication.processEvents()
        self.assertFalse(called)
        win.close()


if __name__ == "__main__":
    unittest.main()
