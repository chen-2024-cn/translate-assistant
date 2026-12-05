package io.github.chen2024cn.translateassistant.net;

import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * 翻译方向, 移植自桌面端 translator/lang_util.py: 按 Unicode 脚本判断, 不用统计模型。
 * 桌面端踩过的坑: langdetect 把「明天预期什么时候」判成韩语; 按字符数量比又会把
 * 夹了英文术语的中文句判成英文。所以按「谚文 > 假名 > 汉字 > 拉丁」的优先级短路。
 */
public final class LangUtil {
    private static final Pattern HAN = Pattern.compile("[\u3400-\u4dbf\u4e00-\u9fff]");
    private static final Pattern HANGUL = Pattern.compile("[\u1100-\u11ff\u3130-\u318e\uac00-\ud7af]");
    private static final Pattern KANA = Pattern.compile("[\u3040-\u30ff]");
    private static final Pattern LATIN = Pattern.compile("[A-Za-z]");

    private LangUtil() {
    }

    static int count(Pattern p, String s) {
        Matcher m = p.matcher(s);
        int n = 0;
        while (m.find()) {
            n++;
        }
        return n;
    }

    public static String detectScript(String text) {
        int han = count(HAN, text);
        int latin = count(LATIN, text);
        if (count(HANGUL, text) >= 2) {
            return "ko";
        }
        if (count(KANA, text) >= 2) {
            return "ja";
        }
        if (han >= 2 || (han == 1 && latin == 0)) {
            return "zh";
        }
        return latin > 0 ? "en" : "unknown";
    }

    /** {源语言, 目标语言}: 中文译成英文, 其他(含未知)译成中文。 */
    public static String[] langPair(String text) {
        switch (detectScript(text)) {
            case "zh": return new String[]{"zh-CN", "en"};
            case "ko": return new String[]{"ko", "zh-CN"};
            case "ja": return new String[]{"ja", "zh-CN"};
            default: return new String[]{"en", "zh-CN"};
        }
    }

    /** 质量门: 目标是英文, 译文却以汉字为主 → MyMemory 返回了翻译记忆里的垃圾片段。 */
    public static boolean resultMatchesTarget(String translated, String target) {
        if (translated == null || translated.trim().isEmpty()) {
            return false;
        }
        if (target.toLowerCase(java.util.Locale.ROOT).startsWith("en")) {
            return (double) count(HAN, translated) / translated.length() < 0.3;
        }
        return true;
    }

    /** 空翻译: 中文原文「译成中文」后原样返回, 说明引擎没翻。 */
    public static boolean isNoopTranslation(String original, String translated, String target) {
        if (!target.toLowerCase(java.util.Locale.ROOT).startsWith("zh")) {
            return false;
        }
        String a = original == null ? "" : original.trim();
        String b = translated == null ? "" : translated.trim();
        return a.equals(b) && count(HAN, a) >= 2;
    }
}
