package io.github.chen2024cn.translateassistant.data;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertSame;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Locale;

public class QueryHistoryTest {
    private static List<QueryHistory.Item> of(String... queries) {
        List<QueryHistory.Item> h = Collections.emptyList();
        for (String q : queries) {
            h = QueryHistory.add(h, q, "释义 " + q);
        }
        return h;
    }

    private static List<String> queries(List<QueryHistory.Item> h) {
        List<String> out = new ArrayList<>();
        for (QueryHistory.Item i : h) {
            out.add(i.query);
        }
        return out;
    }

    @Test
    public void newestFirst() {
        assertEquals(List.of("c", "b", "a"), queries(of("a", "b", "c")));
    }

    @Test
    public void repeatedQueryMovesToFrontOnce() {
        List<QueryHistory.Item> h = of("time", "apple", "  Time ");
        assertEquals(List.of("Time", "apple"), queries(h));    // 忽略大小写和首尾空白, 保留最新写法
        assertEquals("释义 Time", h.get(0).gloss);   // 释义也换成最新一次的
        // 句子中间多打了空格也算同一句
        assertEquals(List.of("how are you"), queries(of("how  are you", "how are you")));
    }

    @Test
    public void keepsOnlyLatestTwenty() {
        String[] qs = new String[QueryHistory.LIMIT + 5];
        for (int i = 0; i < qs.length; i++) {
            qs[i] = "w" + i;
        }
        List<QueryHistory.Item> h = of(qs);
        assertEquals(QueryHistory.LIMIT, h.size());
        assertEquals("w24", h.get(0).query);
        assertEquals("w5", h.get(QueryHistory.LIMIT - 1).query);   // w0~w4 最旧, 被挤掉
    }

    @Test
    public void reQueryingOldestAtLimitDoesNotDropAnything() {
        String[] qs = new String[QueryHistory.LIMIT];
        for (int i = 0; i < qs.length; i++) {
            qs[i] = "w" + i;
        }
        List<QueryHistory.Item> h = QueryHistory.add(of(qs), "w0", "x");
        assertEquals(QueryHistory.LIMIT, h.size());
        assertEquals("w0", h.get(0).query);
        assertEquals("w1", h.get(QueryHistory.LIMIT - 1).query);
    }

    @Test
    public void blankQueryIsIgnoredAndInputListUntouched() {
        List<QueryHistory.Item> before = of("a");
        assertSame(before, QueryHistory.add(before, "   ", "x"));
        QueryHistory.add(before, "b", "x");
        assertEquals(List.of("a"), queries(before));   // add 返回新列表, 不改原列表
    }

    @Test
    public void glossIsFirstLineCollapsedAndTruncatedByCodePoint() {
        assertEquals("n. 时间; 次", QueryHistory.gloss("n.  时间;\t次\nvt. 为…安排时间"));
        assertEquals("", QueryHistory.gloss(null));
        StringBuilder emoji = new StringBuilder();
        for (int i = 0; i < QueryHistory.GLOSS_CHARS + 3; i++) {
            emoji.append("\ud83d\ude00");
        }
        String g = QueryHistory.gloss(emoji.toString());
        assertTrue(g.endsWith("\u2026"));
        assertEquals(QueryHistory.GLOSS_CHARS + 1, g.codePointCount(0, g.length()));   // 没有劈开代理对
    }

    @Test
    public void jsonRoundTripKeepsSpecialCharacters() {
        List<QueryHistory.Item> h = new ArrayList<>();
        h.add(new QueryHistory.Item("He said \"hi\"\\", "引号 \"\u2018 反斜杠 \\ 😀"));
        h.add(new QueryHistory.Item("时间", "time"));
        List<QueryHistory.Item> back = QueryHistory.fromJson(QueryHistory.toJson(h));
        assertEquals(2, back.size());
        assertEquals(h.get(0).query, back.get(0).query);
        assertEquals(h.get(0).gloss, back.get(0).gloss);
        assertEquals("时间", back.get(1).query);
    }

    @Test
    public void corruptStorageMeansEmptyHistoryNotCrash() {
        assertTrue(QueryHistory.fromJson(null).isEmpty());
        assertTrue(QueryHistory.fromJson("").isEmpty());
        assertTrue(QueryHistory.fromJson("{not json").isEmpty());
        assertTrue(QueryHistory.fromJson("{\"q\":\"a\"}").isEmpty());   // 对象不是数组
        List<QueryHistory.Item> h = QueryHistory.fromJson("[1, null, {\"q\":\"  \"}, {\"g\":\"x\"}, {\"q\":\"ok\"}]");
        assertEquals(List.of("ok"), queries(h));
        assertEquals("", h.get(0).gloss);
    }

    @Test
    public void fromJsonEnforcesLimit() {
        StringBuilder b = new StringBuilder("[");
        for (int i = 0; i < 50; i++) {
            b.append(i == 0 ? "" : ",").append("{\"q\":\"w").append(i).append("\"}");
        }
        assertEquals(QueryHistory.LIMIT, QueryHistory.fromJson(b.append("]").toString()).size());
    }

    @Test
    public void turkishLocaleStillDedupes() {
        Locale saved = Locale.getDefault();
        try {
            Locale.setDefault(Locale.forLanguageTag("tr-TR"));
            assertEquals(List.of("time"), queries(of("TIME", "time")));
        } finally {
            Locale.setDefault(saved);
        }
    }
}
