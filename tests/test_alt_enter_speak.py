"""Alt+Enter 朗读英文单词: 划词弹窗、翻译面板、词库窗口三处。

用户要求: 只念英文单词, 中文不念。所有用例把 TTSEngine 换成 mock, 不出声;
弹窗的全局热键用 mock 对象注入, 不向系统注册真实热键。
"""
import os
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import QObject, Qt, pyqtSignal
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from tests.test_vocabulary import StoreCase, no_fetch
from tests.test_vocabulary_speak import LegacyMixin
from global_hotkey import GlobalHotkey, _SPEAK_HOTKEY_ID
from panel_ui import TranslatePanel
from popup_ui import TranslatePopup
from vocabulary_entry import speakable_word
from vocabulary_ui import VocabularyWindow

_APP = QApplication.instance() or QApplication([])


def spoken(tts):
    return [c.args[0] for c in tts.return_value.speak.call_args_list]


class TestSpeakableWord(unittest.TestCase):
    def test_rules(self):
        cases = [
            ("time", "n. 时间", "time"),                 # 英译中: 念原文
            ("  Hello! ", "", "Hello"),                 # 选区边缘标点去掉
            ("时间", "time; hour", "time"),             # 中译英: 念译文第一个义项
            ("时间", "时光", ""),                        # 两边都是中文: 不念
            ("hello, world", "你好，世界", ""),           # 短语: 不截成 hello
            ("今天天气很好", "The weather is nice today", ""),  # 译文是句子: 不念
            ("", "", ""),
        ]
        for source, translation, want in cases:
            with self.subTest(source=source):
                self.assertEqual(speakable_word(source, translation), want)


class FakeHotkey(QObject):
    activated = pyqtSignal()

    def __init__(self, ok=True):
        super().__init__()
        self.ok = ok
        self.calls = []
        self.error = "Alt+Enter 注册失败"

    def start(self):
        self.calls.append("start")
        return self.ok

    def stop(self):
        self.calls.append("stop")


class TestPopup(StoreCase):
    def popup(self, hotkey):
        p = TranslatePopup(vocabulary=self.store, speak_hotkey=hotkey)
        p._position_near_cursor = lambda x, y: None
        return p

    def test_hotkey_only_registered_while_visible(self):
        hk = FakeHotkey()
        p = self.popup(hk)
        self.assertEqual(hk.calls, [])                  # 构造时不抢系统热键
        p.show_result("time", "n. 时间", "百度", 0, 0)
        self.assertEqual(hk.calls, ["start"])
        p.hide_popup()
        self.assertEqual(hk.calls, ["start", "stop"])   # 隐藏即还给其他程序

    def test_hotkey_speaks_english_only(self):
        hk = FakeHotkey()
        p = self.popup(hk)
        with mock.patch("popup_ui.TTSEngine") as tts:
            p.show_result("time", "n. 时间", "百度", 0, 0)
            hk.activated.emit()
            p.show_result("时间", "time; hour", "百度", 0, 0)
            hk.activated.emit()
            p.show_result("今天天气很好", "The weather is nice", "百度", 0, 0)
            hk.activated.emit()
        self.assertEqual(spoken(tts), ["time", "time"])
        self.assertIn("只朗读英文单词", p.translator_label.toolTip())
        p.hide_popup()

    def test_hidden_popup_does_not_speak(self):
        hk = FakeHotkey()
        p = self.popup(hk)
        p._original_text = "time"
        with mock.patch("popup_ui.TTSEngine") as tts:
            hk.activated.emit()
        self.assertEqual(spoken(tts), [])

    def test_hotkey_conflict_keeps_popup_working(self):
        hk = FakeHotkey(ok=False)
        p = self.popup(hk)
        p.show_result("time", "n. 时间", "百度", 0, 0)
        self.assertTrue(p.isVisible())
        p.hide_popup()

    def test_default_popup_has_no_hotkey(self):
        p = TranslatePopup(vocabulary=self.store)
        p._position_near_cursor = lambda x, y: None
        p.show_result("time", "n. 时间", "百度", 0, 0)   # 不注入就不碰热键, 也不报错
        p.hide_popup()


class TestPanel(StoreCase):
    def panel(self, text, result=""):
        p = TranslatePanel(vocabulary=self.store, on_open_vocabulary=lambda: None)
        p._translate = lambda: self.fail("Alt+Enter 不该触发翻译")
        p.input_edit.setPlainText(text)
        p.result_edit.setPlainText(result)
        p.show()
        p.input_edit.setFocus()
        QApplication.processEvents()
        return p

    def press_alt_enter(self, p, key=Qt.Key_Return):
        QTest.keyClick(p.input_edit, key, Qt.AltModifier)
        QApplication.processEvents()

    def test_real_keypress_speaks_word_and_does_not_translate(self):
        p = self.panel("time")
        with mock.patch("panel_ui.TTSEngine") as tts:
            self.press_alt_enter(p)
            self.press_alt_enter(p, Qt.Key_Enter)       # 小键盘回车
        self.assertEqual(spoken(tts), ["time", "time"])
        self.assertEqual(p.input_edit.toPlainText(), "time")   # 没插换行
        p.close()

    def test_chinese_input_speaks_english_translation(self):
        p = self.panel("时间", "time")
        with mock.patch("panel_ui.TTSEngine") as tts:
            self.press_alt_enter(p)
        self.assertEqual(spoken(tts), ["time"])
        p.close()

    def test_sentence_or_chinese_is_silent(self):
        for text, result in (("I love you", "我爱你"), ("时间", "时光"), ("", "")):
            p = self.panel(text, result)
            with mock.patch("panel_ui.TTSEngine") as tts:
                self.press_alt_enter(p)
            self.assertEqual(spoken(tts), [], text)
            if text:
                self.assertIn("只朗读英文单词", p.status.text())
            p.close()

    def test_ime_composing_is_silent(self):
        p = self.panel("time")
        p._ime_composing = True
        with mock.patch("panel_ui.TTSEngine") as tts:
            p._speak_word_hotkey()
        self.assertEqual(spoken(tts), [])
        p.close()

    def test_plain_enter_still_translates(self):
        p = self.panel("time")
        calls = []
        p._translate = lambda: calls.append(1)
        with mock.patch("panel_ui.TTSEngine") as tts:
            QTest.keyClick(p.input_edit, Qt.Key_Return)
        self.assertEqual(calls, [1])
        self.assertEqual(spoken(tts), [])
        p.close()


class TestVocabularyWindow(LegacyMixin, StoreCase):
    def test_alt_enter_speaks_selected_from_list_and_search_box(self):
        self.store.add("time", "n. 时间")
        self.store.add("word", "n. 单词")
        win = VocabularyWindow(self.store, fetcher=no_fetch)
        win.show()
        QApplication.processEvents()
        with mock.patch("vocabulary_ui.TTSEngine") as tts:
            win.search_edit.setFocus()
            win.search_edit.setText("word")
            QTest.keyClick(win.search_edit, Qt.Key_Return, Qt.AltModifier)
            win.search_edit.clear()
            win.word_list.setFocus()
            win.word_list.setCurrentRow(1)
            target = win._entry_word(win.word_list.currentItem())
            QTest.keyClick(win.word_list, Qt.Key_Return, Qt.AltModifier)
        self.assertEqual(spoken(tts), ["word", target])
        win.close()

    def test_entry_without_english_headword_is_silent(self):
        self.legacy("收获", "收成")      # 旧版中文词头, 释义里也没有英文 → 无可读词头
        self.store.invalidate()          # 绕过 add() 直接写库, 缓存要手动作废
        win = VocabularyWindow(self.store, fetcher=no_fetch)
        win.legacy_box.setChecked(True)  # 无词头的旧记录默认隐藏, 勾选后才在列表里
        win.show()
        win.activateWindow()
        QApplication.processEvents()
        win.word_list.setFocus()
        self.assertEqual(win.word_list.count(), 1)
        with mock.patch("vocabulary_ui.TTSEngine") as tts:
            QTest.keyClick(win.word_list, Qt.Key_Return, Qt.AltModifier)
        self.assertEqual(spoken(tts), [])
        self.assertIn("无法朗读", win.status.text())
        win.close()


class TestSpeakHotkeyRegistration(unittest.TestCase):
    def test_label_and_quit_hook_connected_once(self):
        hk = GlobalHotkey(_APP, 0x0D, _SPEAK_HOTKEY_ID, label="Alt+Enter")
        app = mock.Mock()
        hk._app = app
        with mock.patch("global_hotkey.win32gui.RegisterHotKey") as reg, \
                mock.patch("global_hotkey.win32gui.UnregisterHotKey"):
            for _ in range(3):           # 弹窗显示/隐藏三次
                hk.start()
                hk.stop()
        self.assertEqual(hk.label, "Alt+Enter")
        self.assertEqual(reg.call_count, 3)
        self.assertEqual(reg.call_args.args[3], 0x0D)
        self.assertEqual(app.aboutToQuit.connect.call_count, 1)


if __name__ == "__main__":
    unittest.main()
