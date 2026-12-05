package io.github.chen2024cn.translateassistant.data;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

import org.junit.Test;

import java.time.ZoneId;

public class VocabularyJsonTest {
    private static final ZoneId SHANGHAI = ZoneId.of("Asia/Shanghai");

    private static String doc(String version, String entries) {
        return "{\"format\":\"translate-assistant.vocabulary\",\"version\":" + version
                + ",\"entries\":" + entries + "}";
    }

    private static String rejected(String text) {
        try {
            VocabularyJson.parse(text, SHANGHAI);
        } catch (ImportFormatException e) {
            return e.getMessage();
        }
        fail("应当整份拒收: " + text);
        return "";
    }

    @Test
    public void rejectsWholeFileProblems() {
        assertTrue(rejected("not json").contains("不是有效的 JSON"));
        assertTrue(rejected("{\"format\":\"other\",\"version\":1,\"entries\":[]}").contains("不是翻译助手"));
        assertTrue(rejected(doc("\"1\"", "[]")).contains("缺少版本号"));
        assertTrue(rejected(doc("2", "[]")).contains("更新版本"));
        assertTrue(rejected(doc("1", "{}")).contains("缺少 entries"));
    }

    @Test
    public void acceptsBomAndConvertsTimezone() throws Exception {
        VocabularyJson.Parsed parsed = VocabularyJson.parse("\uFEFF" + doc("1",
                "[{\"word\":\"time\",\"meaning\":\"n. 时间\",\"created_at\":\"2026-12-03T01:30:00+00:00\"}]"),
                SHANGHAI);
        assertEquals(1, parsed.items.size());
        assertEquals("2026-12-03T09:30:00", parsed.items.get(0).createdAt);
    }

    @Test
    public void skipsOverlongField() throws Exception {
        StringBuilder longText = new StringBuilder();
        for (int i = 0; i <= VocabularyJson.MAX_FIELD_CHARS; i++) {
            longText.append('a');
        }
        VocabularyJson.Parsed parsed = VocabularyJson.parse(doc("1",
                "[{\"word\":\"time\",\"meaning\":\"" + longText + "\"}]"), SHANGHAI);
        assertEquals(0, parsed.items.size());
        assertEquals(1, parsed.skipped);
    }

    @Test
    public void badTimestampFallsBackInsteadOfDroppingWord() throws Exception {
        VocabularyJson.Parsed parsed = VocabularyJson.parse(doc("1",
                "[{\"word\":\"time\",\"meaning\":\"n. 时间\",\"created_at\":\"昨天\"}]"), SHANGHAI);
        assertEquals(1, parsed.items.size());
        assertTrue(parsed.items.get(0).createdAt.matches("\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}:\\d{2}"));
    }
}
