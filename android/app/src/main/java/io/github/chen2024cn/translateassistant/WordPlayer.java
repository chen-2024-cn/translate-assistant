package io.github.chen2024cn.translateassistant;

import android.media.AudioAttributes;
import android.media.MediaPlayer;
import android.os.Handler;
import android.os.Looper;

import java.io.File;
import java.io.IOException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

import io.github.chen2024cn.translateassistant.net.Pronunciation;

/**
 * 朗读单词: 先放有道的真人发音, 拿不到(断网、接口变了、文件损坏)就退回系统 TextToSpeech。
 * 连点几个词时只放最后点的那个: 每次播放领一个号, 下载回来时号不是最新的就丢弃。
 */
final class WordPlayer {
    private final Pronunciation source;
    private final Speaker fallback;
    private final ExecutorService audio = Executors.newSingleThreadExecutor();
    private final Handler main = new Handler(Looper.getMainLooper());
    private MediaPlayer player;
    private int ticket;
    private boolean released;

    WordPlayer(Pronunciation source, Speaker fallback) {
        this.source = source;
        this.fallback = fallback;
    }

    /** 主线程调用。onUnavailable: 真人发音和系统语音都不可用时回调, 用来提示用户。 */
    void play(String word, Pronunciation.Accent accent, Runnable onUnavailable) {
        if (word == null || word.isEmpty() || released) {
            return;
        }
        final int mine = ++ticket;
        stop();
        audio.execute(() -> {
            File file;
            try {
                file = source.resolve(word, accent);
            } catch (IOException | RuntimeException e) {
                file = null;
            }
            final File ready = file;
            main.post(() -> {
                if (mine != ticket || released) {
                    return;
                }
                if (ready == null || !start(ready, word, onUnavailable)) {
                    speakFallback(word, onUnavailable);
                }
            });
        });
    }

    private boolean start(File file, String word, Runnable onUnavailable) {
        MediaPlayer mp = new MediaPlayer();
        try {
            mp.setAudioAttributes(new AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_MEDIA)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                    .build());
            mp.setDataSource(file.getAbsolutePath());
            mp.setOnCompletionListener(this::finish);
            mp.setOnErrorListener((m, what, extra) -> {
                finish(m);
                file.delete();   // 文件放不出来就删掉缓存, 下次重新下载
                speakFallback(word, onUnavailable);
                return true;
            });
            mp.prepare();        // 本地 10KB 文件, 同步准备只要几毫秒
            mp.start();
            player = mp;
            return true;
        } catch (IOException | RuntimeException e) {
            mp.release();
            file.delete();
            return false;
        }
    }

    private void speakFallback(String word, Runnable onUnavailable) {
        if (!fallback.speak(word)) {
            onUnavailable.run();
        }
    }

    private void finish(MediaPlayer mp) {
        if (player == mp) {
            player = null;
        }
        mp.release();
    }

    private void stop() {
        if (player != null) {
            MediaPlayer mp = player;
            player = null;
            try {
                mp.stop();
            } catch (IllegalStateException ignored) {
                // 已经放完或还没开始, 直接释放
            }
            mp.release();
        }
    }

    void release() {
        released = true;
        stop();
        audio.shutdownNow();
    }
}
