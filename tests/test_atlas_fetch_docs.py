"""atlas-fetch SKILL.md and its references (spec: atlas-fetch/agent-skill)."""

import csv
import re
import shlex

import pytest

from conftest import FETCH_SKILL_DIR, ROOT, af, run_fetch

SKILL = FETCH_SKILL_DIR / "SKILL.md"
DOCS = [SKILL, *sorted((FETCH_SKILL_DIR / "references").glob("*.md"))]
PREFIX = 'uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_fetch.py"'


def frontmatter():
    m = re.match(r"---\n(.*?)\n---\n", SKILL.read_text(), re.S)
    assert m, "SKILL.md must start with YAML frontmatter"
    fields = {}
    for line in m.group(1).splitlines():
        key, _, value = line.partition(":")
        assert key and value, line
        fields[key.strip()] = value.strip()
    return fields


def test_frontmatter():
    fm = frontmatter()
    assert set(fm) == {"name", "description", "allowed-tools"}
    assert fm["name"] == "atlas-fetch"
    d = fm["description"].lower()
    for word in ("download", "atlas", "plate", "iiif", "manifest", "atlas-stitch"):
        assert word in d, word
    assert "not for stitching scans already on disk" in d
    assert "tile servers" in d and "one standalone map image" in d
    assert len(fm["description"]) <= 1024
    assert fm["allowed-tools"] == f"Bash({PREFIX} *)"


def test_skill_is_short():
    assert len(SKILL.read_text().splitlines()) <= 150


def test_linked_references_exist():
    for doc in DOCS:
        for target in re.findall(r"\]\(([^)#]+\.md)\)", doc.read_text()):
            assert (doc.parent / target).exists(), (doc.name, target)
    linked = set(re.findall(r"\]\((references/[^)]+)\)", SKILL.read_text()))
    assert linked == {"references/sources.md", "references/troubleshooting.md"}


def doc_commands(doc):
    """Argument lists of every documented script command in a doc."""
    out = []
    for line in doc.read_text().splitlines():
        if "atlas_fetch.py" in line and not line.startswith("allowed-tools:"):
            assert PREFIX in line, line
            out.append(shlex.split(line.split(PREFIX, 1)[1]))
    return out


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: p.name)
def test_commands_use_skill_dir_and_exist(doc):
    text = doc.read_text()
    assert str(ROOT) not in text and "plugins/map-tools" not in text
    assert not re.search(r"(~|/Users/|/home/)\S*atlas_fetch", text)
    parser = af.build_parser()
    for args in doc_commands(doc):
        assert args and args[0] in {*af.COMMANDS, "--help"}, args
        if args[0] != "--help":
            parser.parse_args(args)      # every documented option exists


def test_workflow_steps_in_order():
    steps = re.findall(r"^\d\. \*\*([^*]+)\*\*", SKILL.read_text(), re.M)
    assert [s.split()[0].lower().strip(".") for s in steps] == [
        "find", "list", "check", "fetch", "report", "hand"]


def test_guardrails_recorded():
    brief = SKILL.read_text().lower()
    assert "never try to get past" in brief or "never get past" in brief
    assert "default delay" in brief
    assert "terms of use" in brief
    assert "challenge" in (FETCH_SKILL_DIR / "references" / "troubleshooting.md").read_text().lower()


def test_atlas_stitch_hands_off():
    stitch = ROOT / "plugins" / "map-tools" / "skills" / "atlas-stitch"
    assert "atlas-fetch" in (stitch / "SKILL.md").read_text()
    assert "atlas-fetch" in (stitch / "references" / "workflow.md").read_text()


HARVARD = [(doc, args) for doc in DOCS for args in doc_commands(doc)
           if args[0] == "list" and "mps.lib.harvard.edu" in args[1]]


@pytest.mark.network
@pytest.mark.parametrize("doc, args", HARVARD, ids=lambda v: v.name if hasattr(v, "name") else v[1][-40:])
def test_documented_harvard_commands_run(tmp_path, doc, args):  # noqa: ARG001 (doc names the case)
    code, out = run_fetch(tmp_path, *args, "--delay", "0.2", "--backoff", "2")
    assert code == 0, out
    assert "missing:" not in out, out
    with (tmp_path / "pages.csv").open(newline="") as f:
        rows = list(csv.DictReader(f))
    assert rows and all(int(r["width"]) > 1000 for r in rows)
    if "--plate-offset" in args:
        assert [r["plate"] for r in rows if r["plate"]] == [str(n) for n in range(1, 17)], out
