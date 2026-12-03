"""本地词库: SQLite 事务持久化,源码和打包版共用同一用户数据目录。"""
from contextlib import contextmanager, closing
from datetime import datetime
from pathlib import Path
import sqlite3

from PyQt5.QtCore import QObject, pyqtSignal

import settings
from vocabulary_entry import english_word


class VocabularyStore(QObject):
    changed = pyqtSignal()

    def __init__(self, path=None):
        super().__init__()
        self.path = Path(path) if path is not None else Path(settings.APP_DIR) / "vocabulary.db"
        # 内存缓存: word_key -> 行字典。None = 尚未加载(懒加载, 启动时不读表)。
        # 只在 GUI 线程用(面板与词库窗口同线程), 因此不加锁; 若将来搬进工作线程,
        # 这里必须换成 threading.RLock 或每个线程一份, 否则字典更新可能读到半成品。
        self._cache = None

    @contextmanager
    def _connection(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(str(self.path), timeout=3)) as db:
                db.row_factory = sqlite3.Row
                with db:
                    version = db.execute("PRAGMA user_version").fetchone()[0]
                    if version not in (0, 1, 2):
                        raise RuntimeError("词库版本不兼容,请保留数据并联系维护人员")
                    db.execute("""CREATE TABLE IF NOT EXISTS vocabulary (
                        word_key TEXT PRIMARY KEY,
                        word TEXT NOT NULL,
                        meaning TEXT NOT NULL,
                        engine TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        example TEXT NOT NULL DEFAULT '',
                        example_translation TEXT NOT NULL DEFAULT ''
                    )""")
                    # v1 -> v2: 加例句两列。必须"先探测再加", 因为老版本建的表里没有这两列,
                    # 而 CREATE TABLE IF NOT EXISTS 对已存在的表什么也不做。
                    if version < 2:
                        columns = {row["name"] for row in db.execute("PRAGMA table_info(vocabulary)")}
                        if "example" not in columns:
                            db.execute("ALTER TABLE vocabulary ADD COLUMN example TEXT NOT NULL DEFAULT ''")
                        if "example_translation" not in columns:
                            db.execute("ALTER TABLE vocabulary ADD COLUMN "
                                       "example_translation TEXT NOT NULL DEFAULT ''")
                        db.execute("PRAGMA user_version = 2")
                    # 校验已有表结构,不覆盖或清空不兼容数据。
                    db.execute("SELECT word_key, word, meaning, engine, created_at, "
                               "example, example_translation FROM vocabulary LIMIT 0")
                    yield db
        except (sqlite3.Error, OSError) as e:
            raise RuntimeError(f"词库读写失败: {e}") from e

    def add(self, word: str, meaning: str, engine: str = "") -> bool:
        word, meaning = english_word(word), meaning.strip()
        if not word or not meaning:
            raise ValueError("词库仅收藏翻译成功的英文单词和中文释义")
        created_at = datetime.now().isoformat(timespec="seconds")
        with self._connection() as db:
            cursor = db.execute(
                "INSERT INTO vocabulary (word_key, word, meaning, engine, created_at) "
                "VALUES (?, ?, ?, ?, ?) ON CONFLICT(word_key) DO NOTHING",
                (word.casefold(), word, meaning, engine, created_at),
            )
            added = cursor.rowcount == 1
        if added:
            # 缓存已加载时就地补进去: 面板"边打字边查"依赖这一点,
            # 否则刚收藏的词要等重启(或下一次 invalidate)才显示。
            if self._cache is not None:
                self._cache[word.casefold()] = {
                    "word_key": word.casefold(), "word": word, "meaning": meaning,
                    "engine": engine, "created_at": created_at,
                    "example": "", "example_translation": "",
                }
            self.changed.emit()
        return added

    def search(self, query: str = "") -> list:
        query = query.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{query}%"
        with self._connection() as db:
            rows = db.execute(
                "SELECT * FROM vocabulary WHERE word LIKE ? ESCAPE '\\' "
                "OR meaning LIKE ? ESCAPE '\\' ORDER BY created_at DESC, word_key",
                (pattern, pattern),
            ).fetchall()
        return [dict(row) for row in rows]

    def _load_cache(self) -> dict:
        """整表进内存, 进程内只读一次。

        为什么值得: 面板每次停手都要查一次词库, 而"开连接 + CREATE TABLE IF NOT EXISTS
        + PRAGMA user_version + 主键查询"这一串固定开销实测 1.42ms/次(5000 条),
        全表读一次 18ms 左右, 之后每次查询是字典命中 1.9µs —— 745 倍。
        词库是"读多写极少的千行集合", 正是缓存能赢的形状。
        """
        with self._connection() as db:
            rows = db.execute(
                "SELECT word_key, word, meaning, engine, created_at, example, example_translation "
                "FROM vocabulary"
            ).fetchall()
        self._cache = {row["word_key"]: dict(row) for row in rows}
        return self._cache

    def invalidate(self) -> None:
        """丢掉内存缓存, 下一次查询重新读表。

        什么时候需要: 别的进程/实例改了这个数据库(单实例应用正常不会发生),
        或者测试里绕过 add()/remove() 直接写库。不调也能用, 只是看不见外部改动。
        """
        self._cache = None

    def lookup(self, word: str):
        """按词头精确取一条释义(忽略大小写), 用于"边打字边显示词库释义"。

        与 search() 的差别: search 是给词库窗口用的模糊检索(命中部分匹配),
        这里是给输入框用的"这个词收藏过没有"——必须精确, 否则打 "hel" 就会
        弹出 "hello" 的释义, 用户以为输入法出错了。
        非单词(句子/中文/空串)直接返回 None, 不碰数据库也不碰缓存。
        """
        key = english_word(word)
        if not key:
            return None
        cache = self._cache if self._cache is not None else self._load_cache()
        row = cache.get(key.casefold())
        return dict(row) if row else None

    def candidates(self, prefix: str, limit: int = 10) -> list:
        """词头前缀候选, 给"打前几个字母就联想"准备的接口(面板暂未接入)。

        用内存表做 startswith, 不走 SQL 的 LIKE: 前缀匹配 + 排序对 5000 条实测 0.52ms
        (主键精确查询只要 1.9µs —— 前缀是"扫全表再排序", 量级不同, 别混为一谈)。
        排序先短后长、同长按字典序, 因为用户通常在打最短的那个词。
        不经过 english_word(): 旧词库里可能存着中文词头, 那条读取路径不该被拒收规则挡住。
        """
        prefix = (prefix or "").strip().casefold()
        if not prefix or limit <= 0:
            return []
        cache = self._cache if self._cache is not None else self._load_cache()
        hits = [row for key, row in cache.items() if key.startswith(prefix)]
        hits.sort(key=lambda row: (len(row["word"]), row["word"].casefold()))
        return [dict(row) for row in hits[:limit]]

    def set_example(self, word_key: str, sentence: str, translation: str = "") -> bool:
        """写入/刷新一条例句。返回是否命中该词条。

        为什么不 emit changed: 例句是详情页的局部补充, 广播出去会让词库窗口整表刷新、
        重建 QListWidget 并重置选中项 —— 用户正在看这条词, 却被刷新打断。
        调用方(词库窗口)自己重画当前详情即可。
        """
        sentence, translation = (sentence or "").strip(), (translation or "").strip()
        with self._connection() as db:
            updated = db.execute(
                "UPDATE vocabulary SET example = ?, example_translation = ? WHERE word_key = ?",
                (sentence, translation, word_key),
            ).rowcount == 1
        if updated and self._cache is not None:
            row = self._cache.get(word_key)
            if row is not None:
                row["example"] = sentence
                row["example_translation"] = translation
        return updated

    def merge_entries(self, items) -> dict:
        """导入用: 把一批已校验的词条并进词库, 规则是「保留本地、只补空字段」。

        - 本地没有的 word_key → 新增(保留文件里的收藏时间)。
        - 本地已有 → 释义不动, 只把本地为空的 example / example_translation / engine 补上。
        - 旧版中文词条按展示词头再匹配一次: CSV 里的 harvest 就是本地的「收获」, 不重复新增。
        - 同一批里重复出现的词只取第一次, 其余计入 duplicates。

        整批在一个事务里: 中途出错全部回滚, 不会导入一半。
        完成后丢掉缓存并 emit changed 一次, 而不是每条一次(几百条导入不该刷几百次界面)。
        """
        from vocabulary_entry import display_entry   # 只在导入时用, 避免启动多一次导入
        added = filled = unchanged = duplicates = 0
        seen = set()
        with self._connection() as db:
            local = {row["word_key"]: dict(row) for row in db.execute(
                "SELECT word_key, word, meaning, engine, created_at, example, example_translation "
                "FROM vocabulary")}
            alias = {}
            for key, row in local.items():
                shown = display_entry(row)
                if shown["legacy"] and shown["display_word"]:
                    alias.setdefault(shown["display_word"].casefold(), key)
            for item in items:
                key = item["word_key"]
                if key not in local and key in alias:
                    key = alias[key]
                if key in seen:
                    duplicates += 1
                    continue
                seen.add(key)
                row = local.get(key)
                if row is None:
                    db.execute(
                        "INSERT INTO vocabulary (word_key, word, meaning, engine, created_at, "
                        "example, example_translation) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (key, item["word"], item["meaning"], item["engine"], item["created_at"],
                         item["example"], item["example_translation"]))
                    added += 1
                    continue
                patch = {}
                if not (row["engine"] or "").strip() and item["engine"]:
                    patch["engine"] = item["engine"]
                # 例句和译文成对补: 本地没例句才整对拿文件的; 本地有例句缺译文时,
                # 只有文件里是同一句例句才补译文, 否则会把 A 句的译文配到 B 句上。
                if not (row["example"] or "").strip():
                    if item["example"]:
                        patch["example"] = item["example"]
                        patch["example_translation"] = item["example_translation"]
                elif (not (row["example_translation"] or "").strip() and item["example_translation"]
                      and row["example"].strip() == item["example"]):
                    patch["example_translation"] = item["example_translation"]
                if patch:
                    assignments = ", ".join(f"{field} = ?" for field in patch)   # 字段名来自上面的固定元组
                    db.execute(f"UPDATE vocabulary SET {assignments} WHERE word_key = ?",
                               (*patch.values(), key))
                    filled += 1
                else:
                    unchanged += 1
        if added or filled:
            self._cache = None
            self.changed.emit()
        return {"added": added, "filled": filled, "unchanged": unchanged, "duplicates": duplicates}

    def remove(self, word_key: str) -> bool:
        with self._connection() as db:
            removed = db.execute("DELETE FROM vocabulary WHERE word_key = ?", (word_key,)).rowcount == 1
        if removed:
            if self._cache is not None:
                self._cache.pop(word_key, None)
            self.changed.emit()
        return removed
