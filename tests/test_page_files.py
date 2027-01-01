"""Checks on the page's files that need no browser."""
import re
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "static"
OURS = [*STATIC.glob("workbench.js"), *STATIC.glob("page-*.js")]


def test_the_page_never_runs_typed_text():
    for file in OURS:
        text = file.read_text(encoding="utf-8")
        assert not re.search(r"\beval\s*\(|new Function|\bFunction\s*\(|setTimeout\s*\(\s*[\"'`]|innerHTML|insertAdjacentHTML|document\.write", text), file.name


def test_every_id_the_scripts_use_exists():
    made = "".join(f.read_text(encoding="utf-8") for f in OURS)
    html = (STATIC / "workbench.html").read_text(encoding="utf-8")
    ids = set(re.findall(r'\$\("([\w-]+)"\)', made))
    known = set(re.findall(r'\bid="([\w-]+)"', html)) | set(re.findall(r'\bid: "([\w-]+)"', made))
    assert ids - known == set()


def test_page_files_load_before_the_workbench():
    html = (STATIC / "workbench.html").read_text(encoding="utf-8")
    order = re.findall(r"/static/([\w-]+\.js)", html)
    assert order[-1] == "workbench.js" and {f.name for f in OURS} <= set(order)
