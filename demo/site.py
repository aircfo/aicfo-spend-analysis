"""Build the public demo site: Acme's dashboard as one web page anyone can open.

Usage:
  python3 -m demo.site <folder>

Builds Acme (demo.acme) in a scratch folder, makes its dashboard page with the skill's own
builder, and writes <folder>/index.html with the logo beside it. GitHub Pages publishes that
folder. Everything on the page is made up, and a strip across the top says so.

The dashboard page is written to be published as a claude.ai artifact, which wraps it in a
document of its own. A plain website has no such wrapper, so this adds one.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

from demo.acme import build_acme_demo

PAGE_BUILDER = Path(__file__).resolve().parent.parent / "skills" / "ai-spend-analysis" / "scripts" / "build_dashboard_page.py"
LOGO_FILE_NAME = "aircfo-logo.png"
REPO_URL = "https://github.com/aircfo/aicfo-spend-analysis"

DOCUMENT_START = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="description" content="A demo of airCFO's open-source AI spend analysis, on made-up data for a company called Acme.">
<style>
html, body { margin: 0; padding: 0; }
.demo-strip { background: #fdf3e3; color: #132c3a; font: 500 14px/1.4 Inter, system-ui, sans-serif; padding: 10px 16px; text-align: center; }
.demo-strip a { color: inherit; font-weight: 600; }
</style>
</head>
<body>
"""
DEMO_STRIP = (
    '<div class="demo-strip" role="note">This is a demo. Acme is a made-up company and every number here is invented. '
    f'It was built with airCFO\'s open-source AI spend analysis: <a href="{REPO_URL}">get it on GitHub</a>.</div>\n'
)
DOCUMENT_END = "\n</body>\n</html>\n"


def build_site(folder: Path) -> Path:
    """Write the demo site into `folder` and return the page's path."""
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as scratch:
        workspace = Path(scratch) / "acme"
        dashboard_data = build_acme_demo(workspace)
        subprocess.run([sys.executable, str(PAGE_BUILDER), str(workspace)], check=True, capture_output=True)
        built = dashboard_data.with_name("dashboard.html")
        page = folder / "index.html"
        page.write_text(DOCUMENT_START + DEMO_STRIP + built.read_text(encoding="utf-8") + DOCUMENT_END, encoding="utf-8")
        shutil.copyfile(built.with_name(LOGO_FILE_NAME), folder / LOGO_FILE_NAME)
    return page


def main(argv: Sequence[str]) -> int:
    if len(argv) != 1:
        print("usage: python3 -m demo.site <folder>", file=sys.stderr)
        return 2
    page = build_site(Path(argv[0]).expanduser())
    print(f"Wrote {page}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
