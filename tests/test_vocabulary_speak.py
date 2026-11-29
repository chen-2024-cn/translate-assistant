"""词库点击朗读: 点单词发声、独立朗读按钮、程序化选中不发声。

所有用例都把 TTSEngine 换成 mock, 不真的调 SAPI, 因此可以在无声环境跑。
"""
import sqlite3
from contextlib import closing
from unittest import mock

from PyQt5.QtWidgets import QApplication

from tests.test_vocabulary import StoreCase, no_fetch
from vocabulary_ui import VocabularyWindow
from panel_ui import TranslatePanel

_APP = QApplication.instance() or QApplication([])


class LegacyMixin:
    """直接插旧格式记录, 绕过 add() 的英文词头校验。"""

    def legacy(self, word, meaning):
        self.store.search()  # 触发建表
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO vocabulary (word_key, word, meaning, engine, created_at) "
                       "VALUES (?,?,?,?,?)",
                       (word, word, meaning, "百度", "2026-01-01"))


class TestVocabularyClickSpeak(LegacyMixin, StoreCase):
    def window(self):
        win = VocabularyWindow(self.store, fetcher=no_fetch)
        win.refresh()
        return win

    def test_click_speaks_english_headword(self):
        self.store.add("time", "n. 时间")
        win = self.window()
        with mock.patch("vocabulary_ui.TTSEngine") as tts:
            win.word_list.itemClicked.emit(win.word_list.item(0))
        self.assertEqual([c.args[0] for c in tts.return_value.speak.call_args_list], ["time"])
        win.close()

    def test_click_same_word_twice_speaks_twice(self):
        """itemClicked 对已选中项仍会触发, 这是能反复听的前提。"""
        self.store.add("time", "n. 时间")
        win = self.window()
        item = win.word_list.item(0)
        with mock.patch("vocabulary_ui.TTSEngine") as tts:
            win.word_list.itemClicked.emit(item)
            win.word_list.itemClicked.emit(item)
        self.assertEqual(tts.return_value.speak.call_count, 2)
        win.close()

    def test_programmatic_selection_and_search_do_not_speak(self):
        """刷新、搜索、键盘改选中都不该出声, 否则每敲一个字就念一次。"""
        self.store.add("time", "n. 时间")
        self.store.add("apple", "n. 苹果")
        win = self.window()
        with mock.patch("vocabulary_ui.TTSEngine") as tts:
            win.search_edit.setText("app")
            win.search_edit.setText("")
            win.refresh()
            win.word_list.setCurrentRow(1)
            win.legacy_box.setChecked(False)
        self.assertFalse(tts.return_value.speak.called)
        win.close()

    def test_legacy_without_english_headword_not_spoken(self):
        self.legacy("旧记录", "There is no single translation")
        win = self.window()
        win.legacy_box.setChecked(True)
        self.assertEqual(win.word_list.count(), 1)
        with mock.patch("vocabulary_ui.TTSEngine") as tts:
            win.word_list.itemClicked.emit(win.word_list.item(0))
        self.assertFalse(tts.return_value.speak.called)
        self.assertIn("无法朗读", win.status.text())
        win.close()

    def test_legacy_with_english_headword_spoken(self):
        self.legacy("收获", "harvest; gain")
        win = self.window()
        with mock.patch("vocabulary_ui.TTSEngine") as tts:
            win.word_list.itemClicked.emit(win.word_list.item(0))
        self.assertEqual([c.args[0] for c in tts.return_value.speak.call_args_list], ["harvest"])
        win.close()

    def test_speak_button_speaks_selected_word(self):
        self.store.add("time", "n. 时间")
        win = self.window()
        with mock.patch("vocabulary_ui.TTSEngine") as tts:
            win.speak_btn.click()
        self.assertEqual([c.args[0] for c in tts.return_value.speak.call_args_list], ["time"])
        win.close()

    def test_speak_button_disabled_without_usable_selection(self):
        win = VocabularyWindow(self.store)
        win.refresh()
        self.assertFalse(win.speak_btn.isEnabled())
        win.close()

        self.legacy("旧记录", "There is no single translation")
        win = self.window()
        win.legacy_box.setChecked(True)
        self.assertFalse(win.speak_btn.isEnabled())
        win.close()

    def test_speak_example_after_fetch_speaks(self):
        """例句刚取回后点"朗读例句"必须发声: 回归 data() 返回副本、改副本不写回 item 的 bug。"""
        self.store.add("time", "n. 时间")
        win = self.window()
        win._on_example_ready("time", {"sentence": "Time flies.", "translation": "时光飞逝。"})
        with mock.patch("vocabulary_ui.TTSEngine") as tts:
            win.speak_example_btn.click()
        self.assertEqual([c.args[0] for c in tts.return_value.speak.call_args_list],
                         ["Time flies."])
        win.close()


class TestPanelSpeakKept(StoreCase):
    def test_panel_speak_buttons_still_work(self):
        """新增功能不得动原有朗读按钮的行为。"""
        panel = TranslatePanel(self.store)
        panel.input_edit.setPlainText("hello")
        panel.result_edit.setPlainText("你好")
        with mock.patch("panel_ui.TTSEngine") as tts:
            panel.speak_input_btn.click()
            panel.speak_result_btn.click()
        self.assertEqual([c.args[0] for c in tts.return_value.speak.call_args_list],
                         ["hello", "你好"])
        panel.close()
