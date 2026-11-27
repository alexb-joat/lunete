"""Autostart under Lunete's own names, and the 0.5 login item it finds and moves.

Every system command goes through a fake: these tests never run systemctl, launchctl or PowerShell."""

import json
import os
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
        self.home, self.broken, self.calls, self.pid = home, set(broken), [], 100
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

    def __call__(self, *args, timeout=15):
        self.calls.append(args)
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
        if verb == "enable":
            u["enabled"] = True
            if "--now" in args:
                self.start(name)
        elif verb == "disable":
            u["enabled"] = False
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
        self.dir = Path(tempfile.mkdtemp())
        self.home = self.dir / "lunete-home"
        self.home.mkdir()
        self.folder = self.dir / "my project"
        self.folder.mkdir()
        for p in (mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.dir / "config")}),
                  mock.patch.object(a, "system", lambda: "linux"),
                  mock.patch.object(a, "_sleep", lambda s: None)):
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

    def test_old_item_reads_folder_and_port(self):
        self.install_old(port=8790)
        self.assertEqual(a.old_item(), {"name": "hlidskjalv.service", "file": str(a.unit_path(a.OLD_UNIT)),
                                        "folder": str(self.folder), "port": 8790})


class NodesPageTest(unittest.TestCase):
    def test_the_old_unit_has_its_own_locked_row(self):
        from lunete import nodes
        ids = {s.id: s for s in nodes.lunete_services(8788)}
        self.assertEqual((ids["lunete-unit"].unit, ids["lunete-unit-old"].unit), ("lunete.service", "hlidskjalv.service"))
        self.assertEqual(ids["lunete-unit-old"].locked, "off closes this page")
        self.assertIn("python3 -m lunete autostart enable", ids["lunete-unit-old"].note)


if __name__ == "__main__":
    unittest.main()
