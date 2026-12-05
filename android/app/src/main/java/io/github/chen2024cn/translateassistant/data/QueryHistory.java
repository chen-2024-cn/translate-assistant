package io.github.chen2024cn.translateassistant.data;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Locale;
import java.util.regex.Pattern;

/**
 * 最近查询记录: 只保留最近 LIMIT 条, 最新在前; 同一个查询(忽略大小写和首尾空白)只留一条, 再查一次就挪到最前。
 * 纯计算 + JSON 序列化, 不碰 Android: 存哪里(SharedPreferences)由调用方决定, 规则在 JVM 单测里锁住。
 * 不进 Room: 历史是可丢的临时数据, 不值得为它做数据库迁移, 也不参与和电脑端的词库同步。
 */
public final class QueryHistory {
    public static final int LIMIT = 20;
    /** 列表里只显示一行释义, 存太长没有意义。 */
    static final int GLOSS_CHARS = 60;
    private static final Pattern SPACES = Pattern.compile("\\s+");

    private QueryHistory() {
    }

    public static final class Item {
        public final String query;
        public final String gloss;

        public Item(String query, String gloss) {
            this.query = query;
            this.gloss = gloss;
        }
    }

    /** 返回新列表, 不修改传入的 current。query 为空白时原样返回(不记录空查询)。 */
    public static List<Item> add(List<Item> current, String query, String meaning) {
        String q = Text.strip(query);
        if (q.isEmpty()) {
            return current;
        }
        List<Item> out = new ArrayList<>(Math.min(current.size() + 1, LIMIT));
        out.add(new Item(q, gloss(meaning)));
        String key = key(q);
        for (Item item : current) {
            if (out.size() >= LIMIT) {
                break;
            }
            if (!key(item.query).equals(key)) {
                out.add(item);
            }
        }
        return out;
    }

    /** 同一个查询的判定: 去首尾空白、合并连续空白、按 Locale.ROOT 转小写(理由同 WordKey)。 */
    static String key(String query) {
        return SPACES.matcher(Text.strip(query)).replaceAll(" ").toLowerCase(Locale.ROOT);
    }

    /** 释义只取第一行, 连续空白压成一个, 超过 GLOSS_CHARS 截断加省略号。 */
    static String gloss(String meaning) {
        String first = Text.strip(meaning == null ? "" : meaning).split("\n", 2)[0];
        String g = Text.strip(SPACES.matcher(first).replaceAll(" "));
        if (g.codePointCount(0, g.length()) <= GLOSS_CHARS) {
            return g;
        }
        // 按码点截断: 按 char 截可能把 emoji 的代理对劈成两半, 显示成乱码
        return g.substring(0, g.offsetByCodePoints(0, GLOSS_CHARS)) + "\u2026";
    }

    public static String toJson(List<Item> items) {
        JSONArray array = new JSONArray();
        try {
            for (Item item : items) {
                array.put(new JSONObject().put("q", item.query).put("g", item.gloss));
            }
        } catch (JSONException e) {
            throw new IllegalStateException(e);   // put 字符串不会失败
        }
        return array.toString();
    }

    /** 读不懂就当没有历史: 存储内容损坏不能让 App 启动就闪退。坏条目跳过, 超出 LIMIT 的丢弃。 */
    public static List<Item> fromJson(String json) {
        if (json == null || json.isEmpty()) {
            return Collections.emptyList();
        }
        List<Item> out = new ArrayList<>();
        try {
            JSONArray array = new JSONArray(json);
            for (int i = 0; i < array.length() && out.size() < LIMIT; i++) {
                JSONObject o = array.optJSONObject(i);
                String q = o == null ? "" : Text.strip(o.optString("q", ""));
                if (!q.isEmpty()) {
                    out.add(new Item(q, o.optString("g", "")));
                }
            }
        } catch (JSONException e) {
            return Collections.emptyList();
        }
        return out;
    }
}
