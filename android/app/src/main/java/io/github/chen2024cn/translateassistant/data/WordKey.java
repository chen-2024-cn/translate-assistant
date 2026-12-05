package io.github.chen2024cn.translateassistant.data;

import java.util.Locale;

/**
 * 词条主键规则, 与桌面端 vocabulary_store.py 的 word_key 一致: 词头去首尾空白后转小写。
 * 两端靠它判断"是不是同一个词", 改这里必须同时改桌面端, 否则同步会出重复词条。
 */
public final class WordKey {
    private WordKey() {
    }

    public static String of(String word) {
        // Locale.ROOT: 默认 Locale 在土耳其语系统里会把 "I" 小写成无点 "ı", 主键就对不上了
        return word == null ? "" : word.trim().toLowerCase(Locale.ROOT);
    }
}
