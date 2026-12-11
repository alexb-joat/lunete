# SPDX-License-Identifier: AGPL-3.0-or-later
# Part of Lunete; additional terms under section 7 of the licence are in NOTICE.
"""The change log, read: order, paging, filters, refusals without their patch, and /api/log over real HTTP."""

import http.client
import json
import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path

from lunete import changes, graph, ops
from lunete.auth import Owner
from lunete.ids import item_uuid5, uuid7
from lunete.server import Hub, serve
from lunete.settings import Settings
from tests.test_lunete import free_port

from .test_graph import new_store


def apply(store, kind, target, patch, channel, reason=None):
    return ops.apply(store, ops.make(store, kind, target, patch, reason=reason), channel)


def sample(store):
    """A page change, a connector change, a refused AI write and a refused page write (with a secret in its patch)."""
    task = str(uuid7())
    assert apply(store, "item.create", task, {"kind": "task", "title": "Write the brief"}, "page",
                 reason="Alex asked for it")["ok"]
    doc = str(item_uuid5(store.org, "drive", "n-1"))
    assert apply(store, "item.create", doc, {"kind": "doc", "title": "Notes", "source": "drive",
                                             "external_id": "n-1"}, "connector:drive")["ok"]
    assert apply(store, "item.update", task, {"fields": {"due": "2026-12-01", "owner_note": "x"}}, "page")["ok"]
    assert not apply(store, "item.update", task, {"title": "ai title"}, "agent")["ok"]
    assert not apply(store, "item.update", task, {"title": "secret words", "class": "sealed"}, "page")["ok"]
    assert apply(store, "link.add", {"from": task, "rel": "relates", "to": doc}, {}, "page")["ok"]
    return task, doc


class Reading(unittest.TestCase):
    def setUp(self):
        self.s = new_store()
        self.addCleanup(shutil.rmtree, self.s.path.parent.parent, True)
        self.task, self.doc = sample(self.s)
        self.path = self.s.path

    def test_newest_first_with_who_what_and_why(self):
        rows = changes.read(self.path)["changes"]
        self.assertEqual([r["seq"] for r in rows], [6, 5, 4, 3, 2, 1])
        first = rows[-1]
        self.assertEqual(first["who"], {"kind": "person", "name": "You"})
        self.assertEqual(first["what"], "created task “Write the brief”")
        self.assertEqual(first["reason"], "Alex asked for it")
        self.assertEqual(first["target"], self.task)
        self.assertIsInstance(first["at"], int)
        self.assertEqual(rows[-2]["who"], {"kind": "connector", "name": "drive"})
        self.assertEqual(rows[-3]["what"], "changed due, owner_note on “Write the brief”")
        self.assertEqual(rows[0]["what"], "linked “Write the brief” (relates)")

    def test_refusals_show_as_refusals_and_never_their_patch(self):
        rows = changes.read(self.path)["changes"]
        ai, page = rows[2], rows[1]
        self.assertTrue(ai["refused"])
        self.assertEqual(ai["who"], {"kind": "ai", "name": "AI"})
        self.assertEqual(ai["what"], "tried to change “Write the brief”")
        self.assertEqual(ai["refused_because"], "an AI can't change items on its own yet")  # the store's reason, in words
        self.assertEqual(page["who"]["kind"], "person")
        self.assertEqual(page["refused_because"], "unknown key class")
        dumped = json.dumps(rows)
        self.assertNotIn("secret words", dumped)
        self.assertNotIn("ai title", dumped)
        self.assertNotIn("patch", dumped)

    def test_values_and_payload_content_never_show(self):
        dumped = json.dumps(changes.read(self.path))
        self.assertNotIn("2026-12-01", dumped)
        self.assertNotIn(self.s.meta["owner"], dumped)

    def test_paging(self):
        one = changes.read(self.path, limit=4)
        self.assertEqual([r["seq"] for r in one["changes"]], [6, 5, 4, 3])
        self.assertEqual(one["next"], 3)
        two = changes.read(self.path, limit=4, before=one["next"])
        self.assertEqual([r["seq"] for r in two["changes"]], [2, 1])
        self.assertIsNone(two["next"])

    def test_filter_by_who(self):
        seqs = lambda **kw: [r["seq"] for r in changes.read(self.path, **kw)["changes"]]
        self.assertEqual(seqs(who_kind="person"), [6, 5, 3, 1])
        self.assertEqual(seqs(who_kind="ai"), [4])
        self.assertEqual(seqs(who_kind="connector"), [2])
        with self.assertRaises(changes.LogError):
            changes.read(self.path, who_kind="store")

    def test_filter_by_item_takes_links_and_refusals(self):
        seqs = lambda **kw: [r["seq"] for r in changes.read(self.path, **kw)["changes"]]
        self.assertEqual(seqs(item=self.task), [6, 5, 4, 3, 1])
        self.assertEqual(seqs(item=self.doc), [6, 2])
        self.assertEqual(seqs(item=self.task, who_kind="ai"), [4])

    def test_reading_writes_nothing(self):
        before = self.path.read_bytes()
        changes.read(self.path, who_kind="ai")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(graph.check(self.s)["ok"], True)

    def test_a_damaged_row_reads_as_unreadable_and_the_rest_of_the_page_still_reads(self):
        import sqlite3
        with sqlite3.connect(self.path) as c:
            c.execute("UPDATE ops SET text = 'not json' WHERE seq = 3")
            c.execute("UPDATE ops SET text = '[1, 2]' WHERE seq = 2")
            c.execute("""UPDATE ops SET text = '{"kind": "refusal", "patch": [1]}' WHERE seq = 4""")
        c.close()
        rows = {r["seq"]: r for r in changes.read(self.path)["changes"]}
        self.assertEqual(sorted(rows), [1, 2, 3, 4, 5, 6])
        for seq in (2, 3):
            self.assertEqual(rows[seq]["kind"], "unreadable")
            self.assertIn("lunete graph check", rows[seq]["what"])
        self.assertEqual(rows[4]["what"], "sent a change that didn't parse")  # a patch that isn't an object
        self.assertEqual(rows[1]["what"], "created task “Write the brief”")
        self.assertEqual([r["seq"] for r in changes.read(self.path, who_kind="person")["changes"]], [6, 5, 1])
        self.assertEqual([r["seq"] for r in changes.read(self.path, item=self.task)["changes"]], [6, 5, 3, 1])  # 3 keeps its target column

    def test_rows_name_the_item_as_it_was_then_not_after_a_later_rename(self):
        assert apply(self.s, "item.update", self.task, {"title": "Final brief"}, "page")["ok"]
        rows = {r["seq"]: r for r in changes.read(self.path)["changes"]}
        self.assertEqual(rows[7]["what"], "changed title on “Final brief”")
        self.assertEqual(rows[1]["what"], "created task “Write the brief”")
        self.assertEqual(rows[3]["what"], "changed due, owner_note on “Write the brief”")
        self.assertEqual(rows[4]["what"], "tried to change “Write the brief”")
        self.assertEqual(rows[6]["what"], "linked “Write the brief” (relates)")
        older = changes.read(self.path, before=7)["changes"]  # a later page still knows the old name
        self.assertEqual(older[-1]["what"], "created task “Write the brief”")

    def test_a_store_under_an_awkward_folder_name_reads(self):
        odd = Path(tempfile.mkdtemp()) / ("a b#%20c" if os.name == "nt" else "a b?#%20c")  # Windows forbids ? in names
        self.addCleanup(shutil.rmtree, odd.parent, True)
        odd.mkdir()
        import sqlite3
        src, dst = sqlite3.connect(self.path), sqlite3.connect(odd / "personal.db")
        src.backup(dst)
        src.close(); dst.close()
        self.assertEqual(len(changes.read(odd / "personal.db")["changes"]), 6)

    def test_a_missing_store_is_an_empty_log_and_is_not_made(self):
        missing = Path(tempfile.mkdtemp()) / "graph" / "personal.db"
        self.addCleanup(shutil.rmtree, missing.parent.parent, True)
        self.assertEqual(changes.read(missing), {"changes": [], "next": None, "exists": False})
        self.assertFalse(missing.exists())

    def test_ai_model_shows_when_the_change_recorded_one(self):
        self.assertEqual(changes.who({"kind": "agent", "id": "reviewer", "model": "claude-opus-5-5"}, None),
                         {"kind": "ai", "name": "reviewer", "model": "claude-opus-5-5"})
        self.assertEqual(changes.who({"kind": "human", "id": "other"}, "me"), {"kind": "person", "name": "A person"})


class Api(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home, True)
        self.store = graph.Store.create(self.home / "graph" / "personal.db", "personal")
        self.addCleanup(self.store.close)
        self.task, _ = sample(self.store)
        self.port = free_port()
        owner = Owner(self.home)
        self.httpd = serve(Hub("demo", [], None, {}), self.home, self.port, None, owner,
                           Settings(self.home / "settings.json"), changes=self.store.path)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def get(self, path):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.request("GET", path, headers={"Host": f"127.0.0.1:{self.port}"})
        r = c.getresponse()
        out = r.status, json.loads(r.read() or b"{}")
        c.close()
        return out

    def test_reads_like_other_owner_data(self):
        status, body = self.get("/api/log?limit=2")
        self.assertEqual(status, 200)
        self.assertEqual([r["seq"] for r in body["changes"]], [6, 5])
        self.assertEqual(body["next"], 5)
        status, body = self.get(f"/api/log?who=ai&item={self.task}")
        self.assertEqual([r["seq"] for r in body["changes"]], [4])

    def test_bad_input_says_what_to_send(self):
        self.assertEqual(self.get("/api/log?before=x")[1], {"error": "before must be a number"})
        for bad in ("%C2%B2", "99999999999999999999", "-1", "1.5"):  # "²" passes isdigit(); a huge one overflows SQLite
            self.assertEqual(self.get(f"/api/log?before={bad}"), (400, {"error": "before must be a number"}), bad)
            self.assertEqual(self.get(f"/api/log?limit={bad}"), (400, {"error": "limit must be a number"}), bad)
        self.assertEqual(self.get("/api/log?who=robot"), (400, {"error": "who='robot': use person, ai or connector"}))
        self.assertEqual(self.get("/api/log?item=a%20b")[0], 400)

    def test_only_get_reads_it(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.request("POST", "/api/log", body=b"{}", headers={"Host": f"127.0.0.1:{self.port}",
                                                          "Content-Type": "application/json"})
        self.assertNotEqual(c.getresponse().status, 200)
        c.close()


if __name__ == "__main__":
    unittest.main()
