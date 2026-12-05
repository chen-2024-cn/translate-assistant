package io.github.chen2024cn.translateassistant.data;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class SpeakAndTimeTest {
    @Test
    public void speaksOnlyEnglishWordsLikeDesktopAltEnter() {
        assertEquals("time", EnglishWord.speakable("time", "n. 时间"));
        assertEquals("time", EnglishWord.speakable("时间", "time; hour"));
        assertEquals("time", EnglishWord.speakable("时间", "time，hour"));
        assertEquals("", EnglishWord.speakable("时间", "时刻"));
        // 短语不能被截成第一个词念出来
        assertEquals("", EnglishWord.speakable("hello, world", "你好, 世界"));
        assertEquals("", EnglishWord.speakable("", ""));
    }

    @Test
    public void nowHasDesktopSecondsFormat() {
        assertTrue(Timestamps.now().matches("\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}:\\d{2}"));
    }

    @Test
    public void shortDateHidesCurrentYear() {
        assertEquals("12-03", Timestamps.shortDate("2026-12-03T09:00:00", 2026));
        assertEquals("2025-12-03", Timestamps.shortDate("2025-12-03T09:00:00", 2026));
        assertEquals("", Timestamps.shortDate("bad", 2026));
    }

    @Test
    public void legacyChineseEntryDisplaysEnglishHeadword() {
        WordDisplay d = WordDisplay.of("收获", "harvest; gain");
        assertEquals("harvest", d.headword);
        assertEquals("收获", d.gloss);
        WordDisplay e = WordDisplay.of("time", "n. 时间");
        assertEquals("time", e.headword);
    }
}
