package io.github.chen2024cn.translateassistant;

import android.content.Context;
import android.speech.tts.TextToSpeech;

import java.util.Locale;

/**
 * 系统 TextToSpeech 的薄封装: 只念英文。初始化是异步的, 没就绪时 speak 返回 false,
 * 由界面提示用户安装语音引擎, 而不是静默无声。
 */
final class Speaker {
    private TextToSpeech tts;
    private volatile boolean ready;

    Speaker(Context context) {
        tts = new TextToSpeech(context.getApplicationContext(), status -> {
            if (status != TextToSpeech.SUCCESS || tts == null) {
                return;
            }
            int lang = tts.setLanguage(Locale.US);
            ready = lang != TextToSpeech.LANG_MISSING_DATA && lang != TextToSpeech.LANG_NOT_SUPPORTED;
            tts.setSpeechRate(0.9f);
        });
    }

    /** word 为空(中文、句子)时不念, 返回 true 表示没有出错。 */
    boolean speak(String word) {
        if (word == null || word.isEmpty()) {
            return true;
        }
        if (!ready) {
            return false;
        }
        tts.speak(word, TextToSpeech.QUEUE_FLUSH, null, "word");
        return true;
    }

    void shutdown() {
        if (tts != null) {
            tts.shutdown();
            tts = null;
        }
    }
}
