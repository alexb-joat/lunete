# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Bug hunt, Dashboard: numbers a source may hand over that are not ordinary (NaN, Infinity, huge, bool, text).
Whatever a source says, the Dashboard's JSON must parse in a browser (no NaN, no Infinity) and sampling must not raise."""

import json
import unittest

from lunete.board import Board
from lunete.nodes import Nodes
from tests.test_board import TRIODITIS_UP, Clock, running
from tests.test_board_outside import T0, OutsideTest
from tests.test_nodes import FakeHttp, FakeSystem

ODD = [float("nan"), float("inf"), float("-inf"), -0.0, 1e308, -1e308, True, False, "5", "nan", None, [], {}, 10**400]


def strict(obj):
    """What a browser's JSON.parse accepts: raises on NaN and Infinity."""
    return json.dumps(obj, ensure_ascii=False, allow_nan=False)


def no_odd_numbers(test, state):
    """Every number in a dashboard state is finite and not negative zero."""
    def walk(x, path):
        if isinstance(x, float):
            test.assertTrue(x == x and abs(x) != float("inf"), f"non-finite at {path}")
        elif isinstance(x, dict):
            for k, v in x.items():
                walk(v, f"{path}.{k}")
        elif isinstance(x, list):
            for i, v in enumerate(x):
                walk(v, f"{path}[{i}]")
    walk(state, "state")


class OutsideNumbersTest(OutsideTest):
    def test_budget_figures_that_are_not_ordinary_numbers_never_reach_the_json(self):
        self.calls([(T0 - 10, 0, 200, "acme")])
        for field in ("today", "month"):
            for odd in ODD:
                self.budget = {"providers": {"acme": {field: odd, "caps": {"daily_usd": odd, "monthly_usd": odd}}}, "limits": []}
                try:
                    rows = self.outside().rows(T0)
                except Exception as e:  # noqa: BLE001
                    self.fail(f"{field}={odd!r}: {type(e).__name__}: {e}")
                with self.subTest(field=field, odd=repr(odd)[:20]):
                    strict(rows)

    def test_a_rate_limit_that_resets_at_infinity_does_not_crash_the_lane(self):
        self.calls([(T0 - 10, 0, 200, "acme")])
        for odd in (float("inf"), 1e308, float("nan")):
            self.budget = {"providers": {"acme": {}}, "limits": [{"provider": "acme", "remaining": 0, "reset_at": odd, "name": "rpm"}]}
            with self.subTest(reset_at=repr(odd)):
                strict(self.outside().rows(T0))

    def test_credit_left_that_is_not_finite_is_not_shown(self):
        self.calls([(T0 - 10, 0, 200, "acme")])
        for odd in (float("nan"), float("inf"), 1e308):
            self.accounts = {"providers": {"acme": {"remaining": odd}}}
            with self.subTest(left=repr(odd)):
                strict(self.outside().rows(T0))

    def test_plan_windows_that_are_not_ordinary_never_crash(self):
        for odd in (float("nan"), float("inf"), 1e308, "5", True, -1, None):
            self.windows = {"available": True, "session": {"active": True, "turns": odd, "resets_at": odd},
                            "week": {"active": True, "turns": odd}}
            with self.subTest(odd=repr(odd)):
                strict(self.outside().rows(T0))

    def test_ci_times_that_are_not_ordinary_do_not_crash(self):
        r = {"status": "completed", "conclusion": 5, "headBranch": "main", "createdAt": 5, "updatedAt": [], "workflowName": 7}
        self.repos = [str(self.tmp)]
        self.gh.answers = [r, {"status": 1, "conclusion": None, "headBranch": ["main"]}]
        strict(self.rows())


class BoardNumbersTest(unittest.TestCase):
    """A tool's own /healthz numbers all the way to the dashboard JSON."""

    def board(self, body):
        clock = Clock(T0)
        http = FakeHttp({**TRIODITIS_UP, "http://127.0.0.1:8787/healthz": (200, body)})
        nodes = Nodes(8788, systemctl=FakeSystem({"trioditis.service": running()}), http_get=http, system="Linux", clock=clock, ttl=0)
        return Board(nodes, clock=clock, cores=1)

    def test_a_tool_figure_is_either_shown_finite_or_dropped(self):
        for odd in ("NaN", "Infinity", "-Infinity", "1e308", "-0.0", "1e400", "true", '"5"', "null"):
            body = ('{"numbers":[{"label":"q","value":' + odd + "}]}").encode()
            with self.subTest(odd=odd):
                state = self.board(body).sample()
                strict(state)
                no_odd_numbers(self, state)


class OwnFiguresTest(unittest.TestCase):
    """A tool's own figures may carry the names Lunete uses for its own: memory, CPU, restarts."""

    def setUp(self):
        self.clock = Clock(T0)
        self.http = FakeHttp({})
        nodes = Nodes(8788, systemctl=FakeSystem({"trioditis.service": running(MemoryCurrent="50000000")}), http_get=self.http,
                      system="Linux", clock=self.clock, ttl=0)
        self.board = Board(nodes, clock=self.clock, cores=1)

    def sample(self, *numbers):
        """One reading while Trioditis reports these figures; its row."""
        self.http.answers["http://127.0.0.1:8787/health"] = (200, json.dumps({"numbers": list(numbers)}).encode())
        self.clock.t += 10
        return next(r for r in self.board.sample()["lanes"][0]["rows"] if r["id"] == "trioditis")

    def line(self, row):
        return row["trend"]["unit"], [v for _, v in row["trend"]["points"]]

    def test_a_figure_named_memory_has_a_line_of_its_own(self):
        for unit in ("GB", "MB"):  # another unit, then the very one Lunete uses
            with self.subTest(unit=unit):
                self.setUp()
                for _ in range(3):
                    row = self.sample({"label": "memory", "value": 7, "unit": unit})
                self.assertEqual(self.line(row), (unit, [7, 7, 7]))
                self.assertEqual([x["value"] for x in row["numbers"]][:2], [7, 50])  # both still show

    def test_lunetes_own_line_goes_on_when_the_tool_stops_reporting(self):
        self.sample({"label": "memory", "value": 7, "unit": "MB"})
        self.assertEqual(self.line(self.sample()), ("MB", [50, 50]))

    def test_two_figures_of_one_name_do_not_mix(self):
        for _ in range(2):
            row = self.sample({"label": "queue", "value": 1}, {"label": "queue", "value": 9})
        self.assertEqual(self.line(row), ("", [1, 1]))

    def test_a_figure_that_changes_its_unit_starts_a_new_line(self):
        self.sample({"label": "cache", "value": 900, "unit": "MB"})
        self.assertEqual(self.line(self.sample({"label": "cache", "value": 1.1, "unit": "GB"})), ("GB", [1.1]))

    def test_a_figure_keeps_its_line_when_another_joins_before_it(self):
        self.sample({"label": "queue", "value": 1})
        self.sample({"label": "new", "value": 5}, {"label": "queue", "value": 2})
        self.assertEqual(self.line(self.sample({"label": "queue", "value": 3})), ("", [1, 2, 3]))

    def test_the_page_gets_the_same_fields_as_before(self):
        row = self.sample({"label": "memory", "value": 7, "unit": "GB"})
        self.assertEqual({tuple(x) for x in row["numbers"] + row["more"]}, {("label", "value", "unit", "text")})


class UnitFiguresTest(unittest.TestCase):
    """What `systemctl show` may print in the figure fields, through to the row."""

    def board(self, clock, **props):
        nodes = Nodes(8788, systemctl=FakeSystem({"trioditis.service": running(**props)}), http_get=FakeHttp(dict(TRIODITIS_UP)),
                      system="Linux", clock=clock, ttl=0)
        return Board(nodes, clock=clock, cores=2)

    def test_odd_figures_never_raise_or_show_a_negative_or_over_100_cpu(self):
        odd = ["", "[not set]", "-1", "abc", "18446744073709551615", "18446744073709551614", "0", "1e9", "9" * 40, " 5 ", "５"]
        for field in ("MemoryCurrent", "CPUUsageNSec", "NRestarts", "ActiveEnterTimestamp"):
            for v in odd:
                clock = Clock(T0)
                board = self.board(clock, **{field: v})
                for _ in range(3):
                    state = board.sample()
                    clock.t += 10
                strict(state)
                for r in state["lanes"][0]["rows"]:
                    for x in r["numbers"] + r["more"]:
                        with self.subTest(field=field, v=v, label=x["label"]):
                            self.assertGreaterEqual(x["value"], 0)
                            if x["unit"] == "%":
                                self.assertLessEqual(x["value"], 100)

    def test_cpu_after_a_restart_that_resets_the_counter_is_skipped_not_negative(self):
        clock = Clock(T0)
        board = self.board(clock, CPUUsageNSec="9000000000")
        board.sample()
        clock.t += 10
        board.nodes._systemctl.units["trioditis.service"]["CPUUsageNSec"] = "100"
        state = board.sample()
        for r in state["lanes"][0]["rows"]:
            for x in r["numbers"] + r["more"]:
                self.assertGreaterEqual(x["value"], 0)

    def test_two_samples_in_the_same_second_do_not_divide_by_zero(self):
        clock = Clock(T0)
        board = self.board(clock, CPUUsageNSec="1000")
        board.sample()
        board.sample()


if __name__ == "__main__":
    unittest.main()
