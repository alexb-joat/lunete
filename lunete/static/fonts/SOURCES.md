# Fonts that ship with Lunete

The two families Dawn and Dusk use: Alegreya Sans for text (three weights) and Geist Mono for code. They are bundled
so the page loads nothing from another site: `server.py` serves the four `.woff2` files from `/static/fonts/` through
its `FONTS` allowlist, and the `@font-face` rules are at the top of `index.html`. The licence files are not served;
they ship beside the fonts in the source tree and in the wheel, one per family.

Each file is the family's own woff2 from its repository, renamed here so the URL allowlist stays plain (no `[`, `]`
or `,`). Every licence is the SIL Open Font License 1.1.

| Face | Release | From | Original name | Name here | Licence (original → here) | Weight in `@font-face` |
|---|---|---|---|---|---|---|
| Alegreya Sans | 2.008, commit b19cf06866bb | github.com/huertatipografica/Alegreya-Sans | `fonts/webfonts/AlegreyaSans-Regular.woff2` | `alegreya-sans.woff2` | `OFL.txt` → `alegreya-sans-OFL.txt` | 400 |
| Alegreya Sans | 2.008, commit b19cf06866bb | same | `fonts/webfonts/AlegreyaSans-Medium.woff2` | `alegreya-sans-medium.woff2` | (same file) | 500 |
| Alegreya Sans | 2.008, commit b19cf06866bb | same | `fonts/webfonts/AlegreyaSans-Bold.woff2` | `alegreya-sans-bold.woff2` | (same file) | 700 |
| Geist Mono | v1.9.2 | github.com/vercel/geist-font | `GeistMono[wght].woff2` | `geist-mono.woff2` | `OFL.txt` → `geist-mono-OFL.txt` | 100–900 |

Alegreya Sans was fetched on 18 Dec 2026 from the default branch at the commit named, the newest build: the
repository's `v2.008` tag points at an earlier commit whose files are still version 2.007 (the redesign board used
those). Both families cover Russian, Serbian Cyrillic and Ukrainian in full (checked with fontTools' character map),
and Alegreya Sans has tabular figures (`tnum`). Its licence file is stored with LF line endings (the repository's copy has CRLF; the text is the same). Geist Mono was fetched on 27 Nov 2026.

## Checksums (SHA-256)

A unit test (`tests/test_lunete.py`, `test_bundled_fonts_match_their_checksums`) checks every file here against this
list and checks that the list names exactly the served fonts and their licences.

```
241822dcf389a77db3f0ad2f675d69983a4a392c31b52600f804a3e94cb57dc0  alegreya-sans.woff2
4be9b2bb83c040ea434731af5691593a3f73facbd830d42b8cf4752589c62c3d  alegreya-sans-medium.woff2
88977a9ef66c7930d5eef74a1eda7e28b03af4fbd42d47c72956f76627028190  alegreya-sans-bold.woff2
0677891e6a143f297350d260ad766ad33bfc18ed5fa4f213acf648d6b597ec1a  alegreya-sans-OFL.txt
5d93ee62680bbec1abc5405c2658311f9396f6f9a821ef8551ec463887e600d4  geist-mono.woff2
021caa749f89fecd7c2e40a50499de29e84d2bc19251659b47d499c2fbfffc17  geist-mono-OFL.txt
```
