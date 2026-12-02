"""回归测试: 回车语义 + 边打字边查词库。

用户要求:
1. 翻译面板里按 Enter 直接翻译, Ctrl+Enter 才是换行(与上一版正好相反);
2. 输入单词的过程中(不用按回车)就显示释义, 但只认词库里已经收藏的单词,
   词库没有的词不联网。

这两条都容易在细节上出错, 用测试锁死:
- 输入法组字中的回车是"上屏", 不能当成翻译;
- 空文本按回车应保留默认换行, 不能把用户卡住;
- 动态释义必须只读本地 SQLite, 不发网络请求。
"""
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import QEvent, Qt
from PyQt5.QtGui import QInputMethodEvent, QKeyEvent
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QShortcut

from panel_ui import TranslatePanel
from vocabulary_store import VocabularyStore

_APP = QApplication.instance() or QApplication([])

# 防抖窗口(panel_ui._DYNAMIC_LOOKUP_DELAY_MS)的等待余量
_WAIT_MS = 400


def _key(key, mods=Qt.NoModifier):
    return QKeyEvent(QEvent.KeyPress, key, mods, "")


class _TempStoreCase(unittest.TestCase):
    def setUp(self):
        root = Path("artifacts") / "test-temp"
        root.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=root)
        self.path = Path(self.temp.name) / "words.db"
        self.store = VocabularyStore(self.path)
        self.panel = TranslatePanel(vocabulary=self.store)
        self.calls = []
        self.panel._translate = lambda: self.calls.append("translate")

    def tearDown(self):
        self.panel.deleteLater()
        self.temp.cleanup()

    def _send(self, event):
        return self.panel.eventFilter(self.panel.input_edit, event)

    def _caret_to_end(self):
        """setPlainText 会把光标挪到文档开头; 真实打字时它在末尾, 换行才能插对位置。"""
        from PyQt5.QtGui import QTextCursor

        cursor = self.panel.input_edit.textCursor()
        cursor.movePosition(QTextCursor.End)
        self.panel.input_edit.setTextCursor(cursor)

    def _enter(self, mods=Qt.NoModifier):
        return _key(Qt.Key_Return, mods)


class EnterKeyTests(_TempStoreCase):
    def test_enter_translates(self):
        self.panel.input_edit.setPlainText("hello")
        self.assertTrue(self._send(self._enter()), "回车应被输入框消费掉")
        self.assertEqual(self.calls, ["translate"])

    def test_numpad_enter_translates_too(self):
        self.panel.input_edit.setPlainText("hello")
        self.assertTrue(self._send(_key(Qt.Key_Enter)))
        self.assertEqual(self.calls, ["translate"])

    def test_ctrl_enter_inserts_newline_instead_of_translating(self):
        self.panel.input_edit.setPlainText("hello")
        self._caret_to_end()
        self.assertTrue(self._send(self._enter(Qt.ControlModifier)))
        self.assertEqual(self.calls, [], "Ctrl+Enter 不应触发翻译")
        self.assertEqual(self.panel.input_edit.toPlainText(), "hello\n",
                         "Ctrl+Enter 必须在光标处插入换行")

    def test_ctrl_enter_creates_second_paragraph(self):
        self.panel.input_edit.setPlainText("line1")
        self._caret_to_end()
        self._send(self._enter(Qt.ControlModifier))
        self._send(self._enter(Qt.ControlModifier))
        self.assertEqual(self.panel.input_edit.document().blockCount(), 3)

    def test_shift_enter_is_soft_break(self):
        """Shift+Enter 交给 QTextEdit 默认处理, 不翻译也不吞键。"""
        self.panel.input_edit.setPlainText("hello")
        self.assertFalse(self._send(self._enter(Qt.ShiftModifier)))
        self.assertEqual(self.calls, [])

    def test_enter_on_empty_input_keeps_default_behavior(self):
        self.assertFalse(self._send(self._enter()), "空文本回车不该被吞")
        self.assertEqual(self.calls, [])

    def test_enter_is_consumed_while_translation_running(self):
        """翻译中再按回车: 不能叠第二次请求, 也不能往正文里塞换行。"""
        self.panel.input_edit.setPlainText("hello")
        self.panel._busy = True
        self.assertTrue(self._send(self._enter()))
        self.assertEqual(self.calls, [])
        self.assertNotIn("\n", self.panel.input_edit.toPlainText())

    def test_enter_while_ime_composing_does_not_translate(self):
        self.panel.input_edit.setPlainText("ni")
        self._send(QInputMethodEvent("ni", []))       # 组字中
        self.assertFalse(self._send(self._enter()), "组字中的回车属于输入法")
        self.assertEqual(self.calls, [])
        commit = QInputMethodEvent()
        commit.setCommitString("你")
        self._send(commit)                             # 上屏结束
        self.panel.input_edit.setPlainText("hello")
        self.assertTrue(self._send(self._enter()))
        self.assertEqual(self.calls, ["translate"])

    def test_no_ctrl_enter_shortcut_left(self):
        # 面板上唯一允许的快捷键是 Alt+Enter 朗读; Enter/Ctrl+Enter 一旦做成 QShortcut
        # 就会抢走输入框的翻译/换行(见 panel_ui 注释)
        keys = {sc.key().toString() for sc in self.panel.findChildren(QShortcut)}
        self.assertEqual(keys, {"Alt+Return", "Alt+Enter"},
                         "面板级 Ctrl+Enter 快捷键必须移除, 否则与换行冲突")

    def test_labels_advertise_new_keys(self):
        self.assertIn("Enter", self.panel.translate_btn.text())
        self.assertNotIn("Ctrl", self.panel.translate_btn.text())
        self.assertIn("Ctrl+Enter", self.panel.input_edit.placeholderText())

    def test_button_label_restored_after_translation(self):
        self.panel._finish()
        self.assertNotIn("Ctrl", self.panel.translate_btn.text())


class DynamicLookupTests(_TempStoreCase):
    def test_shows_meaning_for_word_in_vocabulary(self):
        self.store.add("hello", "int. 喂\nn. 表示问候", "百度翻译")
        self.panel.input_edit.setPlainText("Hello")
        QTest.qWait(_WAIT_MS)
        self.assertIn("表示问候", self.panel.result_edit.toPlainText())
        self.assertIn("词库", self.panel.status.text())

    def test_case_and_punctuation_insensitive(self):
        self.store.add("hello", "int. 喂", "百度翻译")
        self.panel.input_edit.setPlainText("  hello!  ")
        QTest.qWait(_WAIT_MS)
        self.assertIn("喂", self.panel.result_edit.toPlainText())

    def test_word_missing_from_vocabulary_stays_blank_and_offline(self):
        self.panel.input_edit.setPlainText("world")
        QTest.qWait(_WAIT_MS)
        self.assertEqual(self.panel.result_edit.toPlainText(), "")
        self.assertIsNone(self.panel._translator, "动态阶段不许创建翻译器")
        self.assertFalse(self.panel._busy, "动态阶段不许发起联网请求")
        self.assertIn("Enter", self.panel.status.text())

    def test_sentence_does_not_trigger_dynamic_lookup(self):
        self.store.add("hello", "int. 喂", "百度翻译")
        self.panel.input_edit.setPlainText("hello world")
        QTest.qWait(_WAIT_MS)
        self.assertEqual(self.panel.result_edit.toPlainText(), "")

    def test_result_cleared_when_typing_continues(self):
        self.store.add("hello", "int. 喂", "百度翻译")
        self.panel.input_edit.setPlainText("Hello")
        QTest.qWait(_WAIT_MS)
        self.assertIn("喂", self.panel.result_edit.toPlainText())
        self.panel.input_edit.setPlainText("Hell")
        self.assertEqual(self.panel.result_edit.toPlainText(), "")

    def test_debounce_does_not_lookup_every_keystroke(self):
        """连续敲键只在停顿后查一次词库, 不是每个字符一次。"""
        self.store.add("hello", "int. 喂", "百度翻译")
        calls = []
        real = self.store.lookup
        self.store.lookup = lambda word: calls.append(word) or real(word)
        for text in ("h", "he", "hel", "hell", "hello"):
            self.panel.input_edit.setPlainText(text)
        QTest.qWait(_WAIT_MS)
        self.assertEqual(calls, ["hello"])

    def test_stale_missing_hint_cleared_when_word_becomes_sentence(self):
        """打完单词又接着打空格时, 上一条"词库中没有…"必须撤掉, 不能挂在状态栏里。"""
        self.panel.input_edit.setPlainText("world")
        QTest.qWait(_WAIT_MS)
        self.assertIn("词库中没有", self.panel.status.text())
        self.panel.input_edit.setPlainText("world peace")
        QTest.qWait(_WAIT_MS)
        self.assertEqual(self.panel.status.text(), "")

    def test_dynamic_flag_cleared_when_translation_starts(self):
        """翻译一开始就接管状态栏, 之后的打字不许再清它。"""
        self.panel.input_edit.setPlainText("world")
        QTest.qWait(_WAIT_MS)
        self.assertTrue(self.panel._dynamic_status)
        self.panel._work = lambda *args: None       # 不真的联网
        TranslatePanel._translate(self.panel)       # 实例上的记录器把真方法盖住了, 这里显式调真方法
        self.assertFalse(self.panel._dynamic_status)
        self.panel._finish()

    def test_non_dynamic_status_is_not_cleared(self):
        """不是动态提示写的状态(引擎名/错误), 打字不能清。"""
        self.panel.status.setText("— 百度翻译")
        self.panel.input_edit.setPlainText("world peace")
        QTest.qWait(_WAIT_MS)
        self.assertEqual(self.panel.status.text(), "— 百度翻译")

    def test_store_errors_do_not_crash_typing(self):
        from unittest import mock
        self.panel.input_edit.setPlainText("hello")
        with mock.patch.object(self.store, "lookup", side_effect=RuntimeError("库坏了")):
            QTest.qWait(_WAIT_MS)
        self.assertEqual(self.panel.result_edit.toPlainText(), "")


class RealKeyDispatchTests(_TempStoreCase):
    """直接调 eventFilter 只能证明判断逻辑对; 这里让 Qt 真正把按键投递进来。"""

    def test_qt_routes_enter_into_translate(self):
        self.panel.show()
        self.panel.input_edit.setFocus()
        self.panel.input_edit.setPlainText("hello")
        QTest.qWait(50)
        QTest.keyClick(self.panel.input_edit, Qt.Key_Return)
        self.assertEqual(self.calls, ["translate"])
        self.assertEqual(self.panel.input_edit.toPlainText(), "hello",
                         "翻译用的回车不能再往正文里插换行")

    def test_qt_routes_ctrl_enter_into_newline(self):
        self.panel.show()
        self.panel.input_edit.setFocus()
        self.panel.input_edit.setPlainText("hello")
        self._caret_to_end()
        QTest.qWait(50)
        QTest.keyClick(self.panel.input_edit, Qt.Key_Return, Qt.ControlModifier)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.panel.input_edit.toPlainText(), "hello\n")


class StoreLookupTests(unittest.TestCase):
    def setUp(self):
        root = Path("artifacts") / "test-temp"
        root.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=root)
        self.store = VocabularyStore(Path(self.temp.name) / "words.db")

    def tearDown(self):
        self.temp.cleanup()

    def test_lookup_returns_entry_case_insensitively(self):
        self.store.add("Time", "n. 时间", "百度翻译")
        entry = self.store.lookup("time")
        self.assertIsNotNone(entry)
        self.assertEqual(entry["meaning"], "n. 时间")
        self.assertEqual(entry["word"], "Time")

    def test_lookup_missing_returns_none(self):
        self.assertIsNone(self.store.lookup("nothing"))

    def test_lookup_rejects_non_word(self):
        self.store.add("time", "n. 时间", "百度翻译")
        self.assertIsNone(self.store.lookup("time passes"))
        self.assertIsNone(self.store.lookup(""))
        self.assertIsNone(self.store.lookup("时间"))


if __name__ == "__main__":
    unittest.main()
