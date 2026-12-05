package io.github.chen2024cn.translateassistant.data;

import static org.junit.Assert.assertEquals;

import org.junit.Test;

public class EnglishWordTest {
    @Test
    public void stripsEdgePunctuationLikeDesktop() {
        assertEquals("quote", EnglishWord.of("\u201cquote,\u201d"));
        assertEquals("o'clock", EnglishWord.of("o\u2019clock"));
        assertEquals("well-known", EnglishWord.of("（well-known）"));
    }

    @Test
    public void rejectsSentencesAndChinese() {
        assertEquals("", EnglishWord.of("hello world"));
        assertEquals("", EnglishWord.of("时间"));
        assertEquals("", EnglishWord.of("abc1"));
    }

    @Test
    public void legacyDisplayWordTakesFirstSense() {
        assertEquals("harvest", EnglishWord.legacyDisplayWord("收获", "harvest; gain"));
        assertEquals("", EnglishWord.legacyDisplayWord("收获", "a rich harvest"));
        assertEquals("", EnglishWord.legacyDisplayWord("time", "n. 时间"));
    }
}
