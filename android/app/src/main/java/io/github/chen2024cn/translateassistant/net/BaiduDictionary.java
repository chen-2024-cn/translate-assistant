package io.github.chen2024cn.translateassistant.net;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;
import java.util.regex.Pattern;

import io.github.chen2024cn.translateassistant.data.Text;

/**
 * 百度翻译词典 sug 接口(免费、无需密钥), 移植自桌面端 translator/word_dict.py。
 * 只对「单词」查词典, 句子直接走机翻。
 */
public final class BaiduDictionary {
    public static final String API = "https://fanyi.baidu.com/sug";
    private static final Pattern EN_WORD = Pattern.compile("^[A-Za-z][A-Za-z'\\-]{0,29}$");
    // 1~6 个汉字算词, 超过 6 字按句子处理(桌面端事故句「明天预期什么时候」是 8 字)
    private static final Pattern ZH_WORD = Pattern.compile("^[\u4e00-\u9fff]{1,6}$");
    private static final Pattern WHITESPACE = Pattern.compile("\\s");
    private static final Pattern POS_TAG = Pattern.compile(
            "\\s+(?=(?:vt|vi|adj|adv|prep|conj|pron|abbr|num|int|pl|n|v)\\.\\s)");

    private BaiduDictionary() {
    }

    public static boolean isSingleWord(String text) {
        String s = Text.strip(text);
        if (s.isEmpty() || WHITESPACE.matcher(s).find()) {
            return false;
        }
        return EN_WORD.matcher(s).matches() || ZH_WORD.matcher(s).matches();
    }

    /** 词性+多词义, 每个词性一行; 没命中或响应不对返回 null。 */
    public static String parse(String json, String word) {
        try {
            JSONObject payload = new JSONObject(json);
            if (payload.optInt("errno", -1) != 0) {
                return null;
            }
            JSONArray data = payload.optJSONArray("data");
            if (data == null) {
                return null;
            }
            // 先要大小写精确命中, 再退到忽略大小写; timer/timed 这类别的词头不混进来
            List<String> hits = collect(data, word, false);
            if (hits.isEmpty()) {
                hits = collect(data, word, true);
            }
            List<String> lines = new ArrayList<>();
            for (int i = 0; i < hits.size() && i < 2; i++) {
                lines.add(POS_TAG.matcher(hits.get(i)).replaceAll("\n"));
            }
            return lines.isEmpty() ? null : String.join("\n", lines);
        } catch (JSONException e) {
            return null;
        }
    }

    private static List<String> collect(JSONArray data, String word, boolean ignoreCase) {
        List<String> out = new ArrayList<>();
        for (int i = 0; i < data.length(); i++) {
            JSONObject e = data.optJSONObject(i);
            if (e == null) {
                continue;
            }
            String k = e.optString("k", "");
            boolean hit = ignoreCase ? k.equalsIgnoreCase(word) : k.equals(word);
            String v = Text.strip(e.optString("v", ""));
            if (hit && !v.isEmpty()) {
                out.add(v);
            }
        }
        return out;
    }
}
