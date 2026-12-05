package io.github.chen2024cn.translateassistant.data;

import java.time.LocalDateTime;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.time.temporal.ChronoUnit;

/** 解析 + 合并 + 落库。整批在一个事务里: 中途失败全部回滚, 不会导入一半。 */
public final class VocabularyImporter {
    private VocabularyImporter() {
    }

    public static final class Result {
        public final int added;
        public final int filled;
        public final int unchanged;
        public final int skipped;

        Result(int added, int filled, int unchanged, int skipped) {
            this.added = added;
            this.filled = filled;
            this.unchanged = unchanged;
            this.skipped = skipped;
        }
    }

    public static Result importJson(AppDatabase db, String text) throws ImportFormatException {
        ZoneId zone = ZoneId.systemDefault();
        VocabularyJson.Parsed parsed = VocabularyJson.parse(text, zone);
        String now = LocalDateTime.now(zone).truncatedTo(ChronoUnit.SECONDS)
                .format(DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ss"));
        VocabularyDao dao = db.vocabulary();
        VocabularyMerger.Plan[] holder = new VocabularyMerger.Plan[1];
        db.runInTransaction(() -> {
            // 读本地和写入放在同一个事务: 读完到写之间不会有别的写入插进来
            VocabularyMerger.Plan plan = VocabularyMerger.plan(dao.all(), parsed.items, now);
            dao.insert(plan.inserts);
            dao.update(plan.updates);
            holder[0] = plan;
        });
        VocabularyMerger.Plan plan = holder[0];
        return new Result(plan.inserts.size(), plan.updates.size(), plan.unchanged,
                parsed.skipped + plan.duplicates);
    }
}
