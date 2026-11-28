# Fonts that ship with Lunete

The six faces the page's themes use, two per family (Graphite, Ledger, Tide; the family names live in `app.js`
`THEME_FAMILIES`). They are bundled so the page loads nothing from another site: `server.py` serves the six
`.woff2` files from `/static/fonts/` through its `FONTS` allowlist, and the `@font-face` rules are at the top of
`index.html`. The licence files are not served; they ship beside the fonts in the source tree and in the wheel.

Each file is a copy of the one on the theme design board, fetched on 27 Nov 2026 from the family's own repository
(the newest release where there is one, otherwise the default branch at the commit named) and renamed here so the
URL allowlist stays plain (no `[`, `]` or `,`). Every licence is the SIL Open Font License 1.1.

| Face | Release | From | Original name | Name here | Licence (original → here) | Weights in `@font-face` |
|---|---|---|---|---|---|---|
| Golos Text | commit 4675bc94a323 | github.com/googlefonts/golos-text | `GolosText[wght].woff2` | `golos-text.woff2` | `OFL.txt` → `golos-text-OFL.txt` | 400–900 |
| Fira Code | 6.2 | github.com/tonsky/FiraCode | `FiraCode-VF.woff2` | `fira-code.woff2` | `LICENSE` → `fira-code-OFL.txt` | 300–700 |
| Commissioner | 1.012 | github.com/kosbarts/Commissioner | `Commissioner[FLAR,VOLM,wght].woff2` | `commissioner.woff2` | `OFL.txt` → `commissioner-OFL.txt` | 100–900 |
| Martian Mono | v1.1.0 | github.com/evilmartians/mono | `MartianMonoVF.woff2` | `martian-mono.woff2` | `OFL.txt` → `martian-mono-OFL.txt` | 100–800, width 75%–112.5% |
| Geologica | commit 685f38d7c9e8 | github.com/googlefonts/geologica | `Geologica[CRSV,SHRP,slnt,wght].woff2` | `geologica.woff2` | `OFL.txt` → `geologica-OFL.txt` | 100–900 |
| Geist Mono | v1.9.2 | github.com/vercel/geist-font | `GeistMono[wght].woff2` | `geist-mono.woff2` | `OFL.txt` → `geist-mono-OFL.txt` | 100–900 |

Geologica and Commissioner were converted to woff2 with fontTools from their variable TTF (Commissioner from
`fonts/variable/Commissioner[FLAR,VOLM,wght].ttf` in the release zip; the zip's own woff2 is the italic build). The
other four are the release's own woff2. All six cover Russian, Serbian Cyrillic and Ukrainian in full.

## Checksums (SHA-256)

A unit test (`tests/test_lunete.py`, `test_bundled_fonts_match_their_checksums`) checks every file here against this
list and checks that the list names exactly the served fonts and their licences.

```
8f363b9d41ad4a0325dafc912bab62b7efba63ed6d4f333d03ee7acf1c1d2ba3  golos-text.woff2
ff532f9e8789f09a9fdffc3c0954eedfb0a48be77b2e2eb90f5f82e4f347f50c  golos-text-OFL.txt
408e876a202f15ea6ee307a70a65cf40ceb222c589a0b17e0a3a371db96dd49f  fira-code.woff2
1d41e10031ab125302780a05ec4c91d218e47db0c7e37cf315cce5e608cdc25c  fira-code-OFL.txt
d70d2196fdaa9c053e2882428aa34a2f59c6def8a97ded234b08c7546f6da49b  commissioner.woff2
4a7d88c77b4bc39ff84f2e058ba8f015636c50ce33588a86d9da97defe519933  commissioner-OFL.txt
7cdf8e985a4872246d8c2a19333bcc5e8cbcf512746128823f35c1c43aac238a  martian-mono.woff2
ddafd2c3f37ef1d83ef284ca63e159befd3820850c5e9eded14ca52eee92c256  martian-mono-OFL.txt
2f34b5a09636b7b5ed4842ee6c0c579e1ee75676bd265ddde272f465887c0a76  geologica.woff2
778186245840aea0e60bec6a46e7fb1442e0cd78e41afeadffcd3e8824b379e0  geologica-OFL.txt
5d93ee62680bbec1abc5405c2658311f9396f6f9a821ef8551ec463887e600d4  geist-mono.woff2
021caa749f89fecd7c2e40a50499de29e84d2bc19251659b47d499c2fbfffc17  geist-mono-OFL.txt
```
