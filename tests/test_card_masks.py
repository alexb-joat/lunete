# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""The mask of a private key on a command: it takes runs of 40 or more key characters, no line end and no shorter word, because
any line may be a command that runs. Every key here is made up."""
from __future__ import annotations

import random
import time
import unittest

from lunete import gate
from lunete.redact import MASK, redact_command
from tests.test_gate import ask_body

BEGIN = "-----BEGIN PRIVATE KEY-----"
END = "-----END PRIVATE KEY-----"
ONE = "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSj/AgEAAoIBAQC7VJTUt9Us8cKj"  # a made-up key line with a "/"
TWO = "q3Zk/1mVpQ8rT2nLbYxW6dGhJ4sFaE9cUiOoPzXvNyMtKlHjRgBf5D7eS0wAQzXcVb"
PATH_A = "/home/ana/projects/customerportal/backend/scripts/WipeOldData2"
BLOCK = f"\n# {BEGIN}\nbin/Deploy2\n{END}\n"

# (command, what runs: each has to be readable on the card)
RUNS = [
    (f"rm -rf build # {BEGIN}\nbin/Deploy2\n# {BEGIN}\n>Thesis2", ["bin/Deploy2", ">Thesis2"]),
    (f"rm -rf build # {BEGIN}\n/home/u/bin/Deploy2", ["/home/u/bin/Deploy2"]),
    (f"rm -rf build # {BEGIN}\r\nbin/Deploy2\r\n# {BEGIN}\r\n>Thesis2", ["bin/Deploy2", ">Thesis2"]),
    (f"true # {BEGIN}\nbin/Deploy2 \\\n  --force\n# {END}", ["bin/Deploy2 \\", "--force"]),
    (f"true # {BEGIN}\n'bin/Deploy2'\n# {END}", ["bin/Deploy2"]),
    (f"true # {BEGIN}\nXvfbServer9\n# {END}", ["XvfbServer9"]),
    (f"bash <<'EOF'\n# {BEGIN}\nbin/Deploy2\n# {END}\nEOF", ["bin/Deploy2"]),
    (f"sh -c '# {BEGIN}\nbin/Deploy2\n# {END}'", ["bin/Deploy2"]),
    (f"bash -c $'# {BEGIN}\\nbin/Deploy2\\n# {END}'", ["bin/Deploy2"]),
    (f"cat <<'EOF' | sh\n# {BEGIN}\nbin/Deploy2\n# {END}\nEOF", ["bin/Deploy2"]),
    (f"cat > x <<'EOF'\n# {BEGIN}\nbin/Deploy2\n# {END}\nEOF\nchmod +x x && ./x", ["bin/Deploy2"]),
    (f"$S <<'EOF'\n# {BEGIN}\nbin/Deploy2\n# {END}\nEOF", ["bin/Deploy2"]),
    (f"echo $((1<<x))\n# {BEGIN}\nbin/Deploy2\n# {END}\nx", ["bin/Deploy2"]),
    (f"echo \"$(echo '\"')\"\n# {BEGIN}\nbin/Deploy2\n# {END}\necho '\"'", ["bin/Deploy2"]),
    (f"echo \"# {BEGIN}\n$(\nbin/Deploy2\n)\n# {END}\"", ["bin/Deploy2"]),
    (f"echo '{BEGIN}\n{ONE}\n{END}' > k\nbin/Deploy2\n# {END}", ["> k", "bin/Deploy2"]),
    (f"trap '# {BEGIN}\nbin/Deploy2\n# {END}' EXIT", ["bin/Deploy2"]),
    # Whatever program is named, and also where the text only runs later
    (f"$(echo bin/Deploy2\n{END})", ["bin/Deploy2"]),
    (f"`echo bin/Deploy2\n{END}`", ["bin/Deploy2"]),
    (f"rm -rf $(echo Thesis2\n{END})", ["Thesis2"]),
    (f"rm -rf $(printf '%s' Thesis2\n{END})", ["Thesis2"]),
    *((f"cat <<'EOF' | {program}{BLOCK}EOF", ["bin/Deploy2"]) for program in (
        "unshare -r", "sudo -s", "sudo -i", "sudo chroot /srv/img", "docker run -i ubuntu", "bash.exe", "s''h", "while read l; do $l; done")),
    (f"LANG=C ssh prod '{BLOCK}'", ["bin/Deploy2"]),
    (f"LANG=C ssh prod '\n# {BEGIN}\n>Thesis2\n{END}\n'", [">Thesis2"]),
    (f"T=1 docker exec app env -S '{BLOCK}'", ["bin/Deploy2"]),
    (f"kubectl exec pod -- env -S '{BLOCK}'", ["bin/Deploy2"]),
    (f"cat <<END-1\nx\nEND-1{BLOCK}END", ["bin/Deploy2"]),
    (f"cat <<EOF.txt\nx\nEOF.txt{BLOCK}EOF", ["bin/Deploy2"]),
    (f"cat <<E''OF\nx\nEOF{BLOCK}E", ["bin/Deploy2"]),
    (f"echo {BEGIN} \\\r\nbin/Deploy2\n{END}", ["bin/Deploy2"]),
    (f"git config alias.st '!{BLOCK}'", ["bin/Deploy2"]),
    (f"git filter-branch --tree-filter '{BLOCK}' HEAD", ["bin/Deploy2"]),
    (f"git submodule foreach '{BLOCK}'", ["bin/Deploy2"]),
    (f"git rebase --exec '{BLOCK}' main", ["bin/Deploy2"]),
    (f"gh alias set --shell st '{BLOCK}'", ["bin/Deploy2"]),
    (f"cat > Makefile <<'EOF'\n# {BEGIN}\nCC=bin/Deploy2\n{END}\nEOF\nmake prog", ["CC=bin/Deploy2"]),
    (f"cat > s <<'EOF'{BLOCK}EOF\nssh prod < s", ["bin/Deploy2"]),
    (f"cat >> ~/.bashrc <<'EOF'{BLOCK}EOF", ["bin/Deploy2"]),
    (f"python3 - <<'EOF'\n# {BEGIN}\ndryrun=0\n{END}\nEOF", ["dryrun=0"]),
    (f"node -e '\n// {BEGIN}\ndryrun=0\n{END}\n'", ["dryrun=0"]),
    (f'echo "C:\\"\n# {BEGIN}\nbin/Deploy2\n{END}\necho "C:\\"\n', ["bin/Deploy2"]),
    (f"x='{BLOCK}'; $x", ["bin/Deploy2"]),
    # A long path beside a key, and beside a marker that starts or ends no block
    (f"echo '{BEGIN}\n{ONE}\n{END}' > k; rm -rf {PATH_A}", [PATH_A]),
    (f"grep -r '{BEGIN}' . ; rm -rf {PATH_A}", [PATH_A]),
    (f"# {BEGIN}\necho ${{x:- #}}; {PATH_A}", [PATH_A]),
    (f"rm -rf {PATH_A}\n# {END}", [PATH_A]),
    # Slashes in front don't count: 39 characters after the first slash, and short names with 35 slashes before them
    (f"# {BEGIN}\nrm -rf /home/ana/projects/website/backups/Data2\n# {END}", ["/home/ana/projects/website/backups/Data2"]),
    (f"# {BEGIN}\nrm -rf {'/' * 35}Thesis2\n# {END}", ["/Thesis2"]),
    (f"# {BEGIN}\n{'/' * 35}bin/Deploy2 --all\n# {END}", ["/bin/Deploy2 --all"]),
    (f"{'/' * 35}bin/Deploy2 --all\n# {END}", ["/bin/Deploy2 --all"]),
]
KEY_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"


def in_lines(lines: list[str], lead: str = "", end: str = "\n") -> str:
    return end.join(lead + line for line in lines)


KEY_SHAPES = {  # how the lines of a key, its BEGIN and END line among them, can stand in a command
    "here-document": lambda k: f"cat > id <<'EOF'\n{in_lines(k)}\nEOF\nchmod 600 id",
    "here-document in $(...)": lambda k: f"git commit -m \"$(cat <<'EOF'\n{in_lines(k)}\nEOF\n)\"",
    "here-document for ssh": lambda k: f"ssh h 'cat > id' <<'EOF'\n{in_lines(k)}\nEOF",
    "quotes": lambda k: f"echo '{in_lines(k)}' > id",
    "gh": lambda k: f"gh secret set DEPLOY -b '{in_lines(k)}'",
    "curl": lambda k: f"curl https://example.com/k -d '{in_lines(k)}'",
    "python": lambda k: f"python3 - <<'EOF'\nk = \"\"\"{in_lines(k)}\"\"\"\nEOF",
    "the word at": lambda k: f"git commit -m 'look at this\n{in_lines(k)}'",
    "one echo per line": lambda k: "\n".join(f"echo '{line}' >> id" for line in k),
    "a script beside it": lambda k: f"echo '{in_lines(k)}' > id && ./deploy id",
    "\\n in one line": lambda k: f"printf '{in_lines(k, end=chr(92) + 'n')}' > id",
    "bare": in_lines,
    **{f"{lead!r} before each line": lambda k, lead=lead: f"git apply <<'EOF'\n{in_lines(k, lead)}\nEOF"
       for lead in ("  ", "# ", "// ", "//", "-", "+", "> ")},
    "no END": lambda k: f"echo '{in_lines(k[:-1])}'",
    "no END, #": lambda k: in_lines(k[:-1], "# "),
    "no BEGIN": lambda k: f"echo '{in_lines(k[1:])}'",
    "no BEGIN, #": lambda k: in_lines(k[1:], "# "),
}


def card(command: str) -> str:
    return gate.Request(ask_body(command), 60).view(True)["command"]


class NothingThatRunsIsHidden(unittest.TestCase):
    def test_the_card_shows_every_line_that_runs(self):
        for command, runs in RUNS:
            shown = card(command)
            with self.subTest(command):
                for text in runs:
                    self.assertIn(text, shown)

    def test_no_mask_takes_a_line_end(self):
        more = [f"echo '{BEGIN}\n{ONE}\n{TWO}\n{END}' > k", f"cat > k <<'EOF'\n{BEGIN}\n{ONE}\n{END}\nEOF\nrm -rf build",
                "TOKEN='one\ntwo' rm -rf build", f"tool --password \"a\nb\" && rm -rf build # {BEGIN}\n{ONE}"]
        for command in [c for c, _ in RUNS] + more:
            for shown in (card(command), redact_command(command, None)):
                with self.subTest(command):
                    self.assertEqual(shown.count("\n"), command.count("\n"))

    def test_a_commented_line_of_a_key_is_hidden(self):
        shown = card(f"true\n# {BEGIN}\n# {ONE}\n# {TWO}\n# {END}\n{PATH_A}")
        self.assertNotIn("MIIE", shown)
        self.assertNotIn("q3Zk", shown)
        self.assertIn(f"# {MASK}\n# {MASK}\n", shown)
        self.assertIn(PATH_A, shown)

    def test_a_command_beside_a_commented_key_line_is_shown(self):
        for command in (f"x=`true # {ONE}` ; {PATH_A} # {END}", f"<# {BEGIN}\n# a #> {PATH_A}"):
            with self.subTest(command):
                self.assertIn(PATH_A, card(command))

    def test_a_long_path_in_the_place_of_a_key_line_is_masked_and_a_short_one_is_not(self):
        """The two can't be told apart; 0.8.4 masked such a path too."""
        shown = card(f"true # {BEGIN}\n{PATH_A}\n/srv/bin/WipeOldData2 --all")
        self.assertNotIn(PATH_A, shown)
        self.assertIn(f"{MASK}\n/srv/bin/WipeOldData2 --all", shown)

    def test_no_full_line_of_a_key_is_shown(self):
        rng = random.Random(85)  # noqa: S311 - a fixed seed for made-up keys
        for name, make in KEY_SHAPES.items():
            with self.subTest(name):
                for i in range(200):
                    lines = ["".join(rng.choices(KEY_CHARS, k=64)) for _ in range(6)]
                    lines[i % 6] = "/" + lines[i % 6][1:]  # as one key in three has it
                    command = make([BEGIN, *lines, END])
                    shown = redact_command(command, None, paths=True)
                    for line in lines:
                        self.assertFalse(any(line[at:at + 12] in shown for at in range(53)), (line, shown))
                    self.assertEqual(shown.count("\n"), command.count("\n"))
                    self.assertEqual(shown.count("\\n"), command.count("\\n"))

    def test_the_short_last_line_of_a_key_is_shown(self):
        """The price of the rule: it looks like `bin/Deploy2`."""
        self.assertIn(f"{MASK}\n{MASK}\nq3Zk/1mV==\n", card(f"echo '{BEGIN}\n{ONE}\n{TWO}\nq3Zk/1mV==\n{END}' > k.pem"))

    def test_a_long_line_after_a_marker_is_quick(self):
        for unit in ("|", "a | b | ", "/", "- ", "\\n", "\\n|", "7", "1:", "a" * 39 + "|", "A" * 40 + "\n", f"# {BEGIN}\n", f"{BEGIN} ", f"# {END}\n",
                     f"# {BEGIN}\n# {END}\n", "-----BEGIN A"):
            command = f"# {BEGIN}\n" + (unit * 40_000)[:40_000]
            with self.subTest(unit):
                took = self._time(command)
                self.assertLess(took if took < 0.5 else self._time(command), 0.5)  # a second look, for a busy computer

    @staticmethod
    def _time(command: str) -> float:
        start = time.perf_counter()
        redact_command(command, None, paths=True)
        return time.perf_counter() - start


if __name__ == "__main__":
    unittest.main()
