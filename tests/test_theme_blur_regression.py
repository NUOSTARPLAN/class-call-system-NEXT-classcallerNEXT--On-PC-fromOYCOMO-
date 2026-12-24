# -*- coding: utf-8 -*-
"""v3.0.05 performance regression: themes must not use live backdrop blur."""
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "2.0.0"))
import theme  # noqa: E402


class ThemeBlurRegressionTest(unittest.TestCase):
    def test_every_builtin_theme_avoids_backdrop_filter(self):
        builtins = [p for p in theme.list_plugins(refresh=True) if p["builtin"]]
        self.assertGreaterEqual(len(builtins), 1, "no built-in themes discovered")
        # Include disabled/removed built-ins too: scan source files directly.
        base = os.path.join(ROOT, "2.0.0", "plugins")
        files = []
        for name in sorted(os.listdir(base)):
            path = os.path.join(base, name, "theme.css")
            if os.path.isfile(path):
                files.append(path)
        for pid in ("office-light", "fur-restrained", "poolside", "nightpack",
                    "bloomcat", "cinnabar", "midnight-rose"):
            self.assertIn(os.path.join(base, pid, "theme.css"), files)
        for path in files:
            with open(path, "r", encoding="utf-8-sig") as f:
                css = f.read()
            # Strip CSS comments first; declaration only.
            css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
            self.assertIsNone(
                re.search(r"(?:^|[;{])\s*(?:-webkit-)?backdrop-filter\s*:", css),
                "theme uses costly backdrop-filter: %s" % path)


if __name__ == "__main__":
    unittest.main()
