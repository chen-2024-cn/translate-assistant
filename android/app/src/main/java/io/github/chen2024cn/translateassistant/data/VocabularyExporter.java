package io.github.chen2024cn.translateassistant.data;

import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.time.format.DateTimeFormatter;
import java.time.temporal.ChronoUnit;
import java.util.List;

/**
 * 导出成与桌面端 render_json 相同的 JSON v1, 桌面端「导入词库」可以直接读。
 * 自己拼而不用 JSONObject.toString(2): 后者会把 "/" 转义成 "\/", 字段顺序也不保证,
 * 导出文件是给人看的, 要和桌面端一样整齐。
 */
public final class VocabularyExporter {
    private VocabularyExporter() {
    }

    public static String fileName(LocalDate day) {
        return "翻译助手词库-" + day.format(DateTimeFormatter.BASIC_ISO_DATE) + ".json";
    }

    public static String toJson(List<VocabularyEntry> entries, OffsetDateTime now) {
        StringBuilder b = new StringBuilder(256 + entries.size() * 256);
        b.append("{\n");
        b.append("  \"format\": ").append(quote(VocabularyJson.FORMAT)).append(",\n");
        b.append("  \"version\": ").append(VocabularyJson.VERSION).append(",\n");
        b.append("  \"app\": ").append(quote("TranslateAssistant-Android")).append(",\n");
        b.append("  \"exported_at\": ")
                .append(quote(now.truncatedTo(ChronoUnit.SECONDS).format(DateTimeFormatter.ISO_OFFSET_DATE_TIME)))
                .append(",\n");
        b.append("  \"count\": ").append(entries.size()).append(",\n");
        if (entries.isEmpty()) {
            b.append("  \"entries\": []\n}\n");
            return b.toString();
        }
        b.append("  \"entries\": [\n");
        for (int i = 0; i < entries.size(); i++) {
            VocabularyEntry e = entries.get(i);
            b.append("    {\n");
            field(b, "id", e.wordKey, false);
            field(b, "word", e.word, false);
            field(b, "meaning", e.meaning, false);
            field(b, "example", e.example, false);
            field(b, "example_translation", e.exampleTranslation, false);
            field(b, "engine", e.engine, false);
            field(b, "created_at", e.createdAt, false);
            field(b, "updated_at", e.updatedAt.isEmpty() ? e.createdAt : e.updatedAt, true);
            b.append(i == entries.size() - 1 ? "    }\n" : "    },\n");
        }
        b.append("  ]\n}\n");
        return b.toString();
    }

    private static void field(StringBuilder b, String name, String value, boolean last) {
        b.append("      ").append(quote(name)).append(": ").append(quote(value)).append(last ? "\n" : ",\n");
    }

    /** JSON 字符串转义: 引号、反斜杠和控制字符; 中文原样输出(相当于 ensure_ascii=False)。 */
    static String quote(String s) {
        StringBuilder b = new StringBuilder(s.length() + 2).append('"');
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            switch (c) {
                case '"': b.append("\\\""); break;
                case '\\': b.append("\\\\"); break;
                case '\n': b.append("\\n"); break;
                case '\r': b.append("\\r"); break;
                case '\t': b.append("\\t"); break;
                default:
                    if (c < 0x20) {
                        b.append(String.format("\\u%04x", (int) c));
                    } else {
                        b.append(c);
                    }
            }
        }
        return b.append('"').toString();
    }
}
