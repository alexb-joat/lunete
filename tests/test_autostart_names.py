# SPDX-License-Identifier: AGPL-3.0-or-later
# Part of Lunete; additional terms under section 7 of the licence are in NOTICE.
"""Autostart under Lunete's own names, and the 0.5 login item it finds and moves.

Every system command goes through a fake: these tests never run systemctl, launchctl or PowerShell."""

import contextlib
import io
import json
import os
import re
import shlex
import tempfile
import unittest
from pathlib import Path, PurePosixPath
from unittest import mock

from lunete import autostart as a


def old_unit_text(folder: str, port: int) -> str:
    """What Lunete 0.5 wrote to ~/.config/systemd/user/hlidskjalv.service (abridged)."""
    return ("[Unit]\nDescription=Hlidskjalv: live view of your work in " + folder + "\n\n[Service]\n"
            f"WorkingDirectory={folder}\n"
            f"ExecStart=/usr/bin/python3 -m lunete watch {shlex.quote(folder)} --no-open --port {port}\n"
            "Restart=on-failure\n\n[Install]\nWantedBy=default.target\n")


class FakeSystemd:
    """systemctl --user and journalctl for unit files in a scratch XDG_CONFIG_HOME.

    A started unit "runs" the ExecStart it finds in its file: it takes that port unless another running
    unit holds it (then it fails, as a second Lunete on the same port does), and writes server.json
    in `home` as Lunete does once it is listening."""

    def __init__(self, home: Path, units: dict | None = None, broken: tuple = ()):
        self.home, self.broken, self.calls, self.seen, self.pid = home, set(broken), [], [], 100
        self.units = {name: {"enabled": False, "active": False, "pid": 0, **st} for name, st in (units or {}).items()}

    def unit(self, name):
        return self.units.setdefault(name, {"enabled": False, "active": False, "pid": 0})

    def port_of(self, name):
        f = a.unit_path(name)
        if not f.is_file():
            return None
        line = next((ln for ln in f.read_text().splitlines() if ln.startswith("ExecStart=")), "")
        return a._port_of(shlex.split(line[len("ExecStart="):]))

    def start(self, name):
        u, port = self.unit(name), self.port_of(name)
        if u["active"]:
            return
        if port is None or name in self.broken or any(
                o["active"] and self.port_of(n) == port for n, o in self.units.items() if n != name):
            u.update(active=False, failed=True)
            return
        self.pid += 1
        u.update(active=True, failed=False, pid=self.pid)
        (self.home / "server.json").write_text(json.dumps({"port": port, "pid": self.pid, "started": a._now()}))

    def story(self) -> list[str]:
        """The changes and checks, in order, as `enable --dry-run` names them; repeats folded."""
        out = []
        for args, new_file in self.seen:
            verb = args[2] if args[0] == "systemctl" else ""
            name = next((x for x in args[3:] if not x.startswith("-")), "")
            step = {"enable": "enable", "stop": "stop", "restart": "start", "start": "start", "disable": "remove"}.get(verb)
            if verb == "daemon-reload" and new_file and not any(x.startswith("write") for x in out):
                step, name = "write", a.UNIT
            elif verb == "show" and "ActiveState,SubState,MainPID" in args and name == a.UNIT:  # not the read before
                step = "check"
            if step and (not out or out[-1] != f"{step} {name}"):
                out.append(f"{step} {name}")
        return out

    def __call__(self, *args, timeout=15):
        self.calls.append(args)
        self.seen.append((args, a.unit_path().is_file()))
        if args[0] == "journalctl":
            return 0, "log line"
        if args[:2] != ("systemctl", "--user"):
            return 127, f"{args[0]} not found"
        verb, rest = args[2], [x for x in args[3:] if not x.startswith("-")]
        if verb == "daemon-reload":
            return 0, ""
        name = rest[0]
        if verb == "show":
            u = self.units.get(name)
            if u is None or not a.unit_path(name).is_file():
                return 0, "UnitFileState=\nActiveState=inactive\nSubState=dead\nMainPID=0\nFragmentPath="
            state = ("active", "running") if u["active"] else ("failed", "failed") if u.get("failed") else ("inactive", "dead")
            return 0, (f"UnitFileState={'enabled' if u['enabled'] else 'disabled'}\nActiveState={state[0]}\n"
                       f"SubState={state[1]}\nMainPID={u['pid'] if u['active'] else 0}\nFragmentPath={a.unit_path(name)}")
        u = self.unit(name)
        link = a.unit_path(name).parent / "default.target.wants" / name  # what the real one creates
        if verb == "enable":
            u["enabled"] = True
            link.parent.mkdir(parents=True, exist_ok=True)
            if not link.is_symlink():
                link.symlink_to(a.unit_path(name))
            if "--now" in args:
                self.start(name)
        elif verb == "disable":
            u["enabled"] = False
            link.unlink(missing_ok=True)
            if "--now" in args:
                u.update(active=False, pid=0)
        elif verb in ("start", "restart"):
            if verb == "restart":
                u.update(active=False, pid=0)
            self.start(name)
            if not u["active"]:
                return 1, f"Job for {name} failed because the control process exited with error code."
        elif verb == "stop":
            u.update(active=False, pid=0)
        return 0, ""


class Scratch(unittest.TestCase):
    """A scratch config folder and Lunete home; the system is Linux unless a test says otherwise."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp()).resolve()  # macOS /var is /private/var, Windows temp is RUNNER~1: compare real paths
        self.home = self.dir / "lunete-home"
        self.home.mkdir()
        self.folder = self.dir / "my project"
        self.folder.mkdir()
        self.clock = [1_000_000.0]  # a.time: _sleep moves it on, so a wait that never succeeds ends at once
        env = {"XDG_CONFIG_HOME": str(self.dir / "config"), "LUNETE_HOME": str(self.home),
               "LUNETE_TERMINAL": "", "HLIDSKJALV_TERMINAL": ""}
        for p in (mock.patch.dict(os.environ, env),
                  mock.patch.object(a, "system", lambda: "linux"),
                  mock.patch.object(a, "_now", lambda: self.clock[0]),
                  mock.patch.object(a, "_sleep", lambda s: self.clock.__setitem__(0, self.clock[0] + s))):
            p.start()
            self.addCleanup(p.stop)

    def fake(self, units=None, broken=()):
        f = FakeSystemd(self.home, units, broken)
        p = mock.patch.object(a, "_run", f)
        p.start()
        self.addCleanup(p.stop)
        return f

    def install_old(self, port=8790):
        f = a.unit_path(a.OLD_UNIT)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(old_unit_text(str(self.folder), port))
        link = f.parent / "default.target.wants" / f.name  # 0.5 enabled it
        link.parent.mkdir(exist_ok=True)
        link.symlink_to(f)

    def install_new(self):
        f = a.unit_path()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(a.render_unit(self.folder, 8788))


class FreshInstallTest(Scratch):
    def test_linux_installs_lunete_service(self):
        sd = self.fake()
        out = a.enable(self.folder, 8788, self.home)
        self.assertEqual(a.unit_path().name, "lunete.service")
        self.assertTrue(a.unit_path().is_file())
        self.assertFalse(a.unit_path(a.OLD_UNIT).exists())
        self.assertIn(("systemctl", "--user", "enable", "--now", "lunete.service"), sd.calls)
        self.assertFalse(any("hlidskjalv.service" in c for c in sd.calls))
        self.assertIn("journalctl --user -u lunete.service -f", out)
        self.assertIn("Description=Lunete: live view of your work in", a.unit_path().read_text())

    def test_macos_agent_and_windows_task_use_the_new_names(self):
        plist = a.render_plist(PurePosixPath("/Users/me/p"), 8788, PurePosixPath("/tmp/log"))
        self.assertIn("<key>Label</key><string>io.github.lunete.watch</string>", plist)
        self.assertEqual(a.plist_path().name, "io.github.lunete.watch.plist")
        task = a.render_task_script(PurePosixPath("C:/p"), 8788)
        self.assertIn("Register-ScheduledTask -TaskName 'Lunete' ", task)
        self.assertIn("Start-ScheduledTask -TaskName 'Lunete'", task)
        self.assertNotIn("Hlidskjalv", plist + task)


class StatusTest(Scratch):
    def lunete(self, st):
        return next(s for s in st["services"] if s["app"] == "Lunete")

    def test_neither_installed(self):
        self.fake()
        s = self.lunete(a.status(self.home))
        self.assertEqual((s["name"], s["installed"]), ("lunete.service", False))
        self.assertNotIn("move", s)
        self.assertNotIn("note", s)

    def test_only_the_new_one(self):
        self.install_new()
        self.fake({a.UNIT: {"enabled": True, "active": True, "pid": 7}})
        s = self.lunete(a.status(self.home))
        self.assertEqual((s["name"], s["installed"], s["enabled"], s["active"]), ("lunete.service", True, True, True))
        self.assertNotIn("move", s)

    def test_only_the_old_one_is_shown_as_it_is_and_says_how_to_move_it(self):
        self.install_old()
        sd = self.fake({a.OLD_UNIT: {"enabled": True, "active": True, "pid": 9}})
        st = a.status(self.home)
        s = self.lunete(st)
        self.assertEqual((s["name"], s["installed"], s["enabled"], s["active"], s["pid"]),
                         ("hlidskjalv.service", True, True, True, 9))  # what actually runs at login today
        self.assertEqual(s["file"], str(a.unit_path(a.OLD_UNIT)))
        self.assertEqual(s["move"], "python3 -m lunete autostart enable")
        self.assertIn("old name, hlidskjalv.service", s["note"])
        self.assertIn("to lunete.service", s["note"])
        self.assertIn(("journalctl", "--user", "-u", "hlidskjalv.service", "-n", "50", "-o", "short-iso", "--no-pager"),
                      sd.calls)  # its own logs
        text = a.format_status(st)
        self.assertIn("Lunete (systemd user unit hlidskjalv.service): ON, running", text)
        self.assertIn("  move:  python3 -m lunete autostart enable", text)
        self.assertTrue(all(c[2] in ("show", "-u") for c in sd.calls))  # status only reads

    def test_both_shows_the_new_one_and_names_the_leftover(self):
        self.install_old()
        self.install_new()
        self.fake({a.UNIT: {"enabled": True, "active": True, "pid": 7}, a.OLD_UNIT: {"enabled": True}})
        s = self.lunete(a.status(self.home))
        self.assertEqual((s["name"], s["active"]), ("lunete.service", True))
        self.assertEqual(s["old"], {"name": "hlidskjalv.service", "file": str(a.unit_path(a.OLD_UNIT)),
                                    "enabled": True, "active": False})
        self.assertIn("still installed next to lunete.service", s["note"])
        self.assertEqual(s["move"], "python3 -m lunete autostart enable")

    def test_windows_reads_both_task_names_in_one_call(self):
        calls = []

        def ps(*args, timeout=15):
            calls.append(args)
            return 0, "not installed\r\nReady\r\nnot installed\r\n"

        with mock.patch.object(a, "system", lambda: "windows"), mock.patch.object(a, "_run", ps):
            s = self.lunete(a.status(self.home))
        self.assertEqual(len(calls), 1)
        self.assertIn("'Lunete','Hlidskjalv','Trioditis LLM router'", calls[0][-1])
        self.assertEqual((s["name"], s["enabled"]), ("Hlidskjalv", True))
        self.assertEqual(s["move"], "python3 -m lunete autostart enable")

    def test_macos_finds_the_old_agent(self):
        home = self.dir / "mac-home"
        agents = home / "Library" / "LaunchAgents"
        agents.mkdir(parents=True)
        (agents / "io.github.hlidskjalv.watch.plist").write_text("<plist/>")
        with mock.patch.object(a, "system", lambda: "darwin"), mock.patch.object(Path, "home", lambda: home), \
                mock.patch.object(a, "_run", lambda *args, timeout=15: (113, "Could not find service")):
            s = self.lunete(a.status(self.home))
        self.assertEqual((s["name"], s["installed"]), ("io.github.hlidskjalv.watch", True))
        self.assertIn("to io.github.lunete.watch", s["note"])
        with mock.patch.object(a, "system", lambda: "darwin"), mock.patch.object(Path, "home", lambda: home):
            self.assertEqual(a.old_item()["folder"], None)  # found, though its plist says nothing
            plist = a.render_plist(PurePosixPath("/Users/me/my app"), 8790, PurePosixPath("/tmp/log"))
            (agents / "io.github.hlidskjalv.watch.plist").write_text(plist)
            self.assertEqual({k: a.old_item()[k] for k in ("name", "folder", "port")},
                             {"name": "io.github.hlidskjalv.watch", "folder": "/Users/me/my app", "port": 8790})

    def test_old_item_reads_folder_and_port(self):
        self.install_old(port=8790)
        self.assertEqual(a.old_item(), {"name": "hlidskjalv.service", "file": str(a.unit_path(a.OLD_UNIT)),
                                        "folder": str(self.folder), "port": 8790})


class MoveTest(Scratch):
    """`enable` on a computer that still has Lunete 0.5's hlidskjalv.service, running on port 8790."""

    def setUp(self):
        super().setUp()
        self.install_old(port=8790)
        self.sd = self.fake({a.OLD_UNIT: {"enabled": True}})
        self.sd.start(a.OLD_UNIT)  # what runs today, and holds port 8790
        self.before = a.unit_path(a.OLD_UNIT).read_text()

    def test_dry_run_lists_every_step_in_order_and_changes_nothing(self):
        out = a.enable(self.folder, 8790, self.home, dry_run=True)
        steps = [ln.split()[1] for ln in out.splitlines() if ln[:2] in ("1.", "2.", "3.", "4.", "5.", "6.")]
        self.assertEqual(steps, ["write", "enable", "stop", "start", "check", "remove"])
        self.assertIn("from hlidskjalv.service (Lunete 0.5's name) to lunete.service", out)
        self.assertIn(f"    WorkingDirectory={self.folder}", out)  # the unit it would write, shown whole
        self.assertIn("--port 8790", out)
        self.assertFalse(a.unit_path().exists())
        self.assertEqual(a.unit_path(a.OLD_UNIT).read_text(), self.before)
        self.assertFalse((self.home / "expected.json").exists())
        self.assertTrue(all(c[2] == "show" for c in self.sd.calls), self.sd.calls)  # reads only
        self.assertTrue(self.sd.units[a.OLD_UNIT]["active"])

    def test_the_old_one_goes_only_after_the_new_one_answers(self):
        out = a.enable(self.folder, 8790, self.home)
        # The old unit holds the port, so it is stopped (still installed) right before the new one starts;
        # it is removed only after the check passes.
        self.assertEqual(self.sd.story(), ["write lunete.service", "enable lunete.service", "stop hlidskjalv.service",
                                           "start lunete.service", "check lunete.service", "remove hlidskjalv.service"])
        new, old = self.sd.units[a.UNIT], self.sd.units[a.OLD_UNIT]
        self.assertTrue(new["enabled"] and new["active"])
        self.assertFalse(old["enabled"] or old["active"])
        self.assertFalse(a.unit_path(a.OLD_UNIT).exists())
        self.assertIn("--port 8790", a.unit_path().read_text())
        self.assertIn("moved: hlidskjalv.service -> lunete.service, running on port 8790", out)
        self.assertEqual(json.loads((self.home / "server.json").read_text())["pid"], new["pid"])

    def test_a_new_unit_that_does_not_come_up_leaves_the_old_one_running(self):
        self.sd.broken.add(a.UNIT)
        with self.assertRaises(a.AutostartError) as e:
            a.enable(self.folder, 8790, self.home)
        msg = str(e.exception)
        self.assertIn("Not moved: lunete.service didn't come up", msg)
        self.assertIn("hlidskjalv.service still starts at login and was started again", msg)
        self.assertIn("journalctl --user -u lunete.service", msg)
        self.assertEqual(a.unit_path(a.OLD_UNIT).read_text(), self.before)
        self.assertTrue(self.sd.units[a.OLD_UNIT]["enabled"] and self.sd.units[a.OLD_UNIT]["active"])
        self.assertFalse(a.unit_path().exists())  # the new one is taken out again, so login stays as it was
        self.assertFalse(self.sd.units[a.UNIT]["enabled"])
        self.assertNotIn("remove hlidskjalv.service", self.sd.story())

    def test_a_new_unit_that_runs_but_never_answers_is_also_undone(self):
        real_start = self.sd.start

        def silent(name):  # running, but Lunete never writes server.json (stuck before it listens)
            real_start(name)
            if name == a.UNIT:
                (self.home / "server.json").unlink()
        self.sd.start = silent
        with self.assertRaises(a.AutostartError) as e:
            a.enable(self.folder, 8790, self.home)
        self.assertIn("not answering on port 8790", str(e.exception))
        self.assertTrue(a.unit_path(a.OLD_UNIT).exists() and self.sd.units[a.OLD_UNIT]["active"])
        self.assertFalse(a.unit_path().exists())

    def test_refused_from_the_in_page_terminal(self):
        with mock.patch.dict(os.environ, {"LUNETE_TERMINAL": "1"}), self.assertRaises(a.AutostartError) as e:
            a.enable(self.folder, 8790, self.home)
        self.assertIn("this terminal runs inside Lunete's page", str(e.exception))
        self.assertFalse(a.unit_path().exists())
        self.assertTrue(all(c[2] == "show" for c in self.sd.calls))

    def test_disable_removes_both_names(self):
        self.install_new()
        self.sd.units[a.UNIT] = {"enabled": True, "active": False, "pid": 0}
        dry = a.disable(self.home, dry_run=True)
        self.assertIn("1. remove  lunete.service", dry)
        self.assertIn("2. remove  hlidskjalv.service", dry)
        self.assertTrue(a.unit_path().exists() and a.unit_path(a.OLD_UNIT).exists())
        self.assertEqual(a.disable(self.home), "off: nothing starts at login any more")
        self.assertFalse(a.unit_path().exists() or a.unit_path(a.OLD_UNIT).exists())
        for name in ("lunete.service", "hlidskjalv.service"):
            self.assertIn(("systemctl", "--user", "disable", "--now", name), self.sd.calls)

    def run_cli(self, *argv):
        from lunete import __main__ as M
        out, code = io.StringIO(), 0
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            try:
                M.main(list(argv))
            except SystemExit as e:
                code = e.code or 0
        return code, out.getvalue()

    def test_the_cli_moves_with_no_folder_keeping_folder_and_port(self):
        code, out = self.run_cli("autostart", "enable", "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn(f"WorkingDirectory={self.folder}", out)
        self.assertIn("--port 8790", out)
        self.assertNotIn("Pair a browser", out)
        self.assertFalse(a.unit_path().exists())
        code, out = self.run_cli("autostart", "enable")
        self.assertEqual(code, 0, out)
        self.assertIn("moved: hlidskjalv.service -> lunete.service, running on port 8790", out)
        self.assertNotIn("Pair a browser", out)  # the browsers already paired carry on

    def test_the_cli_exits_non_zero_when_the_move_is_undone(self):
        self.sd.broken.add(a.UNIT)
        code, _ = self.run_cli("autostart", "enable")
        self.assertIn("Not moved: lunete.service didn't come up", str(code))


class AlertsTest(Scratch):
    """Lunete's alerts watch ~/.config/systemd/user. Moving its own login item must not look like a stranger's."""

    def watcher(self):
        from lunete.alerts import Alerter, PersistenceWatcher
        self.got = []
        project = self.dir / "proj"
        project.mkdir(exist_ok=True)
        with mock.patch("lunete.alerts._system", lambda: "linux"):
            w = PersistenceWatcher(project, Alerter(self.got.append, None, self.dir / "alerts.jsonl"), every_s=0,
                                   home=self.dir / "user-home", expected=self.home / "expected.json")
        w.targets = [t for t in w.targets if t.path == self.dir / "config" / "systemd" / "user"]  # just the units
        w.state = {id(t): w._snap(t) for t in w.targets}
        return w

    def test_moving_raises_no_unexpected_login_item_alert(self):
        self.install_old(port=8790)
        sd = self.fake({a.OLD_UNIT: {"enabled": True}})
        sd.start(a.OLD_UNIT)
        w = self.watcher()  # its baseline: the 0.5 unit and its login link
        a.enable(self.folder, 8790, self.home)
        w.poll()
        # data.path is the shown path, cut to its last 118 characters past 120 (a long macOS temp folder is): compare its tail
        changes = sorted((e["data"]["change"], e["data"]["path"].replace(os.sep, "/").split("/systemd/user/", 1)[1])
                         for e in self.got)
        self.assertEqual(changes, [("added", "default.target.wants/lunete.service"), ("added", "lunete.service"),
                                   ("removed", "default.target.wants/hlidskjalv.service"), ("removed", "hlidskjalv.service")])
        self.assertTrue(all(e["expected"] and e["severity"] == "info" for e in self.got), self.got)

    def test_the_new_lunete_sees_only_the_old_item_go_and_expects_it(self):
        """The Lunete the new unit starts takes its baseline after the new unit is written."""
        self.install_old(port=8790)
        sd = self.fake({a.OLD_UNIT: {"enabled": True}})
        sd.start(a.OLD_UNIT)
        watchers, real_start = [], sd.start

        def start(name):
            real_start(name)
            if name == a.UNIT:
                watchers.append(self.watcher())
        sd.start = start
        a.enable(self.folder, 8790, self.home)
        watchers[0].poll()
        self.assertEqual(sorted(e["data"]["change"] for e in self.got), ["removed", "removed"])
        self.assertTrue(all(e["expected"] for e in self.got))

    def test_a_unit_someone_else_removes_is_still_news(self):
        self.install_old(port=8790)
        w = self.watcher()
        a.unit_path(a.OLD_UNIT).unlink()
        w.poll()
        self.assertEqual([(e["data"]["change"], e["expected"], e["severity"]) for e in self.got], [("removed", False, "medium")])


class FakePowerShell:
    """Scheduled Tasks for the Windows move: registered, started, stopped, unregistered, read."""

    def __init__(self, home: Path, tasks: dict):
        self.home, self.tasks, self.story, self.pid = home, dict(tasks), [], 0

    def __call__(self, *args, timeout=15):
        cmd = args[-1]
        if cmd.startswith("foreach"):  # _task_states
            names = re.findall(r"'([^']+)'", cmd.split(")) {")[0])
            return 0, "\r\n".join(self.tasks.get(n, "not installed") for n in names)
        if "Get-ScheduledTask -TaskName 'Hlidskjalv'" in cmd:  # old_item
            found = "Hlidskjalv" in self.tasks
            return 0, "folder=C:\\p\r\nargs=-m lunete watch C:\\p --no-open --port 8790" if found else ""
        restart = "Start-ScheduledTask" in cmd
        for verb, step in (("Register-ScheduledTask", "write"), ("Stop-ScheduledTask", "stop"),
                           ("Start-ScheduledTask", "start"), ("Unregister-ScheduledTask", "remove")):
            for name in re.findall(verb + r" -TaskName '([^']+)'", cmd):
                if step == "stop" and restart:
                    continue  # the stop inside a restart
                self.story.append(f"{step} {name}")
                if step in ("write", "stop") and (step == "write" or name in self.tasks):
                    self.tasks[name] = "Ready"
                elif step == "start":
                    if any(s == "Running" for n, s in self.tasks.items() if n != name):
                        return 1, "port in use"
                    self.pid += 1
                    self.tasks[name] = "Running"
                    (self.home / "server.json").write_text(json.dumps({"port": 8790, "pid": self.pid, "started": a._now()}))
                elif step == "remove":
                    self.tasks.pop(name, None)
        return 0, ""


class WindowsMoveTest(Scratch):
    def test_same_order_with_scheduled_tasks(self):
        ps = FakePowerShell(self.home, {"Hlidskjalv": "Running"})
        with mock.patch.object(a, "system", lambda: "windows"), mock.patch.object(a, "_run", ps):
            self.assertEqual(a.old_item(), {"name": "Hlidskjalv", "file": None, "folder": "C:\\p", "port": 8790})
            dry = a.enable(self.folder, 8790, self.home, dry_run=True)
            self.assertEqual(ps.story, [])
            self.assertNotIn("Start-ScheduledTask -TaskName 'Lunete'", dry.split("PowerShell:")[1])  # registered, not started
            out = a.enable(self.folder, 8790, self.home)
        self.assertEqual(ps.story, ["write Lunete", "stop Hlidskjalv", "start Lunete", "remove Hlidskjalv"])
        self.assertEqual(ps.tasks, {"Lunete": "Running"})
        self.assertIn("moved: Hlidskjalv -> Lunete", out)


class NodesPageTest(unittest.TestCase):
    def test_the_old_unit_has_its_own_locked_row(self):
        from lunete import nodes
        ids = {s.id: s for s in nodes.lunete_services(8788)}
        self.assertEqual((ids["lunete-unit"].unit, ids["lunete-unit-old"].unit), ("lunete.service", "hlidskjalv.service"))
        self.assertEqual(ids["lunete-unit-old"].locked, "off closes this page")
        self.assertIn("python3 -m lunete autostart enable", ids["lunete-unit-old"].note)


if __name__ == "__main__":
    unittest.main()
