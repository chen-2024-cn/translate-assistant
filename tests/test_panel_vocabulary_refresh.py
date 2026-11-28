"""回归测试: 词库变动(收藏/删除)后, 面板里的自动释义要立刻跟上。

场景(用户会真实遇到的):
1. 在面板里打 world, 词库没有 → 提示"词库中没有 world";
   接着在词库窗口收藏 world → 面板应该直接显示释义, 不该要求用户再敲一个字;
2. 反过来, 删掉一个词 → 面板上那条释义必须消失, 不能和"词库中没有"并排挂着;
3. 用户已经按过 Enter 拿到联网翻译 → 结果区属于用户显式要的内容,
   一次收藏动作不能把它悄悄换成本地释义。

这三条都在"信号驱动的一次回调"里, 手测很容易漏掉第 2、3 条, 所以用测试锁死。
"""
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from panel_ui import TranslatePanel
from vocabulary_store import VocabularyStore

_APP = QApplication.instance() or QApplication([])

# 防抖窗口(panel_ui._DYNAMIC_LOOKUP_DELAY_MS = 180)的等待余量
_WAIT_MS = 400


class _Case(unittest.TestCase):
    def setUp(self):
        root = Path("artifacts") / "test-temp"
        root.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=root)
        self.store = VocabularyStore(Path(self.temp.name) / "words.db")
        self.panel = TranslatePanel(vocabulary=self.store)
        # 不联网: 翻译路径留空, 需要时由用例自己驱动 _on_done/_on_failed
        self.panel._work = lambda text, revision: None

    def tearDown(self):
        self.panel.deleteLater()
        self.temp.cleanup()

    def _type(self, text):
        """模拟逐字输入的结果态: setPlainText 会触发 textChanged → 防抖 → 查词。"""
        self.panel.input_edit.setPlainText(text)
        QTest.qWait(_WAIT_MS)

    def _translate_then_finish(self, original, translated, engine="fake"):
        """走真实的 _translate → _on_done 路径, 得到"翻译已完成"的界面状态。"""
        TranslatePanel._translate(self.panel)
        self.panel._on_done(original, translated, engine, self.panel._revision)


class AddRefreshesPanelTests(_Case):
    def test_adding_word_shows_meaning_without_retyping(self):
        self._type("world")
        self.assertEqual(self.panel.result_edit.toPlainText(), "")
        self.assertIn("词库中没有", self.panel.status.text())

        self.store.add("world", "n. 世界; 领域", "百度翻译")

        self.assertEqual(self.panel.result_edit.toPlainText(), "n. 世界; 领域",
                         "收藏之后不该再要求用户改一个字才看得见释义")
        self.assertIn("词库释义", self.panel.status.text())

    def test_refresh_uses_cache_not_a_reload(self):
        """面板先用过一次查词(缓存已热), 收藏后的刷新必须走"就地更新", 不重读整表。"""
        self._type("time")                       # 未命中, 但缓存已加载

        self.store.add("time", "n. 时间", "百度翻译")
        self.assertEqual(self.panel.result_edit.toPlainText(), "n. 时间")

        def boom():
            raise AssertionError("缓存已加载时不该重读整表")

        self.store._connection = boom
        self.assertEqual(self.store.lookup("time")["meaning"], "n. 时间")

    def test_sentence_input_is_not_refreshed(self):
        self._type("hello world")
        self.store.add("hello", "int. 喂", "百度翻译")
        self.assertEqual(self.panel.result_edit.toPlainText(),
                         "", "句子不该因为词库里多了个词就冒出释义")

    def test_empty_input_is_not_refreshed(self):
        self.store.add("hello", "int. 喂", "百度翻译")
        self.assertEqual(self.panel.result_edit.toPlainText(), "")
        self.assertEqual(self.panel.status.text(), "")


class RemoveClearsStaleMeaningTests(_Case):
    def test_removing_word_clears_the_meaning_it_left(self):
        self.store.add("world", "n. 世界", "百度翻译")
        self._type("world")
        self.assertEqual(self.panel.result_edit.toPlainText(), "n. 世界")

        self.store.remove("world")

        self.assertEqual(self.panel.result_edit.toPlainText(), "",
                         "词被删了, 旧释义不能继续挂在结果区")
        self.assertIn("词库中没有", self.panel.status.text())

    def test_removing_word_after_sentence_typed_clears_nothing_extra(self):
        self.store.add("world", "n. 世界", "百度翻译")
        self._type("world")
        self._type("world peace")                # 变句子, 释义已被清掉
        self.store.remove("world")
        self.assertEqual(self.panel.result_edit.toPlainText(), "")


class TranslationIsNotOverwrittenTests(_Case):
    def test_finished_translation_survives_a_vocabulary_change(self):
        self._type("world")
        self._translate_then_finish("world", "[NET] 世界")
        self.assertEqual(self.panel.result_edit.toPlainText(), "[NET] 世界")

        self.store.add("world", "n. 世界; 领域", "百度翻译")

        self.assertEqual(self.panel.result_edit.toPlainText(), "[NET] 世界",
                         "按过 Enter 拿到的翻译是用户显式要的, 不能被收藏动作顶掉")

    def test_failed_translation_status_survives_a_vocabulary_change(self):
        self._type("world")
        TranslatePanel._translate(self.panel)
        self.panel._on_failed("网络超时", self.panel._revision)
        self.assertIn("翻译失败", self.panel.status.text())

        self.store.add("world", "n. 世界", "百度翻译")

        self.assertIn("翻译失败", self.panel.status.text(),
                      "错误提示不能被自动查词顺手覆盖, 否则用户不知道刚才为什么失败")


class BusyGuardTests(_Case):
    def test_dynamic_lookup_does_not_write_while_translating(self):
        """防抖定时器可能在按 Enter 之后才到点, 那时结果区归翻译流程。"""
        self.store.add("world", "n. 世界", "百度翻译")
        self.panel.input_edit.setPlainText("world")   # 定时器已启动, 还没到点
        self.panel._busy = True

        self.panel._dynamic_lookup()                  # 定时器到点

        self.assertEqual(self.panel.result_edit.toPlainText(), "")
        self.assertEqual(self.panel.status.text(), "")

    def test_vocabulary_change_is_ignored_while_translating(self):
        self._type("world")
        self.panel._busy = True
        self.store.add("world", "n. 世界", "百度翻译")
        self.assertEqual(self.panel.result_edit.toPlainText(), "")


if __name__ == "__main__":
    unittest.main()
