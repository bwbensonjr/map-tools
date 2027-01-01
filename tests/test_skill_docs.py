"""SKILL.md and its references (spec: agent-skill)."""

import re

import pytest

from conftest import ROOT, SKILL_DIR, ast

SKILL = SKILL_DIR / "SKILL.md"
DOCS = [SKILL, *sorted((SKILL_DIR / "references").glob("*.md"))]
PREFIX = 'uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py"'


def frontmatter():
    text = SKILL.read_text()
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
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
    assert fm["name"] == "atlas-stitch"
    d = fm["description"].lower()
    assert "atlas" in d and "plates" in d and "mosaic" in d
    assert "not for georeferencing" in d and "single" in d
    assert len(fm["description"]) <= 1024
    assert fm["allowed-tools"] == f"Bash({PREFIX} *)"


def test_skill_is_short():
    assert len(SKILL.read_text().splitlines()) <= 150


def test_linked_references_exist():
    for doc in DOCS:
        for target in re.findall(r"\]\(([^)#]+\.md)\)", doc.read_text()):
            assert (doc.parent / target).exists(), (doc.name, target)
    linked = set(re.findall(r"\]\((references/[^)]+)\)", SKILL.read_text()))
    assert linked == {"references/workflow.md", "references/config.md",
                      "references/seam-inspection.md", "references/pitfalls.md"}


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: p.name)
def test_script_named_only_through_skill_dir(doc):
    text = doc.read_text()
    assert str(ROOT) not in text
    assert not re.search(r"(~|/Users/|/home/)\S*atlas_stitch", text)
    assert "plugins/map-tools" not in text
    for line in text.splitlines():
        if "atlas_stitch.py" in line and not line.startswith("allowed-tools:"):
            assert PREFIX in line, line
            cmd = line.split(PREFIX, 1)[1].split()
            assert cmd and cmd[0] in {*ast.COMMANDS, "--help"}, line


def test_workflow_steps_in_order():
    text = SKILL.read_text()
    steps = re.findall(r"^\d\. \*\*([^*]+)\*\*", text, re.M)
    assert [s.split()[0].lower().strip(".") for s in steps] == [
        "set", "record", "seed", "validate", "solve", "render", "inspect", "final"]


def test_pitfalls_recorded():
    brief = SKILL.read_text().lower()
    full = (SKILL_DIR / "references" / "pitfalls.md").read_text().lower()
    for text in (brief, full):
        assert "automatic image registration" in text and "ecc" in text
        assert "hydrant" in text and "intersection" in text
        assert "lettering" in text
        assert "seam-composite" in text and "residual" in text


def test_helper_commands_documented():
    skill = SKILL.read_text()
    workflow = (SKILL_DIR / "references" / "workflow.md").read_text()
    for cmd in ("overview", "scan-panels", "seams", "where", "pick --scan", "--no-recolour"):
        assert cmd in skill, cmd
    for cmd in ("overview", "scan-panels", "seams", "pick", "--scan"):
        assert cmd in workflow, cmd
    assert "instead of writing your own scripts" in skill


def test_parallel_seam_checks_documented():
    workflow = (SKILL_DIR / "references" / "workflow.md").read_text()
    m = re.search(r"^## Large atlases: parallel seam checks\n(.*?)^## ", workflow, re.S | re.M)
    assert m, "workflow.md needs the parallel seam checks section"
    assert " fork " in m.group(1) and " merge " in m.group(1)
    assert "Large atlases" in SKILL.read_text()
