package io.github.chen2024cn.translateassistant.data;

public final class Text {
    private Text() {
    }

    /**
     * 对齐 Python str.strip(): 去两端 Unicode 空白(含全角空格 U+3000)。
     * 不用 String.trim(): 它只认 <= U+0020 的字符; String.strip() 要 Android 13 才有。
     */
    public static String strip(String s) {
        if (s == null) {
            return "";
        }
        int start = 0;
        int end = s.length();
        while (start < end && isSpace(s.charAt(start))) {
            start++;
        }
        while (end > start && isSpace(s.charAt(end - 1))) {
            end--;
        }
        return s.substring(start, end);
    }

    private static boolean isSpace(char c) {
        return Character.isWhitespace(c) || Character.isSpaceChar(c);
    }
}
