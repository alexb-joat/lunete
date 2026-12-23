# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""The graph store, 22 Dec 2026 hunt: `graph check` on damaged stores, and two programs making the store at once."""
import contextlib
import io
import os
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from lunete import __main__ as cli
from lunete import graph as G


class GraphHuntTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.path = Path(t.name) / "store" / "graph.db"

    def damaged(self, *sql):
        self.path.unlink(missing_ok=True)
        G.Store.create(self.path, "personal").close()
        c = sqlite3.connect(self.path)
        for s in sql:
            c.execute(s)
        c.commit()
        c.close()

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as e:
            cli.main(["graph", *argv, "--store", str(self.path)])
        return e.exception.code, err.getvalue()

    def test_check_reports_damage_instead_of_a_traceback(self):
        op = "insert into ops values(1, 'x', null, null, 'item.create', 'h', '{}', 'h')"
        for sql, words in ((op.format("[1]"), "change 1: stored text isn't a change"), (op.format('{"kind":"item.create","patch":5}'), "isn't a change"),
                           (op.format('{"kind":"item.create"}'), "replay failed"), ("drop table items", "view table items: can't be read"),
                           ("drop table ops", "is damaged"), ("delete from meta where key = 'org'", "is damaged"),
                           ("update meta set value = 'x' where key = 'applied_seq'", "applied_seq is -1"),
                           ("insert into meta values('hlc_high', 'junk')", "is damaged")):
            self.damaged(sql)
            code, err = self.run_cli("check")
            self.assertEqual(code, 1, sql)
            self.assertIn(words, err, sql)

    def test_rebuild_repairs_the_view_and_refuses_a_damaged_log(self):
        self.damaged("drop table items")
        self.assertIn(self.run_cli("rebuild")[0], (0, None))
        self.damaged("insert into ops values(1, 'x', null, null, 'item.create', 'h', '{\"kind\":\"item.create\"}', 'h')")
        code, err = self.run_cli("rebuild")
        self.assertEqual(code, 1)
        self.assertIn("can't be replayed", err)
        store = G.Store.open(self.path)
        self.addCleanup(store.close)
        with self.assertRaises(G.GraphError):
            G.rebuild(store)
        self.assertTrue(store.problem)  # still read-only

    def test_programs_starting_together_open_one_store(self):
        for _ in range(5):
            self.path.unlink(missing_ok=True)
            barrier, out = threading.Barrier(6), []

            def go(barrier=barrier, out=out):
                barrier.wait()
                try:
                    s = G.Store.open_or_create(self.path, "personal")
                    out.append(s.org)
                    s.close()
                except Exception as e:  # noqa: BLE001 - any failure is the finding
                    out.append(repr(e))
            threads = [threading.Thread(target=go) for _ in range(6)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(len(set(out)), 1, out)
        self.assertEqual(sorted(p.name for p in self.path.parent.iterdir() if ".new" in p.name), [])

    def test_a_disk_without_hard_links(self):
        with mock.patch.object(os, "link", side_effect=OSError(95, "Operation not supported")):
            G.Store.create(self.path, "org").close()
        store = G.Store.open(self.path)
        self.addCleanup(store.close)  # Windows can't remove the folder while the store is open
        self.assertEqual(store.space, "org")
        with self.assertRaisesRegex(G.GraphError, "already exists"):
            G.Store.create(self.path, "org")

    @unittest.skipUnless(os.name == "posix", "file modes")
    def test_the_store_is_private(self):
        G.Store.create(self.path, "personal").close()
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
