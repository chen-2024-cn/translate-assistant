package io.github.chen2024cn.translateassistant.data;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * 合并规则(与桌面端 VocabularyStore.merge_entries 相同, 用户确认过, 改动前先问):
 * <ul>
 *   <li>本地没有的词 → 新增, 保留文件里的收藏时间;</li>
 *   <li>本地已有 → 释义不动, 只补本地为空的 engine / 例句 / 例句译文;</li>
 *   <li>例句与译文成对补: 本地有例句缺译文时, 文件里是同一句才补译文;</li>
 *   <li>旧版中文词条按展示词头再对一次; 同一批重复的词只取第一次; 不删除任何本地词。</li>
 * </ul>
 * 纯计算, 不碰数据库: 单元测试不用起 Android 环境, 落库由调用方在一个事务里做。
 */
public final class VocabularyMerger {
    private VocabularyMerger() {
    }

    public static final class Plan {
        public final List<VocabularyEntry> inserts = new ArrayList<>();
        public final List<VocabularyEntry> updates = new ArrayList<>();
        public int unchanged;
        public int duplicates;
    }

    public static Plan plan(List<VocabularyEntry> local, List<VocabularyEntry> items, String now) {
        Map<String, VocabularyEntry> byKey = new HashMap<>();
        Map<String, String> alias = new HashMap<>();
        for (VocabularyEntry row : local) {
            byKey.put(row.wordKey, row);
        }
        for (VocabularyEntry row : local) {
            String shown = EnglishWord.legacyDisplayWord(row.word, row.meaning);
            if (!shown.isEmpty()) {
                alias.putIfAbsent(WordKey.of(shown), row.wordKey);
            }
        }
        Plan plan = new Plan();
        Set<String> seen = new HashSet<>();
        for (VocabularyEntry item : items) {
            String key = item.wordKey;
            if (!byKey.containsKey(key) && alias.containsKey(key)) {
                key = alias.get(key);
            }
            if (!seen.add(key)) {
                plan.duplicates++;
                continue;
            }
            VocabularyEntry row = byKey.get(key);
            if (row == null) {
                plan.inserts.add(item);
                continue;
            }
            VocabularyEntry patched = copy(row);
            boolean changed = false;
            if (Text.strip(row.engine).isEmpty() && !item.engine.isEmpty()) {
                patched.engine = item.engine;
                changed = true;
            }
            if (Text.strip(row.example).isEmpty()) {
                if (!item.example.isEmpty()) {
                    patched.example = item.example;
                    patched.exampleTranslation = item.exampleTranslation;
                    changed = true;
                }
            } else if (Text.strip(row.exampleTranslation).isEmpty() && !item.exampleTranslation.isEmpty()
                    && Text.strip(row.example).equals(item.example)) {
                patched.exampleTranslation = item.exampleTranslation;
                changed = true;
            }
            if (changed) {
                patched.updatedAt = now;
                plan.updates.add(patched);
            } else {
                plan.unchanged++;
            }
        }
        return plan;
    }

    private static VocabularyEntry copy(VocabularyEntry row) {
        VocabularyEntry c = new VocabularyEntry();
        c.wordKey = row.wordKey;
        c.word = row.word;
        c.meaning = row.meaning;
        c.example = row.example;
        c.exampleTranslation = row.exampleTranslation;
        c.engine = row.engine;
        c.createdAt = row.createdAt;
        c.updatedAt = row.updatedAt;
        return c;
    }
}
