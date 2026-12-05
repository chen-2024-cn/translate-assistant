package io.github.chen2024cn.translateassistant.data;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.OffsetDateTime;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.time.format.DateTimeParseException;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.List;

/**
 * 读桌面端导出的词库 JSON(格式见仓库 README「词库文件格式」), 规则移植自 vocabulary_import.py:
 * <ul>
 *   <li>文件级问题(不是 JSON / 不是本格式 / 版本太新 / 缺 entries) → 抛 {@link ImportFormatException}, 一条都不导;</li>
 *   <li>单条问题(字段不是文本 / 过长 / 词头不对 / 没释义) → 跳过并计数, 不拖垮整批。</li>
 * </ul>
 * 文件来自别的设备或手工编辑, 一律当不可信输入。
 */
public final class VocabularyJson {
    public static final String FORMAT = "translate-assistant.vocabulary";
    public static final int VERSION = 1;
    public static final int MAX_FILE_BYTES = 20 * 1024 * 1024;
    public static final int MAX_FIELD_CHARS = 4000;
    private static final DateTimeFormatter SECONDS = DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ss");

    private VocabularyJson() {
    }

    public static final class Parsed {
        public final List<VocabularyEntry> items;
        public final int skipped;

        Parsed(List<VocabularyEntry> items, int skipped) {
            this.items = items;
            this.skipped = skipped;
        }
    }

    public static Parsed parse(String text, ZoneId zone) throws ImportFormatException {
        if (text.startsWith("\uFEFF")) {
            text = text.substring(1);     // 对齐 Python 的 utf-8-sig: 记事本另存的文件带 BOM
        }
        JSONObject document;
        try {
            document = new JSONObject(text);
        } catch (JSONException e) {
            throw new ImportFormatException("不是有效的 JSON 文件");
        }
        if (!FORMAT.equals(document.opt("format"))) {
            throw new ImportFormatException("这个 JSON 不是翻译助手导出的词库文件");
        }
        Object version = document.opt("version");
        if (!(version instanceof Integer) || (Integer) version < 1) {
            throw new ImportFormatException("词库文件缺少版本号");
        }
        if ((Integer) version > VERSION) {
            // 新版本可能改了字段含义: 宁可拒绝, 也不按旧理解把数据导歪
            throw new ImportFormatException("文件来自更新版本(格式 v" + version + "), 请先升级 App");
        }
        Object entries = document.opt("entries");
        if (!(entries instanceof JSONArray)) {
            throw new ImportFormatException("词库文件缺少 entries 列表");
        }
        JSONArray array = (JSONArray) entries;
        List<VocabularyEntry> items = new ArrayList<>();
        int skipped = 0;
        for (int i = 0; i < array.length(); i++) {
            Object raw = array.opt(i);
            try {
                if (!(raw instanceof JSONObject)) {
                    throw new IllegalArgumentException("词条不是对象");
                }
                items.add(item((JSONObject) raw, zone));
            } catch (IllegalArgumentException e) {
                skipped++;
            }
        }
        return new Parsed(items, skipped);
    }

    private static VocabularyEntry item(JSONObject raw, ZoneId zone) {
        String word = text(raw.opt("word"));
        String meaning = text(raw.opt("meaning"));
        String normalized = EnglishWord.of(word);
        if (!normalized.isEmpty()) {
            word = normalized;
        } else if (word.isEmpty()) {
            // JSON 是无损备份, 旧版中文词头原样还原; 只有空词头才算坏行
            throw new IllegalArgumentException("缺少词头");
        }
        if (meaning.isEmpty()) {
            throw new IllegalArgumentException("缺少释义");
        }
        VocabularyEntry entry = new VocabularyEntry();
        entry.wordKey = WordKey.of(word);
        entry.word = word;
        entry.meaning = meaning;
        entry.example = text(raw.opt("example"));
        entry.exampleTranslation = text(raw.opt("example_translation"));
        entry.engine = text(raw.opt("engine"));
        entry.createdAt = timestamp(raw.opt("created_at"), zone);
        entry.updatedAt = entry.createdAt;
        return entry;
    }

    /** null 视为空串; 不是字符串或超长就判坏行。 */
    static String text(Object value) {
        if (value == null || value == JSONObject.NULL) {
            return "";
        }
        if (!(value instanceof String)) {
            throw new IllegalArgumentException("字段不是文本");
        }
        String s = Text.strip((String) value);
        if (s.length() > MAX_FIELD_CHARS) {
            throw new IllegalArgumentException("字段过长");
        }
        return s;
    }

    /**
     * 规范成库里的格式: 无时区、精确到秒。带时区的换算成本机时区; 认不出用当前时间,
     * 不因时间坏掉丢整条词(与桌面端 _timestamp 相同)。
     */
    static String timestamp(Object value, ZoneId zone) {
        String s;
        try {
            s = text(value).replace(' ', 'T');
        } catch (IllegalArgumentException e) {
            s = "";
        }
        LocalDateTime parsed = null;
        try {
            parsed = OffsetDateTime.parse(s).atZoneSameInstant(zone).toLocalDateTime();
        } catch (DateTimeParseException ignored) {
            try {
                parsed = LocalDateTime.parse(s);
            } catch (DateTimeParseException ignoredToo) {
                try {
                    parsed = LocalDate.parse(s).atStartOfDay();
                } catch (DateTimeParseException ignoredAgain) {
                    parsed = LocalDateTime.now(zone);
                }
            }
        }
        return parsed.truncatedTo(ChronoUnit.SECONDS).format(SECONDS);
    }
}
