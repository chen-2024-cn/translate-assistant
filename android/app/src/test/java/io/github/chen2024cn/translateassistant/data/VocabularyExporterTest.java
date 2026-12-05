package io.github.chen2024cn.translateassistant.data;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import org.json.JSONObject;
import org.junit.Test;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.time.ZoneId;
import java.time.ZoneOffset;
import java.util.Arrays;
import java.util.Collections;
import java.util.List;

public class VocabularyExporterTest {
    private static VocabularyEntry entry(String word, String meaning, String example, String createdAt) {
        VocabularyEntry e = new VocabularyEntry();
        e.wordKey = WordKey.of(word);
        e.word = word;
        e.meaning = meaning;
        e.example = example;
        e.exampleTranslation = example.isEmpty() ? "" : "译文";
        e.engine = "百度词典";
        e.createdAt = createdAt;
        e.updatedAt = createdAt;
        return e;
    }

    private static final OffsetDateTime NOW = OffsetDateTime.of(2026, 12, 3, 10, 0, 0, 0, ZoneOffset.ofHours(8));

    @Test
    public void roundTripsThroughOwnImporterIncludingTrickyCharacters() throws Exception {
        List<VocabularyEntry> rows = Arrays.asList(
                entry("time", "n. 时间\nvt. 安排 \"引号\" \\ 反斜杠 / 斜杠\t制表", "Time flies.", "2026-12-03T09:00:00"),
                entry("收获", "harvest; gain", "", "2026-12-01T08:00:00"));
        String json = VocabularyExporter.toJson(rows, NOW);

        VocabularyJson.Parsed parsed = VocabularyJson.parse(json, ZoneId.of("Asia/Shanghai"));
        assertEquals(0, parsed.skipped);
        assertEquals(2, parsed.items.size());
        for (int i = 0; i < rows.size(); i++) {
            VocabularyEntry a = rows.get(i);
            VocabularyEntry b = parsed.items.get(i);
            assertEquals(a.word, b.word);
            assertEquals(a.meaning, b.meaning);
            assertEquals(a.example, b.example);
            assertEquals(a.exampleTranslation, b.exampleTranslation);
            assertEquals(a.createdAt, b.createdAt);
        }
    }

    @Test
    public void headerMatchesDesktopFormat() throws Exception {
        String json = VocabularyExporter.toJson(Collections.singletonList(
                entry("time", "n. 时间", "", "2026-12-03T09:00:00")), NOW);
        JSONObject o = new JSONObject(json);
        assertEquals("translate-assistant.vocabulary", o.getString("format"));
        assertEquals(1, o.getInt("version"));
        assertEquals(1, o.getInt("count"));
        assertEquals("2026-12-03T10:00:00+08:00", o.getString("exported_at"));
        // 中文原样输出(人能直接读), 不转成 \\uXXXX
        assertTrue(json.contains("\"meaning\": \"n. 时间\""));
        assertTrue(json.endsWith("}\n"));
    }

    @Test
    public void emptyVocabularyIsStillValidFile() throws Exception {
        String json = VocabularyExporter.toJson(Collections.emptyList(), NOW);
        assertEquals(0, VocabularyJson.parse(json, ZoneId.of("Asia/Shanghai")).items.size());
    }

    @Test
    public void fileNameCarriesDate() {
        assertEquals("翻译助手词库-20261203.json", VocabularyExporter.fileName(LocalDate.of(2026, 12, 3)));
    }

    /** 把样例导出写到 build 目录, 交给桌面端 Python 导入做跨端核对(见交付记录)。 */
    @Test
    public void writesSampleForDesktopCrossCheck() throws Exception {
        String dir = System.getProperty("export.sample.dir");
        if (dir == null) {
            return;
        }
        List<VocabularyEntry> rows = Arrays.asList(
                entry("time", "n. 时间\nvt. 安排 \"引号\" \\ 反斜杠", "Time flies.", "2026-12-03T09:00:00"),
                entry("收获", "harvest; gain", "", "2026-12-01T08:00:00"));
        Path out = Paths.get(dir, "android_export_sample.json");
        Files.createDirectories(out.getParent());
        Files.write(out, VocabularyExporter.toJson(rows, NOW).getBytes(StandardCharsets.UTF_8));
    }
}
