# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""The 0.4 name. `python -m hlidskjalv` runs Lunete for this release, so login items and services
written by 0.4 keep starting. Use `python -m lunete`; this package goes away in a later release."""
from lunete import deprecated
from lunete.__main__ import main

deprecated("`python -m hlidskjalv`", "`python -m lunete`", "same arguments")
main()
