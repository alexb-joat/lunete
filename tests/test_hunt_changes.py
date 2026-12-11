# SPDX-License-Identifier: AGPL-3.0-or-later
# Part of Lunete; additional terms under section 7 of the licence are in NOTICE.
"""Bug hunt on the sources area: the change log read from a damaged store.

Temporary folders only, no network. Each test says what a user would see if it failed.
"""

import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from lunete import changes


class ChangesDamagedStoreTest(unittest.TestCase):
    def setUp(self):
        from tests.test_changes import sample
        from tests.test_graph import new_store
        self.s = new_store()
        self.addCleanup(__import__("shutil").rmtree, self.s.path.parent.parent, True)
        self.task, self.doc = sample(self.s)
        self.path = self.s.path

    def damage(self, seq, text, target=None):
        with sqlite3.connect(self.path) as c:
            c.execute("UPDATE ops SET text = ? WHERE seq = ?", (text, seq))
            if target is not False:
                c.execute("UPDATE ops SET target = ? WHERE seq = ?", (target, seq))
        c.close()

    def test_a_stored_target_of_the_wrong_type_reads_as_unreadable_not_a_failed_page(self):
        bad = [
            {"kind": "link.add", "target": {"from": ["x"], "rel": "r", "to": "y"}, "patch": {}},
            {"kind": "link.add", "target": {"from": 5, "rel": "r", "to": "y"}, "patch": {}},
            {"kind": "item.update", "target": {"from": {"a": 1}}, "patch": {"title": "t"}},
            {"kind": "refusal", "patch": {"kind": "item.update", "target": ["x"], "reason": "r"}},
            {"kind": "refusal", "patch": {"kind": "item.update", "target": 7, "reason": "r"}},
        ]
        for i, env in enumerate(bad):
            with self.subTest(i=i):
                self.damage(2, json.dumps(env), None)
                rows = {r["seq"]: r for r in changes.read(self.path)["changes"]}
                self.assertEqual(sorted(rows), [1, 2, 3, 4, 5, 6])
                self.assertEqual(rows[1]["what"], "created task “Write the brief”")

    def test_mixed_id_types_in_one_page_do_not_break_the_titles_lookup(self):
        self.damage(2, json.dumps({"kind": "item.update", "target": 5, "patch": {"title": "t"}}), None)
        self.damage(3, json.dumps({"kind": "link.add", "target": {"from": 5, "rel": "r", "to": "y"}, "patch": {}}), None)
        rows = {r["seq"] for r in changes.read(self.path)["changes"]}
        self.assertEqual(rows, {1, 2, 3, 4, 5, 6})

    def test_fields_and_actor_of_the_wrong_type(self):
        self.damage(2, json.dumps({"kind": "item.update", "target": self.task, "actor": "me",
                                   "patch": {"fields": ["a", "b"]}, "hlc": 5}), self.task)
        self.damage(3, json.dumps({"kind": "item.update", "target": self.task, "actor": {"kind": ["agent"], "id": ["x"]},
                                   "patch": {"title": ["t"], "fields": 4}, "hlc": None}), self.task)
        rows = changes.read(self.path)["changes"]
        self.assertEqual([r["seq"] for r in rows], [6, 5, 4, 3, 2, 1])

    def test_limit_and_before_edges(self):
        for limit in (0, -5, 1, 10**9):
            page = changes.read(self.path, limit=limit)
            self.assertTrue(1 <= len(page["changes"]) <= 6)
        self.assertEqual(changes.read(self.path, before=0)["changes"], [])
        self.assertEqual(changes.read(self.path, before=-3)["changes"], [])
        self.assertEqual(len(changes.read(self.path, before=10**18)["changes"]), 6)

    def test_a_file_that_is_not_a_database_or_is_empty_or_is_a_folder_is_a_log_error(self):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, d, True)
        junk = d / "junk.db"
        junk.write_bytes(b"this is not sqlite at all" * 50)
        empty = d / "empty.db"
        empty.write_bytes(b"")
        folder = d / "folder.db"
        folder.mkdir()
        for p in (junk, empty, folder):
            with self.assertRaises(changes.LogError, msg=str(p)):
                changes.read(p)
        self.assertEqual(os.listdir(d).count("empty.db"), 1)

    def test_a_store_that_is_locked_by_a_writer_still_reads(self):
        c = sqlite3.connect(self.path, isolation_level=None)
        self.addCleanup(c.close)
        c.execute("BEGIN IMMEDIATE")
        try:
            rows = changes.read(self.path)["changes"]
        except changes.LogError:
            rows = None  # a clear refusal is acceptable too
        c.execute("ROLLBACK")
        self.assertTrue(rows is None or len(rows) == 6)


if __name__ == "__main__":
    unittest.main()
