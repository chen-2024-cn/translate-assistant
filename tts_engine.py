"""
TTS 语音朗读模块
使用 Windows SAPI5 COM (win32com), 支持中英文自动切换
Python 3.14 完全兼容，无 pyttsx3 依赖
"""
import logging
import re
import threading
import time

import config

logger = logging.getLogger(__name__)

# SAPI Speak 标志位
_SVSF_ASYNC = 1  # 立即返回, 后台播
_SVSF_PURGE = 2  # 先清空待播队列
_SRSE_DONE = 1  # SpVoice.Status.RunningState 的"已播完"
_SPEAK_TIMEOUT = 60  # 单条朗读最长等待秒数; 引擎未就绪时 RunningState 可能卡在 0 到不了 1


class TTSEngine:
    """文字转语音引擎 (线程安全, 单例)

    最新请求优先: 每次 speak() 递增序号并打断上一条, 快速连点只念最后一个。
    """

    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    engine = super().__new__(cls)
                    engine._voice = None
                    engine._speaking = False
                    engine._seq = 0  # 请求序号, 越大越新
                    engine._seq_lock = threading.Lock()
                    engine._voice_lock = threading.Lock()
                    cls._instance = engine
        return cls._instance

    def _get_voice(self):
        """延迟初始化 SAPI 语音。加锁防止两个线程各建一个 SpVoice 互相覆盖。"""
        with self._voice_lock:
            if self._voice is None:
                import win32com.client
                voice = win32com.client.Dispatch("SAPI.SpVoice")
                voice.Rate = int(-2 + (config.TTS_RATE - 1.0) * 6)
                voice.Volume = int(config.TTS_VOLUME * 100)
                # 预热: SAPI 语音引擎是惰性加载的, 首次异步 Speak 会把文本丢给还没
                # 就绪的引擎而被静默丢弃(不报错、不重试、RunningState 卡在 0)。
                # 同步空串 Speak 会阻塞到引擎加载完成, 之后异步 Speak 才可靠。
                voice.Speak("", 0)
                self._voice = voice
            return self._voice

    def speak(self, text: str):
        """在后台线程中朗读文本。新调用会打断正在朗读的上一条。"""
        if not text or not text.strip():
            return
        with self._seq_lock:
            self._seq += 1
            seq = self._seq
        threading.Thread(target=self._do_speak, args=(text, seq), daemon=True).start()

    def _is_current(self, seq: int) -> bool:
        """该请求是否仍是最新的; False 表示已被后来的请求取代。"""
        with self._seq_lock:
            return seq == self._seq

    def _do_speak(self, text: str, seq: int):
        import pythoncom
        pythoncom.CoInitialize()  # COM 线程初始化
        try:
            self._speak_inner(text, seq)
        except Exception:
            # 不往上抛: 朗读失败不该影响界面操作。但要留证据, 否则用户只会觉得"点了没反应"。
            logger.debug("朗读失败: %r", text, exc_info=True)
        finally:
            with self._seq_lock:
                if seq == self._seq:
                    self._speaking = False
            pythoncom.CoUninitialize()

    def _speak_inner(self, text: str, seq: int):
        voice = self._get_voice()
        if not self._is_current(seq):
            logger.debug("朗读请求已被新请求取代, 跳过: %r", text)
            return
        with self._seq_lock:
            self._speaking = True
        voice_token = self._detect_voice_for_text(text)
        if voice_token:
            voice.Voice = voice_token
        # 3 = 异步 + 先清空队列: 一条调用同时完成"打断上一条"和"播这一条",
        # 避免连点时把前面几个词排成队列逐个念完。
        voice.Speak(text, _SVSF_ASYNC | _SVSF_PURGE)
        # 超时兜底: RunningState 正常只有 1(播完)/2(正在播), 但引擎未就绪时可能
        # 卡在 0 永不推进, 不设上限会让线程永久空转、_speaking 恒为 True。
        deadline = time.time() + _SPEAK_TIMEOUT
        while self._is_current(seq) and voice.Status.RunningState != _SRSE_DONE:
            if time.time() >= deadline:
                logger.debug("朗读超时放弃: %r", text)
                break
            time.sleep(0.1)

    def stop(self):
        """停止朗读"""
        with self._seq_lock:
            self._seq += 1  # 让还在轮询的线程立刻退出
            # 标志必须在这里清: 被作废的线程走到 finally 时 seq 已不等于 _seq, 它不会替我们清。
            self._speaking = False
        voice = self._voice
        if voice:
            try:
                voice.Speak("", _SVSF_ASYNC | _SVSF_PURGE)
            except Exception:
                logger.debug("停止朗读失败", exc_info=True)

    @property
    def is_speaking(self) -> bool:
        return self._speaking

    def _detect_voice_for_text(self, text: str):
        """根据文本语言选择合适的 SAPI 语音 token"""
        chinese_chars = len(re.findall(r"[\u4e00-\u9fff]", text))
        english_chars = len(re.findall(r"[a-zA-Z]", text))
        total = chinese_chars + english_chars
        if total == 0:
            return None

        is_chinese = chinese_chars > english_chars

        voice = self._get_voice()
        voices = voice.GetVoices()
        for i in range(voices.Count):
            v = voices.Item(i)
            desc = v.GetDescription().lower()
            if is_chinese:
                if any(kw in desc for kw in ("chinese", "zh", "zh-cn", "hong kong", "simplified")):
                    return v
            else:
                if any(kw in desc for kw in ("english", "en-us", "en-gb", "american", "british")):
                    return v
        return None
