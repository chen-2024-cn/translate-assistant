package io.github.chen2024cn.translateassistant.data;

import java.util.regex.Pattern;

/**
 * 词头规范化, 逐条移植自桌面端 vocabulary_entry.py 的 english_word / display_entry。
 * 两端必须同一套规则, 否则同一个文件在电脑和手机上导入出的词条不同。
 * 共享用例 tests/fixtures/vocabulary_import_v1.json 锁住这一点。
 */
public final class EnglishWord {
    private static final Pattern ENGLISH_WORD = Pattern.compile("[A-Za-z]+(?:['-][A-Za-z]+)*");
    /** 与 Python 的 _EDGE_PUNCTUATION 逐字符相同。 */
    private static final String EDGE_PUNCTUATION = " \t\r\n\"'\u201c\u201d\u2018\u2019.,!?;:\uff0c\u3002\uff01\uff1f\uff1b\uff1a()\uff08\uff09[]\u3010\u3011";
    private static final Pattern MEANING_SPLIT = Pattern.compile("[;\uff1b\n]");

    private EnglishWord() {
    }

    /** 去掉边缘标点; 是单个英文单词就返回它, 否则返回空串。 */
    public static String of(String text) {
        if (text == null) {
            return "";
        }
        String word = stripChars(text, EDGE_PUNCTUATION).replace('\u2019', '\'').replace('\u2018', '\'');
        return word.length() <= 60 && ENGLISH_WORD.matcher(word).matches() ? word : "";
    }

    /**
     * 旧版中文词条(词头是中文, 释义是英文)展示用的英文词头, 取释义第一个义项。
     * 不是旧词条或取不到就返回空串。导入时用它把文件里的 harvest 对上本地的「收获」。
     */
    public static String legacyDisplayWord(String word, String meaning) {
        if (!of(word).isEmpty()) {
            return "";
        }
        String first = MEANING_SPLIT.split(Text.strip(meaning), 2)[0];
        return of(Text.strip(first));
    }

    private static final Pattern FIRST_SENSE = Pattern.compile("[;\uff1b,\uff0c\n]");

    /**
     * 朗读用的英文单词, 移植自桌面端 speakable_word: 原文是英文单词就念原文;
     * 否则取译文第一个义项, 它是英文单词才念。中文和句子一律不念(返回空串)。
     */
    public static String speakable(String source, String translation) {
        String word = of(source);
        if (!word.isEmpty()) {
            return word;
        }
        return of(FIRST_SENSE.split(Text.strip(translation), 2)[0]);
    }

    /** Python str.strip(chars): 只去两端属于 chars 的字符。 */
    static String stripChars(String s, String chars) {
        int start = 0;
        int end = s.length();
        while (start < end && chars.indexOf(s.charAt(start)) >= 0) {
            start++;
        }
        while (end > start && chars.indexOf(s.charAt(end - 1)) >= 0) {
            end--;
        }
        return s.substring(start, end);
    }
}
