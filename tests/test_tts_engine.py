"""朗读引擎: 最新请求优先、打断上一条、失败不炸界面。

这些用例直接调内部方法, 不启动真实线程也不发声, 所以是确定性的。
"""
import unittest
from unittest import mock

from tts_engine import TTSEngine


class EngineCase(unittest.TestCase):
    def setUp(self):
        TTSEngine._instance = None
        self.tts = TTSEngine()

    def tearDown(self):
        TTSEngine._instance = None

    @staticmethod
    def fake_voice():
        voice = mock.Mock()
        voice.Status.RunningState = 1  # 已播完, 轮询循环立刻退出
        return voice


class TestSequence(EngineCase):
    def test_blank_text_starts_no_request(self):
        self.tts.speak("")
        self.tts.speak("   ")
        self.assertEqual(self.tts._seq, 0)

    def test_each_speak_takes_a_new_sequence(self):
        with mock.patch("tts_engine.threading.Thread"):
            self.tts.speak("a")
            self.tts.speak("b")
        self.assertEqual(self.tts._seq, 2)

    def test_stale_request_dropped_before_speaking(self):
        voice = self.fake_voice()
        with mock.patch.object(self.tts, "_get_voice", return_value=voice):
            self.tts._seq = 7
            self.tts._speak_inner("old", 6)
        self.assertFalse(voice.Speak.called)

    def test_latest_request_purges_queue_and_speaks_async(self):
        voice = self.fake_voice()
        with mock.patch.object(self.tts, "_get_voice", return_value=voice), \
             mock.patch.object(self.tts, "_detect_voice_for_text", return_value=None):
            self.tts._seq = 7
            self.tts._speak_inner("time", 7)
        # 3 = 异步(1) + 先清空队列(2): 连点五个词不会被排成队逐个念完
        self.assertEqual(voice.Speak.call_args.args, ("time", 3))

    def test_stop_clears_speaking_flag(self):
        """被作废的线程不会替我们清标志, stop() 必须自己清, 否则 is_speaking 永远为真。"""
        self.tts._speaking = True
        with mock.patch.object(self.tts, "_voice", None):
            self.tts.stop()
        self.assertFalse(self.tts._speaking)

    def test_stop_bumps_sequence_so_pending_poll_exits(self):
        self.tts._seq = 3
        with mock.patch.object(self.tts, "_voice", None):
            self.tts.stop()
        self.assertEqual(self.tts._seq, 4)


class TestStateGuard(EngineCase):
    def test_failure_is_swallowed_and_releases_speaking_flag(self):
        self.tts._seq = 1
        self.tts._speaking = True
        with mock.patch.object(self.tts, "_speak_inner", side_effect=RuntimeError("没有语音包")):
            self.tts._do_speak("time", 1)  # 不抛异常
        self.assertFalse(self.tts._speaking)

    def test_stale_completion_does_not_clear_newer_speaking_flag(self):
        self.tts._seq = 2  # 已有更新的请求
        self.tts._speaking = True
        with mock.patch.object(self.tts, "_speak_inner"):
            self.tts._do_speak("old", 1)
        self.assertTrue(self.tts._speaking)


class TestVoiceChoice(EngineCase):
    def voice_with(self, desc):
        voice = self.fake_voice()
        item = mock.Mock()
        item.GetDescription.return_value = desc
        voices = mock.Mock(Count=1)
        voices.Item.return_value = item
        voice.GetVoices.return_value = voices
        return voice, item

    def test_english_word_picks_english_voice(self):
        voice, item = self.voice_with("Microsoft David Desktop - English (United States)")
        with mock.patch.object(self.tts, "_get_voice", return_value=voice):
            self.assertIs(self.tts._detect_voice_for_text("time"), item)

    def test_chinese_text_picks_chinese_voice(self):
        voice, item = self.voice_with("Microsoft Huihui Desktop - Chinese (Simplified)")
        with mock.patch.object(self.tts, "_get_voice", return_value=voice):
            self.assertIs(self.tts._detect_voice_for_text("时间"), item)

    def test_no_matching_voice_falls_back_to_default(self):
        voice, _ = self.voice_with("Microsoft Huihui Desktop - Chinese (Simplified)")
        with mock.patch.object(self.tts, "_get_voice", return_value=voice):
            self.assertIsNone(self.tts._detect_voice_for_text("time"))


if __name__ == "__main__":
    unittest.main()
