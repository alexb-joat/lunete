# SPDX-License-Identifier: AGPL-3.0-or-later
# Part of Lunete; additional terms under section 7 of the licence are in NOTICE.
"""Reading the change log: who changed what, when and why (the Log tab's data).

Read only. The store file is opened with SQLite's `mode=ro`, so this module can't write the log, the view or
the meta table, and a missing store reads as an empty log (it is never made here). `ops.apply` stays the one
writer (architecture section 4).

Each change comes back as one row:
- `seq`, `at` (ms since the epoch, from the change's clock stamp), `kind` and `target` (an item id);
- `who`: `{kind, name, model?}` where kind is `person`, `ai`, `connector` or `store`. A person is the
  install's owner ("You") today; an AI carries its model name only when its change recorded one;
- `what`: a short summary in words, built from the kind and the patch's keys. It names fields, never their
  values, and never shows payload content. It names the item by its title at the time of the change, so
  a later rename doesn't rewrite older rows;
- `reason`: the change's own reason, when it gave one;
- for a refusal (`refused: true`): `who` is whoever sent the refused change, `what` names the refused kind
  and `refused_because` the store's reason. A refusal never holds the refused patch (ops.py), so there is
  none to show;
- a change whose stored text can't be read comes back as `kind: "unreadable"` with the fix in `what`, so one
  damaged row never hides the rest of the page.

Paging is newest first by `seq`: pass the last row's `seq` as `before` to get the next page.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from .ids import parse_stamp

PAGE = 50
MAX_PAGE = 200
WHO_KINDS = {"person": "human", "ai": "agent", "connector": "connector"}


def _j(path: str) -> str:
    """A JSON field of a stored change in SQL, NULL for a damaged row (json_extract alone raises on bad JSON)."""
    return f"(CASE WHEN json_valid(text) THEN json_extract(text, '{path}') END)"


# The kind of whoever sent a change: a refusal's sender is in its patch, every other change's in its actor.
_ACTOR_KIND = f"COALESCE({_j('$.patch.refused_actor.kind')}, {_j('$.actor.kind')})"
_ITEM = (f"(target = :item OR {_j('$.target.to')} = :item OR {_j('$.patch.target')} = :item "
         f"OR {_j('$.patch.target.from')} = :item OR {_j('$.patch.target.to')} = :item)")


class LogError(Exception):
    """The log can't be read. The message names the cause and the fix."""


def _ro_uri(path) -> str:
    """SQLite's read-only URI for a file: `file:///C:/...` on Windows, `file:///home/...` elsewhere, with
    spaces, `?`, `#` and `%` escaped."""
    return Path(path).resolve().as_uri() + "?mode=ro"


def _open(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(_ro_uri(path), uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    return conn


def who(actor: dict | None, owner: str | None) -> dict:
    actor = actor if isinstance(actor, dict) else {}
    kind = actor.get("kind")
    if kind == "human":
        mine = owner is not None and actor.get("id") == owner
        return {"kind": "person", "name": "You" if mine else "A person"}
    if kind == "agent":
        out = {"kind": "ai", "name": str(actor.get("id") or "AI")}
        if isinstance(actor.get("model"), str) and actor["model"]:
            out["model"] = actor["model"]
        return out
    if kind == "connector":
        return {"kind": "connector", "name": str(actor.get("id") or "a connector")}
    return {"kind": "store", "name": "Lunete"}


def _names(keys) -> str:
    keys = sorted(keys)
    return ", ".join(keys[:4]) + (f" and {len(keys) - 4} more" if len(keys) > 4 else "")


# What a refused change tried to do, in words, and the word before the item's title (a refusal keeps the kind, never
# the patch, so the words can't say more than this).
TRIED = {"item.create": ("create", ""), "item.update": ("change", ""), "item.status": ("move", ""),
         "item.delete": ("delete", ""), "item.restore": ("bring back", ""), "link.add": ("link", ""),
         "link.remove": ("unlink", "")}


# A refusal reason written in the store's own terms, said for the person reading the Log (the log line keeps the original).
BECAUSE = {"agent writes wait for B4": "an AI can't change items on its own yet"}


def what(kind: str, target, patch: dict, title: str | None = None) -> str:
    """A short summary of one accepted change, in words. Field names only, never values or payload content."""
    patch = patch if isinstance(patch, dict) else {}
    thing = f"“{title}”" if title else "an item"
    if kind == "item.create":
        return f"created {patch.get('kind', 'item')} {thing}"
    if kind == "item.update":
        parts = (["title"] if "title" in patch else []) + sorted((patch.get("fields") or {}).keys())
        return f"changed {_names(parts)} on {thing}" if parts else f"updated {thing}"
    if kind == "item.status":
        return f"moved {thing} from {patch.get('from', '?')} to {patch.get('to', '?')}"
    if kind == "item.delete":
        return f"deleted {thing}"
    if kind == "item.restore":
        return f"restored {thing}"
    if kind in ("link.add", "link.remove"):
        rel = target.get("rel", "?") if isinstance(target, dict) else "?"
        return f"{'linked' if kind == 'link.add' else 'unlinked'} {thing} ({rel})"
    if kind == "agent.sponsor":
        return f"changed the sponsor of {thing}"
    if kind == "payload.set":
        return f"attached content to {thing}"
    if kind == "payload.erase":
        return f"erased the content of {thing}"
    return f"{kind} on {thing}"


def _target_id(target):
    """The item a change aimed at, as its id string; None for anything else (a damaged row can hold any JSON there)."""
    if isinstance(target, dict):
        target = target.get("from")
    return target if isinstance(target, str) else None


def read(path: Path, *, before: int | None = None, limit: int = PAGE, who_kind: str | None = None,
         item: str | None = None) -> dict:
    """One page of the log, newest first. Returns {"changes": [...], "next": seq or None, "exists": bool}.

    `who_kind` is `person`, `ai` or `connector`; `item` is an item id (changes to it, links from or to it,
    and refusals aimed at it)."""
    if who_kind is not None and who_kind not in WHO_KINDS:
        raise LogError(f"who={who_kind!r}: use person, ai or connector")
    limit = max(1, min(int(limit), MAX_PAGE))
    path = Path(path)
    if not path.exists():
        return {"changes": [], "next": None, "exists": False}
    try:
        conn = _open(path)
    except sqlite3.Error as e:
        raise LogError(f"{path} can't be opened ({e}); run `lunete graph check`") from None
    try:
        owner = conn.execute("SELECT value FROM meta WHERE key = 'owner'").fetchone()
        owner = owner["value"] if owner else None
        sql = "SELECT seq, kind, text FROM ops WHERE 1=1"
        args: dict = {}
        if before is not None:
            sql += " AND seq < :before"
            args["before"] = int(before)
        if who_kind is not None:
            sql += f" AND {_ACTOR_KIND} = :who"
            args["who"] = WHO_KINDS[who_kind]
        if item is not None:
            sql += f" AND {_ITEM}"
            args["item"] = item
        rows = conn.execute(sql + " ORDER BY seq DESC LIMIT :limit", dict(args, limit=limit + 1)).fetchall()
        more = len(rows) > limit
        rows = rows[:limit]
        envs = [(r["seq"], _decode(r["text"])) for r in rows]
        ids = {i for _, e in envs if e for i in [_target_id(e.get("target") if e.get("kind") != "refusal"
                                                             else _patch(e).get("target"))] if i}
        titles, named = {}, {}
        if ids:
            wanted = json.dumps(sorted(ids))
            titles = {r["id"]: r["title"] for r in conn.execute(
                "SELECT id, title FROM items WHERE id IN (SELECT value FROM json_each(?))", (wanted,))}
            # Every title each item had up to this page, oldest first: a row names the item as it was then.
            for r in conn.execute(
                    "SELECT seq, target, title FROM (SELECT seq, target, CASE WHEN json_valid(text) "
                    "THEN json_extract(text, '$.patch.title') END AS title FROM ops "
                    "WHERE kind IN ('item.create', 'item.update') AND target IN (SELECT value FROM json_each(?)) "
                    "AND seq <= ?) WHERE title != '' ORDER BY seq", (wanted, envs[0][0])):
                if isinstance(r["title"], str):
                    named.setdefault(r["target"], []).append((r["seq"], r["title"]))
    except sqlite3.Error as e:
        raise LogError(f"{path}: the log can't be read ({e}); run `lunete graph check`") from None
    finally:
        conn.close()
    out = []
    for seq, env in envs:
        try:
            out.append(_row(dict(env, seq=seq), owner, _title_at(titles, named, seq)) if env else _unreadable(seq))
        except (KeyError, TypeError, AttributeError, ValueError):
            out.append(_unreadable(seq))
    return {"changes": out, "next": out[-1]["seq"] if more and out else None, "exists": True}


def _title_at(titles: dict, named: dict, seq: int):
    """The item's title as it stood after change `seq` (its current title when the log never set one)."""
    def title(tid):
        then = [t for s, t in named.get(tid, ()) if s <= seq]
        return then[-1] if then else titles.get(tid)
    return title


def _decode(text) -> dict | None:
    """One stored change, or None when its text isn't a JSON object (the row then reads as unreadable)."""
    try:
        env = json.loads(text)
    except (TypeError, ValueError):
        return None
    return env if isinstance(env, dict) else None


def _patch(env: dict) -> dict:
    return env.get("patch") if isinstance(env.get("patch"), dict) else {}


def _unreadable(seq: int) -> dict:
    """A damaged change still takes its place in the log, so the rest of the page reads and the owner sees the fix."""
    return {"seq": seq, "at": None, "kind": "unreadable", "refused": False, "who": {"kind": "store", "name": "Lunete"},
            "what": "this change can't be read; run `lunete graph check`"}


def _row(env: dict, owner: str | None, title) -> dict:
    try:
        at = parse_stamp(env.get("hlc", ""))[0]
    except (ValueError, TypeError):
        at = None
    patch = _patch(env)
    if env.get("kind") == "refusal":
        tid = _target_id(patch.get("target"))
        refused_kind = patch.get("kind")
        verb = TRIED.get(refused_kind, ("make a change", " to"))
        thing = f"{verb[1]} “{title(tid)}”" if title(tid) else ""
        row = {"seq": env["seq"], "at": at, "kind": "refusal", "refused": True,
               "who": who(patch.get("refused_actor"), owner),
               "what": (f"tried to {verb[0]}{thing}" if refused_kind else "sent a change that didn't parse"),
               "refused_because": BECAUSE.get(str(patch.get("reason", "")), str(patch.get("reason", "")))}
        if refused_kind:
            row["refused_kind"] = refused_kind
        if tid:
            row["target"] = tid
        return row
    tid = _target_id(env.get("target"))
    row = {"seq": env["seq"], "at": at, "kind": env.get("kind"), "refused": False,
           "who": who(env.get("actor"), owner),
           "what": what(env.get("kind", ""), env.get("target"), patch, title(tid))}
    if tid:
        row["target"] = tid
    if isinstance(env.get("reason"), str) and env["reason"]:
        row["reason"] = env["reason"]
    return row
