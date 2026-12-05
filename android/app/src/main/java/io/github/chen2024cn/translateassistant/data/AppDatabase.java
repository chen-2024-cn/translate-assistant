package io.github.chen2024cn.translateassistant.data;

import android.content.Context;

import androidx.room.Database;
import androidx.room.Room;
import androidx.room.RoomDatabase;

@Database(entities = {VocabularyEntry.class}, version = 1)
public abstract class AppDatabase extends RoomDatabase {
    private static volatile AppDatabase instance;

    public abstract VocabularyDao vocabulary();

    /** 双重检查锁的单例: Room 建库开销大, 且多个实例各自缓存会导致读到旧数据。 */
    public static AppDatabase get(Context context) {
        if (instance == null) {
            synchronized (AppDatabase.class) {
                if (instance == null) {
                    instance = Room.databaseBuilder(context.getApplicationContext(),
                            AppDatabase.class, "vocabulary.db").build();
                }
            }
        }
        return instance;
    }
}
