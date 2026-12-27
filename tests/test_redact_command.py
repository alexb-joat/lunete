# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Masking a shell command: a mask stays inside the shell word it starts in, so it never hides another command from the
person who approves it. Every value is made up."""
from __future__ import annotations

import time
import unittest
from unittest import mock

from lunete import gate
from lunete.redact import MASK, redact, redact_command
from tests.test_gate import ask_body, temp_home

# Nothing in these is a secret, and each was shown with a command or a word of one missing.
NOTHING_TO_HIDE = [
    "grep -c '\"token\":' app.json && echo MIDDLE && echo 'done'",
    "grep -c '\"token\": ' app.json && echo MIDDLE && echo 'done'",
    "grep -c 'API_KEY=' .env && echo MIDDLE && echo 'done'",
    'grep "\'token\'=" x; echo MIDDLE; echo "z"',
    "TOKEN= echo MIDDLE",
    "TOKEN=$(echo MIDDLE)",
    "TOKEN=`echo MIDDLE`",
    'TOKEN="$(echo MIDDLE; id)" run',
    "tool --token && echo MIDDLE",
    "tool --token; echo MIDDLE",
    "tool --password\necho MIDDLE",
    "tool --token | tee MIDDLE",
    "bash -c 'grep \"API_KEY=\" f && echo MIDDLE && echo \"done\"'",
    'bash -c "grep \\"API_KEY=\\" f && echo MIDDLE && echo \\"done\\""',
    "bash -c 'grep '\\''API_KEY='\\'' f && echo MIDDLE && echo '\\''done'\\'''",
    "ssh host 'TOKEN= echo MIDDLE'",
    "python3 -c 'if \"TOKEN=\" in s: remove(\"MIDDLE\")'",
    "cat <<'EOF'\nit's here\nEOF\ngrep 'API_KEY=' f; echo MIDDLE; echo 'b'",
    "curl 'http://h:80?x=1&to=me@x.org'",
    "docker run -e POSTGRES_PASSWORD_FILE=/run/p -e TOKEN_URL=https://h/t image",
    "curl -d '{\"token_limit\": \"4096\", \"password_file\": \"/run/p\"}' host",
    "echo a # don't\ngrep 'API_KEY=' f; echo MIDDLE; echo 'b'",
]
HIDDEN = [  # (written, shown)
    # A bash array is one assignment: each of its words is hidden, and nothing after the ")"
    ("API_KEY=(pw) echo MIDDLE", f"API_KEY=({MASK}) echo MIDDLE"),
    ('export TOKEN=("pw")', f'export TOKEN=("{MASK}")'),
    ("API_KEY=(pw pw2) run && echo MIDDLE", f"API_KEY=({MASK} {MASK}) run && echo MIDDLE"),
    ("TOKEN+=('a b' $'c'); echo MIDDLE", f"TOKEN+=('{MASK}' $'{MASK}'); echo MIDDLE"),
    ('TOKEN=(\n  # it\'s MIDDLE\n  "pw"\n)\necho MIDDLE', f'TOKEN=(\n  # it\'s MIDDLE\n  "{MASK}"\n)\necho MIDDLE'),
    ('bash -c "API_KEY=(pw) run; echo MIDDLE"', f'bash -c "API_KEY=({MASK}) run; echo MIDDLE"'),
    ('TOKEN=("a$(echo MIDDLE)")', f'TOKEN=("{MASK}$(echo MIDDLE)")'),
    ("TOKEN=($(echo MIDDLE)); echo b", "TOKEN=($(echo MIDDLE)); echo b"),
    ("TOKEN=(pw; echo MIDDLE", f"TOKEN=({MASK}; echo MIDDLE"),
    ("TOKEN=x;echo MIDDLE", f"TOKEN={MASK};echo MIDDLE"),
    ("TOKEN=x&&echo MIDDLE", f"TOKEN={MASK}&&echo MIDDLE"),
    ("curl http://a:1;echo${IFS}MIDDLE;echo@h", "curl http://a:1;echo${IFS}MIDDLE;echo@h"),
    ("curl http://u:pw@h;echo MIDDLE@h", f"curl http://{MASK}@h;echo MIDDLE@h"),
    ("grep 'API_KEY=' f; TOKEN=pw run 'x'", f"grep 'API_KEY=' f; TOKEN={MASK} run 'x'"),
    ("bash -c 'TOKEN=pw run; echo MIDDLE'", f"bash -c 'TOKEN={MASK} run; echo MIDDLE'"),
    ("TOKEN=pw run", f"TOKEN={MASK} run"),
    ("env 'TOKEN='pw run", f"env 'TOKEN='{MASK} run"),
    ("bash -c 'TOKEN=pw;other'", f"bash -c 'TOKEN={MASK};other'"),
    ("docker run -e 'PASSWORD=a;b' image", f"docker run -e 'PASSWORD={MASK}' image"),
    ("TOKEN=\"a$(echo MIDDLE)\" run", f"TOKEN={MASK}$(echo MIDDLE)\" run"),
    ("bash -c 'TOKEN='pw' run; echo MIDDLE'", f"bash -c 'TOKEN='{MASK}' run; echo MIDDLE'"),
    ('PASSWORD="a b" run', f"PASSWORD={MASK} run"),
    (r'PASSWORD="a\"b c" run', f"PASSWORD={MASK} run"),
    ("PASSWORD='a;b c'\\''d' run", f"PASSWORD={MASK} run"),
    ("PASSWORD=a\\ b run", f"PASSWORD={MASK} run"),
    ("KEY='line one\nline two' run", f"KEY={MASK}\n{MASK} run"),  # a mask takes no line end
    ("tool --password 'a b' -v", f"tool --password {MASK} -v"),
    ("tool --token=pw -v", f"tool --token={MASK} -v"),
    ("tool --token \\\n  pw -v", f"tool --token \\\n  {MASK} -v"),
    ("echo password: pw", f"echo password: {MASK}"),
    ("curl -H 'Authorization: Bearer abcdefgh1' host", f"curl -H 'Authorization: Bearer {MASK}' host"),
    ('curl -H "X-Api-Key: pw" host', f'curl -H "X-Api-Key: {MASK}" host'),
    ("curl https://bob:pw@host/x", f"curl https://{MASK}@host/x"),
    ('curl "https://bob:p&w@host/x"', f'curl "https://{MASK}@host/x"'),
    ("redis-cli -u redis://:pw@host:6379/0", f"redis-cli -u redis://{MASK}@host:6379/0"),
    ("curl -d '{\"password\": \"a b\", \"n\": 1}' host", f"curl -d '{{\"password\": \"{MASK}\", \"n\": 1}}' host"),
    ("curl -d '{\"password\":\"a;b\",\"user\":\"bob\"}' host", f"curl -d '{{\"password\":\"{MASK}\",\"user\":\"bob\"}}' host"),
    ("curl -d '{\"password\": \"a; b\"}' host", f"curl -d '{{\"password\": \"{MASK}\"}}' host"),
    ("curl -d '{\"password\": 12345}' host", f"curl -d '{{\"password\": {MASK}}}' host"),
    (r'curl -d "{\"password\": \"a b\", \"n\": 1}" host', rf'curl -d "{{\"password\": \"{MASK}\", \"n\": 1}}" host'),
    ("python3 - <<'EOF'\ntoken = 'a b'\nEOF\necho MIDDLE", f"python3 - <<'EOF'\ntoken = {MASK}\nEOF\necho MIDDLE"),
    ("echo sk-abcdefghijklmnop1234", f"echo {MASK}"),
    ("git clone https://bob:p/w@host/repo", f"git clone https://{MASK}@host/repo"),
    ("curl https://bob:p/w;echo MIDDLE@host", "curl https://bob:p/w;echo MIDDLE@host"),
    ("curl -d '{\"api_key\": [\"pw\", \"p w\"], \"user\": \"bob\"}' host",
     f"curl -d '{{\"api_key\": [\"{MASK}\", \"{MASK}\"], \"user\": \"bob\"}}' host"),
    ("curl -d '{\"secret\":{\"value\":\"pw\"},\"user\":\"bob\"}' host",
     f"curl -d '{{\"secret\":{{\"value\":\"{MASK}\"}},\"user\":\"bob\"}}' host"),
    ("python3 -c 'login((\"password\", \"pw\")); echo(\"MIDDLE\")'", f"python3 -c 'login((\"password\", \"{MASK}\")); echo(\"MIDDLE\")'"),
    ("python3 -c 'login(\"password\",\"pw\")'", f"python3 -c 'login(\"password\",\"{MASK}\")'"),
    # A shell reads these words again, so a ; in them ends the value
    ("eval TOKEN='pw;echo MIDDLE'", f"eval TOKEN='{MASK};echo MIDDLE'"),
    ("eval PWD=';echo MIDDLE'", "eval PWD=';echo MIDDLE'"),
    ("TOKEN=--token echo MIDDLE", f"TOKEN={MASK} echo MIDDLE"),
    ("eval tool --token pw", f"eval tool --token {MASK}"),
    ("bash -c TOKEN='pw;echo MIDDLE'", f"bash -c TOKEN='{MASK};echo MIDDLE'"),
    ("ssh box 'TOKEN=pw;echo MIDDLE'", f"ssh box 'TOKEN={MASK};echo MIDDLE'"),
    ("watch 'TOKEN=pw;echo MIDDLE'", f"watch 'TOKEN={MASK};echo MIDDLE'"),
    ("sh <<< 'TOKEN=pw;echo MIDDLE'", f"sh <<< 'TOKEN={MASK};echo MIDDLE'"),
    ("echo 'TOKEN=pw;echo${IFS}MIDDLE' | sh", f"echo 'TOKEN={MASK};echo${{IFS}}MIDDLE' | sh"),
    # $(...) runs in the single quotes of a here-document and of a "...", and not in others
    ("cat > f <<EOF\nKEY='pw$(echo MIDDLE)'\nEOF", f"cat > f <<EOF\nKEY={MASK}$(echo MIDDLE)'\nEOF"),
    ("cat > f <<EOF\nKEY='pw$(echo MIDDLE)'", f"cat > f <<EOF\nKEY={MASK}$(echo MIDDLE)'"),  # bash only warns: no end
    ("cat > f <<'EOF'\nKEY='pw$(x)'\nEOF", f"cat > f <<'EOF'\nKEY={MASK}\nEOF"),
    ("curl -d \"{'token': 'pw$(echo MIDDLE)'}\" host", f"curl -d \"{{'token': '{MASK}$(echo MIDDLE)'}}\" host"),
    ("echo " + "a1" * 25, f"echo {MASK}"),
]


class CommandTest(unittest.TestCase):
    def test_a_command_with_no_secret_is_shown_whole(self):
        for command in NOTHING_TO_HIDE:
            with self.subTest(command):
                self.assertEqual(redact_command(command), command)

    def test_a_secret_is_hidden_and_nothing_after_it(self):
        for written, shown in HIDDEN:
            with self.subTest(written):
                self.assertEqual(redact_command(written), shown)

    def test_masking_twice_changes_nothing_more(self):
        for written, shown in HIDDEN:
            with self.subTest(written):
                self.assertEqual(redact_command(shown), shown)

    def test_it_is_cut_at_the_limit(self):
        self.assertEqual(redact_command("echo " + "ab " * 50, 20), "echo ab ab ab ab ab…")

    def test_the_approval_card_shows_every_command(self):
        command = "sudo grep -c '\"token\":' app.json && echo MIDDLE && echo 'done'"
        self.assertEqual(gate.Gate(temp_home(self)).submit(ask_body(command)).view(True)["command"], command)

    def test_the_approval_card_shows_long_paths(self):
        for command in ("rm -rf /home/ana/projects/a-long-folder/and/another/MIDDLE",
                        "rm -rf src/customer-portal/backend-services/generated/MIDDLE",
                        "git push --force && rm -rf ~/work/customer-portal/backend-services/v2/MIDDLE; echo done"):
            with self.subTest(command):
                self.assertEqual(gate.Gate(temp_home(self)).submit(ask_body(command)).view(True)["command"], command)

    def test_the_card_still_hides_secrets_in_and_beside_a_path(self):
        key = "a1" * 25
        for written, shown in ((f"rm -rf /srv/{key}/MIDDLE", f"rm -rf /srv/{MASK}/MIDDLE"),
                               ("TOKEN=ab/cd rm -rf /tmp/x", f"TOKEN={MASK} rm -rf /tmp/x"),
                               ("rm -rf /srv/sk-abcdefghijklmnop1234/x", f"rm -rf /srv/{MASK}/x"),
                               (f"rm -rf /tmp/x {key}", f"rm -rf /tmp/x {MASK}")):
            with self.subTest(written):
                self.assertEqual(gate.Gate(temp_home(self)).submit(ask_body(written)).view(True)["command"], shown)

    def test_what_is_saved_keeps_a_long_path_masked(self):
        """The card has to show what it asks about; a bare key with a "/" in it, which looks like a path, isn't also kept."""
        home = temp_home(self)
        g = gate.Gate(home)
        req = g.submit(ask_body("rm -rf /home/ana/projects/a-long-folder/and/another/MIDDLE"))
        g.decide(req.id, "deny")
        saved = (home / "gate.jsonl").read_text(encoding="utf-8")
        self.assertEqual(saved.count('"command"'), 2)
        self.assertNotIn("MIDDLE", saved)

    def test_a_long_hostile_command_is_quick(self):
        n = 30_000
        for piece in ("KEY", "a", "x://", "x://:", ":", "a:@", '"', "'", "\\", "`", "$(", "(", ")", ";", "\n", "#", " #'", "<<a\n", "<<'a' ",
                      '"token":', '"token":"', '\\"token\\":\\"', '"token":"\\"', "\"token\":'\\'", 'KEY="\\"', "KEY='' ", "KEY=' ", "KEY= ",
                      "bearer ", "--token ", "password ", "/a", "a-", "a" * 39 + "/", "\"'", "'\"' ", '"token":["',
                      '"token":{"a":', '("token","', '("token","x"', "x://a:b/", "\\\"' ", "a\\ ", '"$(', "$'\\'", "'KEY='a"):
            for head in ("", "https://a:", '"token":"', "KEY=", "bash -c '", 'bash -c "', "<<E\n"):
                line = head + piece * (n // len(piece))
                with self.subTest(piece, head=head):
                    took = self._time(line)
                    self.assertLess(took if took < 0.5 else self._time(line), 0.5)  # a second look, for a busy computer

    @staticmethod
    def _time(line: str) -> float:
        start = time.perf_counter()
        redact_command(line, paths=True)
        return time.perf_counter() - start


KEY_LINES = ["MIIEpAIBAAKCAQEA7x/" + "aB3/" * 11 + "Q", "Uv/" + "9xK+" * 15 + "Q", "2aB4cD6eF8gH0iJ=="]  # made up
FULL = KEY_LINES[:2]  # on a command a line shorter than 40 stays: it can't be told from a program that runs


class PrivateKeyTest(unittest.TestCase):
    def test_no_full_line_of_a_pasted_key_is_shown(self):
        begin, end = "-----BEGIN RSA PRIVATE KEY-----", "-----END RSA PRIVATE KEY-----"
        header = ["Proc-Type: 4,ENCRYPTED", "DEK-Info: AES-128-CBC,0A1B2C", ""]
        for lines in ([begin, *KEY_LINES, end], [begin, *KEY_LINES[:2], end], [begin, *header, *KEY_LINES, end], [begin, *KEY_LINES]):
            for eol in ("\n", "\r\n", "\n    ", "\\n"):
                key = eol.join(lines)
                for command in (f"echo '{key}' > key; echo MIDDLE", f'printf "{key}" > key; echo MIDDLE',
                                f"cat > key <<'EOF'\n{key}{'' if end in lines else end}\nEOF\necho MIDDLE"):
                    for paths in (True, False):
                        with self.subTest(command, paths=paths):
                            shown = redact_command(command, None, paths=paths)
                            for line in FULL:
                                self.assertNotIn(line[:12], shown)
                            self.assertIn("echo MIDDLE", shown)

    def test_no_full_line_of_a_cut_or_quoted_key_is_shown(self):
        begin, end = "-----BEGIN RSA PRIVATE KEY-----", "-----END RSA PRIVATE KEY-----"
        lines = [begin, *KEY_LINES, end]
        cases = {"no start": lines[2:], "only the last line": lines[-2:], "no end": lines[:-1], "cut in the first line": [begin, KEY_LINES[0][:30]],
                 "quoted": [f"> {x}" for x in lines], "diff": [f"+{x}" for x in [begin, "Version: 1", "", *KEY_LINES, end]],
                 "numbered": [f"{i}\t{x}" for i, x in enumerate(lines, 1)], "trailing space": [f"{x} " for x in lines],
                 "list": [f'  "{x}",' for x in lines]}
        for name, case in cases.items():
            text = "\n".join(case)
            for way, shown, lines_hidden in (("card", redact_command(text, None, paths=True), FULL),
                                             ("quoted", redact_command(f"echo '{text}'", None, paths=True), FULL),
                                             ("plain", redact(text, 2000), KEY_LINES)):
                with self.subTest(name, way=way):
                    for line in (x for x in lines_hidden if way == "plain" or x in text):  # a cut line is a short one
                        self.assertNotIn(line[:12], shown)

    def test_a_command_between_the_lines_of_a_key_is_shown(self):
        for risky in ("sudo rm notes", "git push --force", "reboot"):
            lines = [": -----BEGIN PRIVATE KEY-----", KEY_LINES[0], risky, "-----END PRIVATE KEY-----"]
            with self.subTest(risky):
                self.assertIn(risky, redact_command("\n".join(lines), None, paths=True))

    def test_a_held_command_that_looks_like_a_line_of_a_key_is_shown(self):
        script = "/srv/" + "Ab3/" * 10 + "run"
        with mock.patch("lunete.redact.risks.classify", lambda text: [("danger", "runs it")] if script in text else []):
            lines = [": -----BEGIN PRIVATE KEY-----", script, "-----END PRIVATE KEY-----"]
            self.assertIn(script, redact_command("\n".join(lines), None, paths=True))


if __name__ == "__main__":
    unittest.main()
