package io.github.chen2024cn.translateassistant.net;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;
import java.util.regex.Pattern;

import io.github.chen2024cn.translateassistant.data.Text;

/**
 * 有道词典 jsonapi(免费、无需密钥): 取音标和一条例句。挑例句的打分规则移植自
 * 桌面端 translator/example_sentence.py: 接口按相关度排序, 不按「适合学习」排序,
 * 第一条常是 25 词以上的长句或半截句子。
 */
public final class YoudaoDictionary {
    public static final String API = "https://dict.youdao.com/jsonapi";
    private static final int MAX_LEN = 160;
    private static final Pattern BOLD = Pattern.compile("</?b>");
    private static final Pattern SPACES = Pattern.compile("\\s+");
    private static final Pattern CJK = Pattern.compile("[\u4e00-\u9fff]");

    private YoudaoDictionary() {
    }

    public static final class Info {
        public String phonetic = "";
        public String example = "";
        public String exampleTranslation = "";
    }

    public static Info parse(String json, String word) {
        Info info = new Info();
        JSONObject payload;
        try {
            payload = new JSONObject(json);
        } catch (JSONException e) {
            return info;
        }
        info.phonetic = phonetic(payload);
        String[] picked = example(payload, clean(word));
        if (picked != null) {
            info.example = picked[0];
            info.exampleTranslation = picked[1];
        }
        return info;
    }

    static String phonetic(JSONObject payload) {
        JSONObject ec = payload.optJSONObject("ec");
        JSONArray words = ec == null ? null : ec.optJSONArray("word");
        JSONObject first = words == null ? null : words.optJSONObject(0);
        if (first == null) {
            return "";
        }
        String us = clean(first.optString("usphone", ""));
        String uk = clean(first.optString("ukphone", ""));
        if (us.isEmpty() && uk.isEmpty()) {
            return "";
        }
        if (uk.isEmpty() || us.equals(uk)) {
            return "/" + (us.isEmpty() ? uk : us) + "/";
        }
        if (us.isEmpty()) {
            return "英 /" + uk + "/";
        }
        return "英 /" + uk + "/    美 /" + us + "/";
    }

    static String[] example(JSONObject payload, String word) {
        if (word.isEmpty()) {
            return null;
        }
        List<String[]> pairs = new ArrayList<>();
        JSONObject blng = payload.optJSONObject("blng_sents_part");
        JSONArray list = blng == null ? null : blng.optJSONArray("sentence-pair");
        for (int i = 0; list != null && i < list.length(); i++) {
            JSONObject p = list.optJSONObject(i);
            if (p != null) {
                pairs.add(new String[]{clean(p.optString("sentence", "")), clean(p.optString("sentence-translation", ""))});
            }
        }
        String[] picked = best(pairs, word);
        if (picked != null) {
            return picked;
        }
        List<String[]> auth = new ArrayList<>();
        JSONObject part = payload.optJSONObject("auth_sents_part");
        JSONArray sents = part == null ? null : part.optJSONArray("sent");
        for (int i = 0; sents != null && i < sents.length(); i++) {
            JSONObject s = sents.optJSONObject(i);
            if (s != null) {
                auth.add(new String[]{clean(s.optString("foreign", "")), ""});
            }
        }
        return best(auth, word);
    }

    static String clean(String text) {
        return Text.strip(SPACES.matcher(BOLD.matcher(text == null ? "" : text).replaceAll("")).replaceAll(" "));
    }

    /** 4~16 词 +2, 句末标点收尾 +2(没被截断), 超过 24 词 -2, 带引号 -1。同分取靠前的。 */
    static int score(String sentence) {
        int words = sentence.split("\\s+").length;
        int score = 0;
        if (words >= 4 && words <= 16) {
            score += 2;
        } else if (words > 24) {
            score -= 2;
        }
        char last = sentence.charAt(sentence.length() - 1);
        if (last == '.' || last == '!' || last == '?') {
            score += 2;
        }
        if (sentence.contains("\"") || sentence.contains("\u201c") || sentence.contains("\u201d")) {
            score -= 1;
        }
        return score;
    }

    static boolean usable(String sentence, String word) {
        if (sentence.isEmpty() || sentence.length() > MAX_LEN) {
            return false;
        }
        if (CJK.matcher(sentence).find() || sentence.split("\\s+").length < 2) {
            return false;
        }
        return Pattern.compile("\\b" + Pattern.quote(word) + "\\b", Pattern.CASE_INSENSITIVE)
                .matcher(sentence).find();
    }

    private static String[] best(List<String[]> candidates, String word) {
        String[] best = null;
        int bestScore = Integer.MIN_VALUE;
        for (String[] c : candidates) {
            if (!usable(c[0], word)) {
                continue;
            }
            int s = score(c[0]);
            if (s > bestScore) {
                best = c;
                bestScore = s;
            }
        }
        return best;
    }
}
