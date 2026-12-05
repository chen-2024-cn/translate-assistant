package io.github.chen2024cn.translateassistant.net;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Locale;

import io.github.chen2024cn.translateassistant.data.EnglishWord;
import io.github.chen2024cn.translateassistant.data.WordKey;

/**
 * 单词的真人发音: 有道词典网页版播放用的 dictvoice 接口(免费、无需密钥), type=1 英音, type=2 美音。
 * 下载过的 MP3 缓存在本地, 同一个词第二次点朗读不再联网, 断网也能念。
 * 这里只管「拿到一个可播放的文件」, 播放和失败退回系统语音在 WordPlayer 里。
 */
public final class Pronunciation {
    public static final String API = "https://dict.youdao.com/dictvoice";
    /** 实测单词发音 7~13KB; 超过 512KB 一定不是单词发音, 不收。 */
    static final int MAX_BYTES = 512 * 1024;
    /** 小于这个长度连一帧 MP3 都放不下, 多半是空响应或错误页。 */
    static final int MIN_BYTES = 128;
    /** 约 300 x 10KB = 3MB; 超出时删最久没用的。 */
    static final int MAX_FILES = 300;

    public enum Accent {
        UK(1), US(2);

        final int type;

        Accent(int type) {
            this.type = type;
        }
    }

    private final File dir;
    private final HttpClient http;

    public Pronunciation(File dir, HttpClient http) {
        this.dir = dir;
        this.http = http;
    }

    public static String url(String word, Accent accent) {
        return API + "?audio=" + TranslationService.encode(word) + "&type=" + accent.type;
    }

    /** 返回本地 MP3 文件; 不是英文单词、断网、返回的不是音频时抛 IOException, 调用方退回系统语音。 */
    public File resolve(String word, Accent accent) throws IOException {
        String english = EnglishWord.of(word);
        if (english.isEmpty()) {
            throw new IOException("只给英文单词找发音");
        }
        // 词头已被 EnglishWord 限制为字母、撇号、连字符, 直接做文件名是安全的(不会出现 / 或 ..)
        String key = WordKey.of(english);
        File file = new File(dir, accent.name().toLowerCase(Locale.ROOT) + "_" + key + ".mp3");
        if (file.isFile() && file.length() >= MIN_BYTES) {
            file.setLastModified(System.currentTimeMillis());   // 记录「最近用过」, 清理时保留
            return file;
        }
        byte[] data = http.getBytes(url(key, accent));
        if (!isAudio(data)) {
            // 不落盘: 把错误页缓存下来, 这个词以后就永远念不出来了
            throw new IOException("发音接口返回的不是音频");
        }
        if (!dir.isDirectory() && !dir.mkdirs()) {
            throw new IOException("无法创建缓存目录");
        }
        // 先写临时文件再改名: 写到一半进程被杀, 留下的是 .part 而不是一个半截 MP3
        File part = new File(dir, file.getName() + ".part");
        try (FileOutputStream out = new FileOutputStream(part)) {
            out.write(data);
        }
        if (!part.renameTo(file)) {
            part.delete();
            throw new IOException("无法保存发音缓存");
        }
        trim();
        return file;
    }

    /** MP3 文件头: ID3 标签("ID3"), 或直接以 MPEG 帧同步字(11 个 1 比特)开头。 */
    static boolean isAudio(byte[] d) {
        if (d == null || d.length < MIN_BYTES || d.length > MAX_BYTES) {
            return false;
        }
        boolean id3 = d[0] == 'I' && d[1] == 'D' && d[2] == '3';
        boolean frameSync = (d[0] & 0xFF) == 0xFF && (d[1] & 0xE0) == 0xE0;
        return id3 || frameSync;
    }

    /** 缓存超过 MAX_FILES 个时, 按最后使用时间删掉最旧的; 顺带清掉残留的 .part。 */
    void trim() {
        File[] all = dir.listFiles();
        if (all == null) {
            return;
        }
        List<File> mp3 = new ArrayList<>();
        for (File f : all) {
            if (f.getName().endsWith(".part")) {
                f.delete();
            } else if (f.getName().endsWith(".mp3")) {
                mp3.add(f);
            }
        }
        if (mp3.size() <= MAX_FILES) {
            return;
        }
        File[] sorted = mp3.toArray(new File[0]);
        Arrays.sort(sorted, (a, b) -> Long.compare(a.lastModified(), b.lastModified()));
        for (int i = 0; i < sorted.length - MAX_FILES; i++) {
            sorted[i].delete();
        }
    }
}
