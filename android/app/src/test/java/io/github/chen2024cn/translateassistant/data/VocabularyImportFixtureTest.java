package io.github.chen2024cn.translateassistant.data;

import static org.junit.Assert.assertEquals;

import org.json.JSONArray;
import org.json.JSONObject;
import org.junit.Test;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.time.ZoneId;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;

/**
 * 跑与桌面端共用的导入用例 tests/fixtures/vocabulary_import_v1.json
 * (桌面端对应 tests/test_vocabulary_shared_fixture.py)。两端结果都必须等于文件里的 expected。
 */
public class VocabularyImportFixtureTest {
    private static final String[] FIELDS = {"word_key", "word", "meaning", "engine", "created_at",
            "example", "example_translation"};

    private static JSONObject fixture() throws Exception {
        Path path = Paths.get(System.getProperty("fixtures.dir"), "vocabulary_import_v1.json");
        return new JSONObject(new String(Files.readAllBytes(path), StandardCharsets.UTF_8));
    }

    private static VocabularyEntry entry(JSONObject o) throws Exception {
        VocabularyEntry e = new VocabularyEntry();
        e.wordKey = o.getString("word_key");
        e.word = o.getString("word");
        e.meaning = o.getString("meaning");
        e.engine = o.getString("engine");
        e.createdAt = o.getString("created_at");
        e.updatedAt = e.createdAt;
        e.example = o.getString("example");
        e.exampleTranslation = o.getString("example_translation");
        return e;
    }

    private static String row(VocabularyEntry e) {
        return String.join(" | ", e.wordKey, e.word, e.meaning, e.engine, e.createdAt, e.example,
                e.exampleTranslation);
    }

    private static String row(JSONObject o) throws Exception {
        List<String> values = new ArrayList<>();
        for (String f : FIELDS) {
            values.add(o.getString(f));
        }
        return String.join(" | ", values);
    }

    @Test
    public void mergeMatchesDesktopExpectation() throws Exception {
        JSONObject fixture = fixture();
        Map<String, VocabularyEntry> db = new TreeMap<>();
        JSONArray local = fixture.getJSONArray("local");
        for (int i = 0; i < local.length(); i++) {
            VocabularyEntry e = entry(local.getJSONObject(i));
            db.put(e.wordKey, e);
        }
        VocabularyJson.Parsed parsed = VocabularyJson.parse(fixture.getJSONObject("file").toString(),
                ZoneId.of("Asia/Shanghai"));
        VocabularyMerger.Plan plan = VocabularyMerger.plan(new ArrayList<>(db.values()), parsed.items,
                "2026-12-03T12:00:00");
        for (VocabularyEntry e : plan.inserts) {
            db.put(e.wordKey, e);
        }
        for (VocabularyEntry e : plan.updates) {
            db.put(e.wordKey, e);
        }

        JSONObject expected = fixture.getJSONObject("expected");
        assertEquals(expected.getInt("added"), plan.inserts.size());
        assertEquals(expected.getInt("filled"), plan.updates.size());
        assertEquals(expected.getInt("unchanged"), plan.unchanged);
        assertEquals(expected.getInt("duplicates"), plan.duplicates);
        assertEquals(expected.getInt("skipped"), parsed.skipped);

        List<String> want = new ArrayList<>();
        JSONArray rows = expected.getJSONArray("rows");
        for (int i = 0; i < rows.length(); i++) {
            want.add(row(rows.getJSONObject(i)));
        }
        List<String> got = new ArrayList<>();
        for (VocabularyEntry e : db.values()) {
            got.add(row(e));
        }
        want.sort(null);
        got.sort(null);
        assertEquals(String.join("\n", want), String.join("\n", got));
    }
}
