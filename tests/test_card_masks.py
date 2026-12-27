# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""The mask of a private key on a command: it takes no line end and no command that runs. Every key here is made up."""
from __future__ import annotations

import unittest

from lunete import gate
from lunete.redact import MASK, redact_command
from tests.test_gate import ask_body

BEGIN = "-----BEGIN PRIVATE KEY-----"
END = "-----END PRIVATE KEY-----"
ONE = "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSj/AgEAAoIBAQC7VJTUt9Us8cKj"  # a made-up key line with a "/"
TWO = "q3Zk/1mVpQ8rT2nLbYxW6dGhJ4sFaE9cUiOoPzXvNyMtKlHjRgBf5D7eS0wAQzXcVb"
PATH_A = "/home/ana/projects/customerportal/backend/scripts/WipeOldData2"
PATH_B = "/home/ana/projects/customerportal/backend/scripts/DropTables7"

# (command, what runs: each has to be readable on the card)
RUNS = [
    (f"rm -rf build # {BEGIN}\nbin/Deploy2\n# {BEGIN}\n>Thesis2", ["bin/Deploy2", ">Thesis2"]),
    (f"rm -rf build # {BEGIN}\n/home/u/bin/Deploy2", ["/home/u/bin/Deploy2"]),
    (f"rm -rf build # {BEGIN}\r\nbin/Deploy2\r\n# {BEGIN}\r\n>Thesis2", ["bin/Deploy2", ">Thesis2"]),
    (f"true # {BEGIN}\n{PATH_A}\n{PATH_B}", [PATH_A, PATH_B]),
    (f"true # {BEGIN}\n{PATH_A}\n# {END}", [PATH_A]),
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
]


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
        for command in (f"true # {BEGIN}\n{PATH_A} # note", f"x=`true # {ONE}` ; {PATH_A} # {END}",
                        f"<# {BEGIN}\n# a #> {PATH_A}"):
            with self.subTest(command):
                self.assertIn(PATH_A, card(command))

    def test_a_pasted_key_is_still_hidden_line_by_line(self):
        for head, tail in (("cat > ~/.ssh/id_rsa <<'EOF'\n", "\nEOF\nchmod 600 ~/.ssh/id_rsa"), ("echo '", "' > k.pem"),
                           ('export DEPLOY="', '"')):
            shown = card(f"{head}{BEGIN}\n{ONE}\n{TWO}\nq3Zk/1mV==\n{END}{tail}")
            with self.subTest(head):
                self.assertNotIn("q3Zk", shown)
                self.assertNotIn("MIIE", shown)
                self.assertIn(f"{MASK}\n{MASK}\n{MASK}\n{MASK}", shown)


if __name__ == "__main__":
    unittest.main()
