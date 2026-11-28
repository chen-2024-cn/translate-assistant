"""词库查询升级: 内存缓存 + 精确/前缀查询。

为什么要缓存: "边打字边查词库"这条路径每停一次就查一次库, 而词库是
"几百到几千行、极少变动"的集合 —— 典型的读多写极少的场景, 适合整表进内存。
升级后一次查询从"开连接 + 建表 DDL + PRAGMA + 主键查"变成一次字典命中。

这里锁死三件容易做错的事:
1. 缓存必须被本进程的写操作同步更新, 不能等到重启才看见;
2. 缓存过期时必须有显式的无效化入口(invalidate), 而不是靠"重启一下";
3. 缓存的键是 casefold 后的词头, 中文/大小写都不能被搞乱。
"""
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from vocabulary_store import VocabularyStore


class _StoreCase(unittest.TestCase):
    def setUp(self):
        root = Path("artifacts") / "test-temp"
        root.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=root)
        self.path = Path(self.temp.name) / "words.db"
        self.store = VocabularyStore(self.path)

    def tearDown(self):
        self.temp.cleanup()

    @staticmethod
    def _break_connection(store):
        """把访问数据库的入口打瘫: 之后任何一次真读库都会抛错。

        这样做是为了证明"这次查询真的没碰 SQLite", 而不是"碰了但恰好很快"。
        """
        def boom():
            raise AssertionError("缓存命中时不该再访问数据库")
        store._connection = boom


class CacheTests(_StoreCase):
    def test_second_lookup_never_touches_sqlite(self):
        self.store.add("time", "n. 时间", "百度翻译")
        self.assertEqual(self.store.lookup("time")["meaning"], "n. 时间")
        self._break_connection(self.store)
        self.assertEqual(self.store.lookup("Time")["meaning"], "n. 时间",
                         "缓存已加载时, 查询必须纯内存")

    def test_add_is_visible_immediately_without_reload(self):
        self.store.lookup("dummy")            # 触发首次加载, 此时表里没有 time
        self.store.add("time", "n. 时间", "百度翻译")
        self._break_connection(self.store)
        self.assertIsNotNone(self.store.lookup("time"),
                             "add 之后必须就地更新缓存, 否则面板要重启才看得见新词")

    def test_remove_is_visible_immediately(self):
        self.store.add("time", "n. 时间", "百度翻译")
        self.assertEqual(self.store.lookup("time")["meaning"], "n. 时间")
        self.store.remove("time")
        self._break_connection(self.store)
        self.assertIsNone(self.store.lookup("time"))

    def test_duplicate_add_keeps_first_meaning(self):
        self.store.lookup("warmup")           # 缓存先就位, 后面两次 add 才走"就地更新"分支
        self.store.add("time", "第一条", "a")
        self.store.add("time", "第二条", "b")
        self._break_connection(self.store)
        self.assertEqual(self.store.lookup("time")["meaning"], "第一条")

    def test_invalidate_picks_up_external_writes(self):
        other = VocabularyStore(self.path)
        self.store.lookup("warmup")           # 本实例先建缓存
        other.add("hello", "int. 喂", "百度翻译")
        self.assertIsNone(self.store.lookup("hello"),
                          "缓存没被通知时看不到别的实例写入 —— 这是设计边界, 不是 bug")
        self.store.invalidate()
        self.assertIsNotNone(self.store.lookup("hello"))

    def test_cache_does_not_break_search(self):
        self.store.add("time", "n. 时间", "百度翻译")
        self.store.lookup("time")
        self.assertEqual(len(self.store.search("时间")), 1)


class CandidateTests(_StoreCase):
    """前缀候选: 给"打前几个字母就联想"准备的接口, 面板暂未接入。"""

    def test_prefix_matches_are_sorted_short_first(self):
        for word in ("timeless", "time", "timer", "tim"):
            self.store.add(word, f"n. {word}", "百度翻译")
        self.assertEqual([row["word"] for row in self.store.candidates("tim")],
                         ["tim", "time", "timer", "timeless"])

    def test_prefix_is_case_insensitive(self):
        self.store.add("Time", "n. 时间", "百度翻译")
        self.assertEqual([row["word"] for row in self.store.candidates("TI")], ["Time"])

    def test_limit_is_respected(self):
        for word in ("aa", "ab", "ac", "ad"):
            self.store.add(word, "n. " + word, "百度翻译")
        self.assertEqual(len(self.store.candidates("a", limit=2)), 2)
        self.assertEqual(self.store.candidates("a", limit=0), [])
        self.assertEqual(self.store.candidates("a", limit=-1), [])

    def test_empty_prefix_returns_nothing(self):
        self.store.add("time", "n. 时间", "百度翻译")
        self.assertEqual(self.store.candidates(""), [])
        self.assertEqual(self.store.candidates("   "), [])

    def test_no_match_returns_empty(self):
        self.store.add("time", "n. 时间", "百度翻译")
        self.assertEqual(self.store.candidates("zzz"), [])

    def test_legacy_chinese_rows_are_reachable(self):
        """旧库里可能有中文词头。add() 会拒绝, 但读取路径不能因此瞎掉。

        这次用原生 SQL 造一行旧数据, 模拟从旧版本升级上来的词库。
        """
        self.store.add("time", "n. 时间", "百度翻译")     # 先把表建出来
        with closing(sqlite3.connect(str(self.path))) as db, db:
            db.execute("INSERT INTO vocabulary (word_key, word, meaning, engine, created_at)"
                       " VALUES (?, ?, ?, ?, ?)",
                       ("时间", "时间", "time", "legacy", "2026-01-01T00:00:00"))
        self.store.invalidate()
        self.assertEqual([row["word"] for row in self.store.candidates("时")], ["时间"])


class PerfTests(_StoreCase):
    @staticmethod
    def _key(index: int) -> str:
        """1000 以内的数字映射成字母: 词头必须是纯字母, 否则 english_word() 会拒收。"""
        return "word" + "".join(chr(ord("a") + int(d)) for d in f"{index:04d}")

    def test_lookup_is_faster_than_a_full_query(self):
        """升级前后的量级差异必须能被测出来, 否则"升级"只是说辞。"""
        import time

        self.store.lookup("warmup")                   # 先让 _connection 把表建出来
        with closing(sqlite3.connect(str(self.path))) as db, db:
            db.executemany(
                "INSERT INTO vocabulary (word_key, word, meaning, engine, created_at)"
                " VALUES (?, ?, ?, ?, ?)",
                [(self._key(i), f"word{i}", "n. 释义", "bench", "2026-01-01T00:00:00")
                 for i in range(2000)],
            )
        self.store.invalidate()
        probe = self._key(1)

        start = time.perf_counter()
        self.store.lookup(probe)                      # 首次: 加载整表
        load_ms = (time.perf_counter() - start) * 1000

        start = time.perf_counter()
        for _ in range(1000):
            self.store.lookup(probe)
        hit_ms = (time.perf_counter() - start) * 1000 / 1000

        print(f"\n[perf] 2000 rows: first load {load_ms:.2f} ms, "
              f"cached hit {hit_ms * 1000:.1f} us")
        self.assertGreater(len(self.store.candidates("word")), 0)
        self.assertLess(hit_ms, 0.5, "缓存命中不该超过 0.5ms")


if __name__ == "__main__":
    unittest.main()
