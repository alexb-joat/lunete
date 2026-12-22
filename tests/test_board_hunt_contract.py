# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Bug hunt, Dashboard: odd input to the /healthz `numbers` reader and to `parse_show`."""

import json
import unittest

from lunete.nodes import contract_numbers, parse_show


class ContractNumbersTest(unittest.TestCase):
    def numbers(self, *items):
        return contract_numbers(json.dumps({"numbers": list(items)}).encode())

    def test_huge_and_odd_values(self):
        got = self.numbers({"label": "a", "value": 1e308}, {"label": "b", "value": -0.0}, {"label": "c", "value": 10**400},
                           {"label": "d", "value": "5"}, {"label": "e", "value": True})
        for x in got:
            self.assertTrue(x["value"] == x["value"])
            json.dumps(x, allow_nan=False)

    def test_non_standard_json_constants(self):
        for body in (b'{"numbers":[{"label":"a","value":NaN}]}', b'{"numbers":[{"label":"a","value":Infinity}]}',
                     b'{"numbers":[{"label":"a","value":-Infinity}]}'):
            self.assertEqual(contract_numbers(body), [])

    def test_a_thousand_items_give_at_most_eight(self):
        items = [{"label": f"n{i}", "value": i} for i in range(1000)]
        self.assertEqual(len(self.numbers(*items)), 8)

    def test_bad_bodies(self):
        for body in (b"", b"\xff\xfe\x00", b"[]", b"null", b'{"numbers": 5}', b'{"numbers": [null, 1, "x", []]}', b"\xef\xbb\xbf{}"):
            self.assertEqual(contract_numbers(body), [])

    def test_labels_and_units_at_their_edges(self):
        got = self.numbers({"label": " " * 5, "value": 1}, {"label": "x" * 40, "value": 1}, {"label": "x" * 41, "value": 1},
                           {"label": "u", "value": 1, "unit": "x" * 12}, {"label": "v", "value": 1, "unit": "x" * 13},
                           {"label": "w", "value": 1, "unit": 5}, {"label": "l\x00", "value": 1})
        self.assertNotIn("x" * 41, [x["label"] for x in got])
        self.assertNotIn("v", [x["label"] for x in got])


class ParseShowTest(unittest.TestCase):
    def test_odd_text(self):
        self.assertEqual(parse_show(""), {})
        self.assertEqual(parse_show(None), {})  # type: ignore[arg-type]
        self.assertEqual(parse_show("A=1\nA=2"), {"A": "2"})
        self.assertEqual(parse_show("no equals sign\n=empty key\nK=a=b"), {"": "empty key", "K": "a=b"})
        self.assertEqual(parse_show("K=1\r\nL=2\r\n"), {"K": "1", "L": "2"})

    def test_a_huge_input_is_read_in_full_without_error(self):
        text = "\n".join(f"K{i}={i}" for i in range(50_000))
        self.assertEqual(len(parse_show(text)), 50_000)


if __name__ == "__main__":
    unittest.main()
