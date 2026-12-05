package io.github.chen2024cn.translateassistant.data;

import androidx.annotation.NonNull;
import androidx.room.ColumnInfo;
import androidx.room.Entity;
import androidx.room.Index;
import androidx.room.PrimaryKey;

/**
 * 一条收藏的单词。列名与桌面端 vocabulary 表、导出 JSON 的字段名一一对应,
 * 导入导出时不需要字段映射表。比桌面端多一列 updated_at: JSON v1 已带这个字段。
 */
@Entity(tableName = "vocabulary", indices = {@Index("created_at")})
public class VocabularyEntry {
    @PrimaryKey
    @NonNull
    @ColumnInfo(name = "word_key")
    public String wordKey = "";

    @NonNull
    public String word = "";

    @NonNull
    public String meaning = "";

    @NonNull
    @ColumnInfo(defaultValue = "")
    public String example = "";

    @NonNull
    @ColumnInfo(name = "example_translation", defaultValue = "")
    public String exampleTranslation = "";

    @NonNull
    @ColumnInfo(defaultValue = "")
    public String engine = "";

    /** ISO 8601, 无时区, 精确到秒, 例如 2026-12-03T09:30:00。字符串比较即时间先后。 */
    @NonNull
    @ColumnInfo(name = "created_at")
    public String createdAt = "";

    @NonNull
    @ColumnInfo(name = "updated_at")
    public String updatedAt = "";
}
