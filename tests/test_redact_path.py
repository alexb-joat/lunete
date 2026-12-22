# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""`redact_path`: a folder's path keeps its names, and hides every secret `redact` hides in it. All secrets here are made up."""
import unittest

from lunete.redact import MASK, redact, redact_path

LONG = "0123456789abcdef" * 3


class RedactPath(unittest.TestCase):
    def test_an_ordinary_long_path_is_kept(self):
        for path in ("/home/ana/work/customer-portal/backend-services/api", "C:\\Users\\Ben\\customer-portal\\backend-services\\api"):
            self.assertEqual(redact_path(path), path)

    def test_a_secret_is_hidden_even_where_a_slash_is_part_of_it(self):
        for path, secret in (("/tmp/https://ana:hunter2pass@host/x", "hunter2pass"), ("/tmp/api_key=abc/def-rest", "def-rest"),
                             (f"/srv/{LONG}/x", LONG), ("/tmp/sk-ant-api03-abcdefghijklmnop/y", "abcdefghijklmnop")):
            with self.subTest(path=path):
                self.assertNotIn(secret, redact(path))
                self.assertNotIn(secret, redact_path(path))
                self.assertIn(MASK, redact_path(path))

    def test_it_is_cut_to_the_limit(self):
        self.assertEqual(len(redact_path("/ab" * 400, 500)), 500)


if __name__ == "__main__":
    unittest.main()
