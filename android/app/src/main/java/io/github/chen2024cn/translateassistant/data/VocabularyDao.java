package io.github.chen2024cn.translateassistant.data;

import androidx.room.Dao;
import androidx.room.Insert;
import androidx.room.OnConflictStrategy;
import androidx.room.Query;
import androidx.room.Update;

import java.util.List;

@Dao
public interface VocabularyDao {
    /** 最新收藏在前, 与桌面端导出顺序一致。 */
    @Query("SELECT * FROM vocabulary ORDER BY created_at DESC")
    List<VocabularyEntry> all();

    /**
     * 词头前缀匹配或释义包含。参数由 Room 绑定, 不拼 SQL。
     * LIKE 里的 % 和 _ 是通配符, 调用方传入前要先转义, 见 MainActivity#likeEscape。
     */
    @Query("SELECT * FROM vocabulary WHERE word_key LIKE :prefix || '%' ESCAPE '\\' "
            + "OR meaning LIKE '%' || :text || '%' ESCAPE '\\' ORDER BY created_at DESC")
    List<VocabularyEntry> search(String prefix, String text);

    @Query("SELECT COUNT(*) FROM vocabulary")
    int count();

    /** ABORT: 合并计划只插入本地没有的词, 主键冲突说明计划算错了, 应当整批回滚而不是悄悄覆盖。 */
    @Insert(onConflict = OnConflictStrategy.ABORT)
    void insert(List<VocabularyEntry> entries);

    @Update
    void update(List<VocabularyEntry> entries);

    @Query("SELECT * FROM vocabulary WHERE word_key = :key LIMIT 1")
    VocabularyEntry find(String key);

    /** 收藏: 已经在词库里就什么都不做(返回 -1), 不覆盖原来的收藏时间和释义。 */
    @Insert(onConflict = OnConflictStrategy.IGNORE)
    long insertIgnore(VocabularyEntry entry);

    @Query("DELETE FROM vocabulary WHERE word_key = :key")
    int delete(String key);
}
