package io.github.chen2024cn.translateassistant.net;

import org.json.JSONException;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * MyMemory 机器翻译(免费、无需注册), 移植自桌面端 translator/mymemory.py。
 * 匿名每天约 5000 字符, 单次最多 500 字符, 所以长文本按句子切成 450 字一块。
 */
public final class MyMemoryTranslator {
    public static final String API = "https://api.mymemory.translated.net/get";
    static final int CHUNK = 450;
    private static final Pattern ENTITY = Pattern.compile("&(#x[0-9a-fA-F]+|#\\d+|amp|lt|gt|quot|apos);");

    private MyMemoryTranslator() {
    }

    static List<String> split(String text, int limit) {
        List<String> chunks = new ArrayList<>();
        StringBuilder cur = new StringBuilder();
        for (String part : text.split("(?<=[.!?\u3002\uff01\uff1f\n])")) {
            String p = part;
            while (p.length() > limit) {
                if (cur.length() > 0) {
                    chunks.add(cur.toString());
                    cur.setLength(0);
                }
                chunks.add(p.substring(0, limit));
                p = p.substring(limit);
            }
            if (cur.length() + p.length() > limit) {
                chunks.add(cur.toString());
                cur.setLength(0);
            }
            cur.append(p);
        }
        if (cur.length() > 0) {
            chunks.add(cur.toString());
        }
        List<String> out = new ArrayList<>();
        for (String c : chunks) {
            if (!c.trim().isEmpty()) {
                out.add(c);
            }
        }
        return out;
    }

    static String parse(String json) throws TranslateException {
        try {
            JSONObject data = new JSONObject(json);
            JSONObject response = data.optJSONObject("responseData");
            String translated = response == null ? "" : response.optString("translatedText", "");
            int status = data.optInt("responseStatus", 0);
            if (translated.contains("MYMEMORY WARNING")) {
                throw new TranslateException("今天的免费翻译额度已用完, 明天再试; 单词查询不受影响");
            }
            if (status != 200) {
                throw new TranslateException("翻译服务暂时不可用(状态 " + status + ")");
            }
            return unescape(translated);
        } catch (JSONException e) {
            throw new TranslateException("翻译服务返回了无法识别的内容");
        }
    }

    static String unescape(String s) {
        Matcher m = ENTITY.matcher(s);
        // 必须是 StringBuffer: appendReplacement(StringBuilder) 是 API 34(Android 14)才加的,
        // 低版本手机上会抛 NoSuchMethodError 直接闪退; JVM 单测里这个方法存在, 测不出来, 由 lint NewApi 兜住
        StringBuffer b = new StringBuffer();
        while (m.find()) {
            String e = m.group(1);
            String r;
            switch (e) {
                case "amp": r = "&"; break;
                case "lt": r = "<"; break;
                case "gt": r = ">"; break;
                case "quot": r = "\""; break;
                case "apos": r = "'"; break;
                default:
                    int code = e.startsWith("#x") ? Integer.parseInt(e.substring(2), 16) : Integer.parseInt(e.substring(1));
                    r = new String(Character.toChars(code));
            }
            m.appendReplacement(b, Matcher.quoteReplacement(r));
        }
        m.appendTail(b);
        return b.toString();
    }
}
