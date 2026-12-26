# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""What happens at the two limits of a long command: masks that can't be checked in time, and a card that can't show it all.

The commands here are texts that are read and masked. None of them is ever run.
"""

import time

import pytest

from lunete import gate, redact, risks

SECRET = "pw-made-up-4471"


@pytest.fixture
def no_time(monkeypatch):
    """As for a command made to be slow to read: there is no time to try the masks one by one."""
    monkeypatch.setattr(redact, "_MOST_READING", 0)
    redact._spans.cache_clear()
    yield
    redact._spans.cache_clear()


def body(command):
    return {"session_id": "s", "cwd": "/nowhere", "command": command}


@pytest.mark.parametrize("start, unit", [("sudo chmod ", "a"), ("sudo chmod ", "o")])
def test_one_long_word_after_chmod_is_checked_at_once(start, unit):
    """Two parts of the rule could each take any of these letters, so it tried every way to share them out."""
    command = start + unit * (risks.MAX_CHECKED - len(start))
    began = time.perf_counter()
    risks.classify(command)
    assert time.perf_counter() - began < 1.0


@pytest.mark.parametrize("mode, found", [("o+w", True), ("a=rw", True), ("ugo+w", True), ("u+w", False), ("go-w", False),
                                         ("u=r,o=w", True), ("aaa+x", False), ("oaw", False), ("+w", False)])
def test_the_chmod_rule_still_finds_the_same_modes(mode, found):
    assert any("every user" in text for _, text in risks.classify(f"chmod {mode} notes.txt")) is found


def test_a_secret_stays_masked_when_the_masks_cannot_be_checked(no_time):
    command = f"sudo id; TOKEN={SECRET} true"
    assert SECRET not in redact.redact_command(command, None, paths=True)
    assert redact.unchecked(command) == 0  # the mask covers nothing Lunete holds a command for


def test_a_mask_that_may_hide_what_runs_takes_allow_away(tmp_path, no_time):
    g = gate.Gate(tmp_path)
    try:
        req = g.submit(body(f"sudo id; TOKEN='sudo {SECRET}' true"))
        assert SECRET not in req.command and SECRET not in req.saved
        assert req.unchecked == len(f"'sudo {SECRET}'")
        assert f"({req.unchecked:,} characters)" in req.rules[-1][1]
        with pytest.raises(gate.GateError) as refused:
            g.decide(req.id, "allow")
        assert refused.value.status == 409
        assert g.decide(req.id, "deny")["decision"] == "deny"
    finally:
        g.close()


def test_an_ordinary_held_command_can_still_be_allowed(tmp_path):
    g = gate.Gate(tmp_path)
    try:
        req = g.submit(body(f"sudo id; TOKEN='sudo {SECRET}' true"))
        assert req.unchecked == 0 and [lv for lv, _ in req.rules].count("danger") == 1
        assert g.decide(req.id, "allow")["decision"] == "allow"
    finally:
        g.close()


@pytest.mark.parametrize("length", [gate.SHOWN_COMMAND + 100, 5_000, 30_000])
def test_a_command_too_long_for_the_card_shows_its_beginning_and_its_end(length):
    start, end = "sudo id; echo first ", f" ; TOKEN={SECRET} echo last"
    command = start + "word " * ((length - len(start) - len(end)) // 5) + end
    command += "x" * (length - len(command))
    req = gate.Request(body(command), 60)
    assert req.truncated and len(req.command) <= gate.SHOWN_COMMAND
    assert req.command.startswith(start) and "echo last" in req.command[-200:]
    assert SECRET not in req.command
    left_out = int(req.command.split("… ")[1].split(" characters")[0].replace(",", ""))
    shown = redact.redact_command(command, None, paths=True)
    head, tail = gate.SHOWN_COMMAND - gate.SHOWN_END - 100, gate.SHOWN_END
    assert left_out == len(shown) - head - tail
