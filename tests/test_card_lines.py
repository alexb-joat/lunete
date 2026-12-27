# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""The approval card shows a command as it will run: its lines, every program in it, and the characters nobody sees. The
page's own reader is cut out of app.js and run in Node (skipped without it). The samples are only read, never run."""

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from lunete.redact import redact_command, visible

APP = Path(__file__).resolve().parent.parent / "lunete" / "static" / "app.js"
NODE = shutil.which("node")
BLANKS = (0x2800, 0x00A0, 0x1680, 0x2003, 0x200A, 0x202F, 0x205F, 0x3000, 0x16FE4, 0x1D159)
SCRIPT = r"""
const fs = require("fs"), vm = require("vm");
const src = fs.readFileSync(process.argv[1], "utf8");
const from = src.indexOf("const C = "), end = src.indexOf("\n}", src.indexOf("function cmdLine(")) + 2;
const h = (tag, props, ...kids) => ({ tag, props: props || {}, kids: kids.flat(9).filter(k => k != null && k !== false),
  append(...k) { this.kids.push(...k.flat(9).filter(x => x != null)); } });
const text = n => typeof n !== "object" ? String(n) : (n.props.text || "") + n.kids.map(text).join("");
const ctx = { h };
vm.createContext(ctx);
vm.runInContext(src.slice(from, end) + "\n;globalThis.E = explainCommand; globalThis.L = cmdLine;\n"
  + "globalThis.S = typeof cardSummary === 'function' ? cardSummary : null;", ctx);
const out = JSON.parse(fs.readFileSync(0, "utf8")).map(cmd => {
  const ex = ctx.E(cmd);
  const line = ctx.L(cmd).line, stops = n => typeof n !== "object" ? [] : [...("tabindex" in n.props ? [n.props.tabindex] : []), ...n.kids.flatMap(stops)];
  return { lines: line.kids.map(text), summary: ex.summary, stops: stops(line),
    whole: ctx.S && ctx.S(ex, false), cut: ctx.S && ctx.S(ex, true),
    programs: ex.parts.filter(p => p.cls === "prog" || p.cls === "unk").map(p => p.t) };
});
console.log(JSON.stringify(out));
"""


def read(*commands: str) -> list:
    done = subprocess.run([NODE, "-e", SCRIPT, str(APP)], input=json.dumps(commands), capture_output=True, text=True, timeout=30)
    if done.returncode:
        raise AssertionError(done.stderr[-2000:])
    return json.loads(done.stdout)


@unittest.skipUnless(NODE, "Node is needed to run the page's reader")
class CardLinesTest(unittest.TestCase):
    def test_every_line_break_is_shown(self):
        samples = ["npm run build\npython3 other.py --all",
                   "npm run build # python3 is not used\npython3 other.py --all",
                   "python3 - <<'X'\nprint(1)\nX\nnpm run other",
                   "git status\npython3 other.py"]
        for command, got in zip(samples, read(*samples), strict=True):
            self.assertEqual([line.lstrip("$") for line in got["lines"]], command.split("\n"), command)

    def test_a_command_is_one_tab_stop_and_every_word_can_still_take_focus(self):
        (got,) = read("npm run build --all\npython3 other.py")
        self.assertEqual(got["stops"], ["0"] + ["-1"] * 5)

    def test_every_command_is_described(self):
        two, comment, heredoc, back, gap = read(
            "npm run build\npython3 other.py --all", "npm run build # not used\npython3 other.py",
            "python3 - <<'X'\nit's (\nX\nnpm run other", "npm run build & python3 other.py",
            "npm run build" + " " * 60 + "; python3 other.py")
        for got in (two, comment, back, gap):
            self.assertIn("2 commands. 1) Runs a script from package.json. 2) Runs Python (other.py).", got["summary"])
        self.assertIn("2 commands.", heredoc["summary"])
        self.assertIn("2) Runs a script from package.json.", heredoc["summary"])
        self.assertIn("run as code", heredoc["summary"])

    def test_more_commands_than_are_described_are_counted_and_named(self):
        got, = read("\n".join(["git status"] * 6 + ["other-tool x", "python3 y.py"]))
        self.assertIn("8 commands.", got["summary"])
        self.assertIn("And 4 more, not described here: git, other-tool, python3.", got["summary"])

    def test_a_command_inside_another_is_said(self):
        for command in ('echo "done $(python3 other.py)"', "echo `python3 other.py`", "diff <(python3 other.py) b",
                        "cat <<X\n$(python3 other.py)\nX"):
            got, = read(command)
            self.assertIn("Contains a command inside", got["summary"], command)
            self.assertIn("python3", got["summary"], command)
        for command in ("echo '$(python3 other.py)'", "echo $((1+2))", "ls # $(python3 x)", "cat <<'X'\n$(python3 x)\nX"):
            got, = read(command)
            self.assertNotIn("Contains a command", got["summary"], command)

    def test_nothing_after_a_quote_or_a_heredoc_is_swallowed(self):
        samples = ["git commit -m \"$(cat <<'EOF'\nit's (done\nEOF\n)\" && python3 other.py",
                   "echo $'it\\'s'\npython3 other.py", "let x=1<<n\npython3 other.py", "(( x = 1<<2 ))\npython3 other.py",
                   "echo a # it's\npython3 other.py", "cd a && (python3 other.py)", "if true\nthen python3 other.py\nfi"]
        for command, got in zip(samples, read(*samples), strict=True):
            self.assertIn("(other.py)", got["summary"], command)

    def test_the_end_word_of_a_heredoc_is_read_as_the_shell_reads_it(self):
        # Each ends where bash ends it; the last line is what a reader of only part of the word would stop at.
        samples = ["cat <<EOF$x\nhi\nEOF$x\ntouch made-up\nEOF",
                   'cat <<EOF"X"\nhi\nEOFX\ntouch made-up\nEOF',
                   "cat <<E\\OF\nhi\nEOF\ntouch made-up\nE",
                   "cat <<EOF:\nhi\nEOF:\ntouch made-up\nEOF",
                   "cat <<EO\\\nF\nhi\nEOF\ntouch made-up\nEO",
                   "cat <<E'O'F\nhi\nEOF\ntouch made-up\nE",
                   "cat <<\\EOF\nhi \\\nEOF\ntouch made-up",
                   "cat <<-E.F\n\thi\n\tE.F\ntouch made-up\nE",
                   "cat <<A <<B:\nhi\nA\nhi\nB:\ntouch made-up\nB",
                   'echo "$(cat <<E\\OF\nit\'s (\nEOF\n)"; touch made-up']
        for command, got in zip(samples, read(*samples), strict=True):
            self.assertIn("Creates an empty file", got["summary"], command)
            self.assertNotIn("can't tell", got["summary"], command)

    def test_where_the_end_word_is_not_certain_the_lines_are_commands_and_the_card_says_so(self):
        samples = ["cat <<EOF\nhi \\\nEOF\ntouch made-up\nEOF",
                   "cat <<E\\\n\\\nOF\nit's\nEO\\\nF\ntouch made-up",
                   "cat <<$'EOF'\nit's\nEOF\ntouch made-up\n$EOF",
                   "cat <<$(x)\nit's\n$(x)\ntouch made-up\n$",
                   "cat <<EOF\r\nit's\r\nEOF\r\ntouch made-up\r\nEOF",
                   "echo ${x:-<<E }\ntouch made-up\nE",
                   "cat <<A <<\"B C\"\nhi\nA\nit's\nB C\ntouch made-up",
                   "cat <<EOF\nit's\ntouch made-up",
                   'echo "$(cat <<$\'E\'\nhi\nE\ntouch made-up\n)"']
        for command, got in zip(samples, read(*samples), strict=True):
            self.assertRegex(got["summary"], "Creates an empty file|(not described here|runs too): .*touch", command)
            self.assertIn("can't tell for sure where the text after << ends", got["summary"], command)
        arithmetic, = read("(( x = 1<<2 ))\ntouch made-up\n2")
        self.assertIn("Creates an empty file", arithmetic["summary"])

    def test_a_command_is_named_or_the_card_says_it_could_not_read_all(self):
        # bash runs other-tool in each of these.
        samples = ["cat <<E \\\n; other-tool\nx\nE",
                   "echo a\\\n#; other-tool",
                   "echo \\\na\\\n#x; other-tool",
                   "other-\\\ntool",
                   "echo $[a[0]<<E ]\nother-tool\nE",
                   "a[1<<E ]=1\nother-tool\nE",
                   "echo $[ 1 +\n1<<E ]\nother-tool\nE",
                   "echo $(case x in x) other-tool;; esac)",
                   'echo "$(case x in x) other-tool;; esac)"',
                   "echo $(echo $(echo $(echo $(echo $(other-tool)))))",
                   "echo `echo \\`other-tool\\``",
                   "echo $((other-tool) | cat)",
                   "time -p other-tool", "sudo -E other-tool", "{fd}>out other-tool",
                   "eval 'other-tool'", "bash -c 'other-tool'", "trap other-tool EXIT", "coproc other-tool",
                   "function f { other-tool; }; f", "env other-tool", "command other-tool", "nohup other-tool",
                   "timeout 5 other-tool", "echo | xargs other-tool", "find . -exec other-tool ';'",
                   "echo other-tool | bash", "bash <<< other-tool", "x=other-tool; $x"]
        for command, got in zip(samples, read(*samples), strict=True):
            named = re.search(r"(Runs|\d\)) [^.]*other-tool|runs too: [^.]*other-tool", got["summary"])
            said = "couldn't read all of it" in got["summary"] or "can't tell for sure" in got["summary"]
            self.assertTrue(named or said, f"{command!r}: {got['summary']}")

    def test_an_ordinary_command_is_read_without_that_warning(self):
        samples = ["npm test \\\n  --silent", "git status && \\\nnpm test", "[ -f a ] && cat <<E\nx\nE",
                   "echo ${HOME} $[1+2] <in.txt", "echo $(grep case notes.txt)", "echo $((1+(2*3)))",
                   "echo `date`", "time npm test", "sudo apt update", "bash build.sh", "find . -name '*.py'",
                   "echo '[' && ls"]
        for command, got in zip(samples, read(*samples), strict=True):
            self.assertNotIn("couldn't read all", got["summary"], command)
            self.assertNotIn("can't tell", got["summary"], command)

    def test_a_variable_set_before_a_program_names_both(self):
        got, = read("PAGER=./other.sh git log")
        self.assertIn("with PAGER=./other.sh set for it", got["summary"])
        self.assertNotIn("A command.", got["summary"])

    def test_redirects_and_continued_lines_are_not_commands(self):
        for command in ("npm test > out.txt 2>&1", "npm test \\\n  --silent &> log", "grep x < in.txt >> out.txt"):
            got, = read(command)
            self.assertNotIn("commands.", got["summary"], command)

    def test_many_empty_lines_are_counted_not_shown(self):
        got, = read("npm run build" + "\n" * 40 + "python3 other.py")
        self.assertEqual(got["lines"][1], "(39 empty lines)")
        self.assertEqual(len(got["lines"]), 3)

    def test_a_card_cut_to_its_two_ends_describes_no_command(self):
        got, = read("git status\n\u2026 9,000 characters are not shown \u2026\npython3 other.py")
        self.assertEqual(got["whole"], got["summary"])
        self.assertEqual(got["cut"], "This command is too long to describe here. Read both its beginning and its end before you answer.")
        self.assertIn("text: cardSummary(ex, it.truncated)", APP.read_text(encoding="utf-8"))

    def test_the_text_is_shown_as_written(self):
        samples = ['echo "a  b"; ls', "a&&b|c", "for f in *.txt; do cat $f; done", "x(){ :; }"]
        for command, got in zip(samples, read(*samples), strict=True):
            self.assertEqual(got["lines"][0].replace("$", "", 1).replace(" ", ""), command.replace(" ", ""), command)


class BlankCharactersTest(unittest.TestCase):
    def test_a_blank_that_ends_no_word_shows_its_code_in_a_command(self):
        for code in BLANKS:
            with self.subTest(code=f"U+{code:04X}"):
                self.assertEqual(redact_command(f"make{chr(code)}x"), f"make\u27e8U+{code:04X}\u27e9x")

    def test_in_a_file_name_it_stays(self):
        self.assertEqual(visible("a\u3000b\u202fc"), "a\u3000b\u202fc")


if __name__ == "__main__":
    unittest.main()
