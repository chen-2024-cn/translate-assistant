"""桌面端跑共享导入用例 tests/fixtures/vocabulary_import_v1.json。

Android 端 VocabularyImportFixtureTest 跑的是同一个文件: 两端合并规则一旦不一致,
总有一边的测试会挂, 而不是等用户同步时才发现手机和电脑的词库对不上。
"""
import json
from pathlib import Path
import tempfile
import unittest

from vocabulary_import import import_vocabulary, parse_json
from vocabulary_store import VocabularyStore

FIXTURE = Path(__file__).parent / "fixtures" / "vocabulary_import_v1.json"
FIELDS = ("word_key", "word", "meaning", "engine", "created_at", "example", "example_translation")


class TestSharedImportFixture(unittest.TestCase):
    def setUp(self):
        self.case = json.loads(FIXTURE.read_text(encoding="utf-8"))
        root = Path("artifacts") / "test-temp"
        root.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=root)
        self.dir = Path(self.temp.name)
        self.store = VocabularyStore(self.dir / "words.db")
        with self.store._connection() as db:
            for row in self.case["local"]:
                db.execute("INSERT INTO vocabulary (word_key, word, meaning, engine, created_at, example, "
                           "example_translation) VALUES (?, ?, ?, ?, ?, ?, ?)", [row[f] for f in FIELDS])
        self.store.invalidate()

    def tearDown(self):
        self.temp.cleanup()

    def test_merge_matches_expected(self):
        path = self.dir / "file.json"
        path.write_text(json.dumps(self.case["file"], ensure_ascii=False), encoding="utf-8")
        result = import_vocabulary(self.store, path)
        expected = self.case["expected"]
        self.assertEqual(result, {"added": expected["added"], "filled": expected["filled"],
                                  "unchanged": expected["unchanged"],
                                  "skipped": expected["skipped"] + expected["duplicates"]})
        rows = sorted(({f: e[f] for f in FIELDS} for e in self.store.search()), key=lambda r: r["word_key"])
        self.assertEqual(rows, sorted(expected["rows"], key=lambda r: r["word_key"]))

    def test_parse_skips_bad_rows(self):
        data = json.dumps(self.case["file"], ensure_ascii=False).encode("utf-8")
        items, skipped = parse_json(data)
        self.assertEqual(skipped, self.case["expected"]["skipped"])
        self.assertEqual(len(items), len(self.case["file"]["entries"]) - skipped)


if __name__ == "__main__":
    unittest.main()
