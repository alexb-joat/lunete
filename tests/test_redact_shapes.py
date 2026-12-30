# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Masking by the shape a secret is written in: URLs, and JSON or Python-style names in quotes. Every value is made up."""
from __future__ import annotations

import time
import unittest

from lunete.redact import MASK, redact

BEGIN = "-----BEGIN PRIVATE KEY-----"
HIDDEN = [  # (written, shown)
    ("redis-cli -u redis://:pw@host:6379/0", f"redis-cli -u redis://{MASK}@host:6379/0"),
    ("curl https://bob:a@b@host/x", f"curl https://{MASK}@host/x"),
    ("curl https://bob:a@b:c@d@host", f"curl https://{MASK}@host"),
    ("curl https://bob@corp.example:pw@host/", f"curl https://{MASK}@host/"),
    ("psql postgres://bob:pw@db/x?to=a@b", f"psql postgres://{MASK}@db/x?to=a@b"),
    ('["https://bob:pw@host","a@b"]', f'["https://{MASK}@host","a@b"]'),
    ("https://bob:p#w@host/", f"https://{MASK}@host/"),
    ('{"password": "x"}', f'{{"password": "{MASK}"}}'),
    ('{"password":"x y","user":"bob"}', f'{{"password":"{MASK}","user":"bob"}}'),
    ("{'db_password': 'x'}", f"{{'db_password': '{MASK}'}}"),
    ('{"token": "x", "secret": "y", "api_key": "z"}', f'{{"token": "{MASK}", "secret": "{MASK}", "api_key": "{MASK}"}}'),
    ('{"x-api-key": "x", "apiKey": "y"}', f'{{"x-api-key": "{MASK}", "apiKey": "{MASK}"}}'),
    (r'{"password": "a\"b c", "n": 1}', f'{{"password": "{MASK}", "n": 1}}'),
    (r"{'password': 'a\'b c', 'n': 1}", f"{{'password': '{MASK}', 'n': 1}}"),
    (r'{"password": "ends in \\", "n": 1}', f'{{"password": "{MASK}", "n": 1}}'),
    (r'curl -d "{\"password\": \"a b\", \"n\": 1}" host', rf'curl -d "{{\"password\": \"{MASK}\", \"n\": 1}}" host'),
    (r'curl -d "{\"password\": \"a\\\"b c\", \"n\": 1}" host', rf'curl -d "{{\"password\": \"{MASK}\", \"n\": 1}}" host'),
    ('os.environ["API_KEY"] = "x"', f'os.environ["API_KEY"] = "{MASK}"'),
    ("{'password': b'x'}", f"{{'password': b'{MASK}'}}"),
    ("git clone https://bob:p/w@host/repo", f"git clone https://{MASK}@host/repo"),
    ("https://bob:p/w/x@host/@me and https://b:p@h", f"https://{MASK}@host/@me and https://{MASK}@h"),
    ('{"api_key": ["x", "y z"], "user": ["bob"]}', f'{{"api_key": ["{MASK}", "{MASK}"], "user": ["bob"]}}'),
    ('{"secret": {"value": "x", "n": {"b": "y"}}, "user": "bob"}',
     f'{{"secret": {{"value": "{MASK}", "n": {{"b": "{MASK}"}}}}, "user": "bob"}}'),
    ('{"secret": {"command": "get-key", "value": "x"}}', f'{{"secret": {{"command": "get-key", "value": "{MASK}"}}}}'),
    (r'"{\"api_key\": [\"x\"], \"user\": \"bob\"}"', rf'"{{\"api_key\": [\"{MASK}\"], \"user\": \"bob\"}}"'),
    ('login(("password", "x"), "bob")', f'login(("password", "{MASK}"), "bob")'),
    ('{"api_key": ["never closed', f'{{"api_key": ["{MASK} closed'),
    ('{"token_url": "https://bob:pw@h/t"}', f'{{"token_url": "https://{MASK}@h/t"}}'),
    ('{"file_token": "x", "url_password": "y"}', f'{{"file_token": "{MASK}", "url_password": "{MASK}"}}'),
    ('{"password": 12345}', f'{{"password": {MASK}}}'),
    ('{"password": "never closed', f'{{"password": "{MASK} closed'),
    (r'PASSWORD="a\"b c" run', f"PASSWORD={MASK} run"),
]
READABLE = [
    '{"password": null}', '{"password": true, "token": false}', '{"password": ""}', '{"max_tokens": 4096}', '{"key": "name"}',
    "https://host/@bob/post", "https://host:8080/a@b", "https://host/x?mail=a@b", "git clone git@host:me/repo.git",
    "scp file user@host:path", "redis://host:6379", "redis://host:6379/0", "ssh://git@host:22/me/repo", "https://bob@host/x",
    'say "password" twice', "http://h:80?x=1&to=me@x.org", "http://h:80#a@b", '["http://h:80","a@b"]', "TOKEN_URL=https://h/t",
    '{"token_limit": "4096", "token_url": "https://h/t", "password_file": "/run/p", "tokenType": "Bearer"}',
    "http://localhost:8080/@me", "https://host:$PORT/a@b", "http://[::1]:80/a@b", '["password", "user"]',
    'ask("password", "user", "host")',
]


class ShapesTest(unittest.TestCase):
    def test_hidden(self):
        for written, shown in HIDDEN:
            with self.subTest(written):
                self.assertEqual(redact(written), shown)

    def test_readable(self):
        for text in READABLE:
            with self.subTest(text):
                self.assertEqual(redact(text), text)

    def test_masking_twice_changes_nothing_more(self):
        for written, shown in HIDDEN:
            with self.subTest(written):
                self.assertEqual(redact(shown), shown)

    def test_a_long_hostile_line_is_quick(self):
        n = 100_000
        for name, piece in {
            "key": "KEY", "a": "a", "a-": "a-", "a.": "a.", "x://": "x://", "x://:": "x://:", "colons": ":", "ats": "a:@",
            "quotes": '"', "backslashes": "\\", "json names": '"token":', "open values": '"token":"', "escaped": '\\"token\\":\\"',
            "escaped inside": '"token":"\\"', "both quotes": "\"token\":'\\'", "spaces after": '"token" ', "KEY=": 'KEY="\\"',
            "bearer": "bearer ", "begin": "-----BEGIN ", "--token": "--token ", "words": "password ", "slashes": '"token":"\\\\',
            "lists": '"token":[', "objects": '"token":{"a":', "open lists": '"token":["', "pairs": '("token","', "pairs with x": '("token","x"',
            "slashed": "x://a:b/", "slash": "/", "brackets": "[", "names": '"a":',
        }.items():
            for head in ("", "https://", "https://a:", "https://a:b/", '"token"', '"token":"', '"token":[', "KEY"):
                line = head + piece * (n // len(piece))
                with self.subTest(name, head=head):
                    took = min(self._time(line) for _ in range(2))
                    self.assertLess(took, 0.2)
        for name, line in {"one gap": '"token"' + " " * n, "gap after": '"token":' + " " * n, "KEY gap": "KEY" + " " * n + "x",
                           "KEY= gap": "KEY=" + " " * n, "gap under a key's first line": f"{BEGIN}\n" + " " * (n // 4),
                           "gap in a quoted key": f'"{BEGIN}\\n' + " " * (n // 4), "gap in a cited key": f"> {BEGIN}\n> " + " " * (n // 4),
                           "tabs under a key's first line": f"{BEGIN}\r\n" + "\t" * (n // 4)}.items():
            with self.subTest(name):
                self.assertLess(min(self._time(line) for _ in range(2)), 0.2)

    @staticmethod
    def _time(line: str) -> float:
        start = time.perf_counter()
        redact(line)
        return time.perf_counter() - start


if __name__ == "__main__":
    unittest.main()
