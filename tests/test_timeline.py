"""Timeline entries from bottomuplabs.ai: picked by tag, shown as date, title and link.

The fixtures under tests/fixtures/timeline are invented entries in the site's
`{ entries: [...] }` shape; none is real.
"""
from pathlib import Path
import json
import shutil
import subprocess

import pytest

import build as build_mod
from tests.conftest import write_profile
from tunable.loader import ContentError, load_content, load_profile
from tunable.model import TimelineItem, TimelineSpec
from tunable.render import fmt_date
from tunable.timeline import load_timeline, pick_timeline

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "timeline"
PUBLIC = FIXTURES / "public.json"
PRIVATE = FIXTURES / "private.json"
PROFILES = sorted(p.stem for p in (ROOT / "profiles").glob("*.yaml"))

TIMELINE_PROFILE = """
    name: {name}
    summary: commercial
    clearance_line: false
    email: me@example.com
    sections: [experience, record]
    timeline: {{tags: [{tags}], cap: {cap}}}
"""


def _root(tmp_root: Path) -> Path:
    """A buildable root: the minimal content plus the real config and template."""
    shutil.copytree(ROOT / "templates", tmp_root / "templates")
    shutil.copyfile(ROOT / "resume.yaml", tmp_root / "resume.yaml")
    return tmp_root


def _timeline_profile(root: Path, name: str = "p", tags: str = "research", cap: int = 2) -> str:
    write_profile(root, name, TIMELINE_PROFILE.format(name=name, tags=tags, cap=cap))
    return name


# --- profiles without a timeline -------------------------------------------------


@pytest.mark.parametrize("name", PROFILES)
def test_profile_without_timeline_renders_as_before(tmp_path: Path, name):
    plain = build_mod.build(name, root=ROOT, out_dir=tmp_path / "plain", pdf=False).read_text()
    fed = build_mod.build(name, root=ROOT, out_dir=tmp_path / "fed", pdf=False,
                          timeline_paths=[PUBLIC]).read_text()
    assert fed == plain
    assert r"\section{Record}" not in plain


def test_no_existing_profile_turns_the_section_on():
    content = load_content(ROOT / "content")
    for name in PROFILES:
        profile = load_profile(ROOT / "profiles" / f"{name}.yaml", content)
        assert profile.timeline is None
        assert "record" not in profile.sections


# --- loading ------------------------------------------------------------------------


def test_load_timeline_reads_date_title_link_and_tags():
    items = load_timeline([PUBLIC], allow_private=False)
    assert [i.id for i in items] == ["fixture-old-course", "fixture-infra-tool",
                                     "fixture-sprint-a", "fixture-sprint-b"]
    old, _, a, b = items
    assert old.date == "2019" and old.href is None
    assert a.date == "2026-05" and a.href == "https://example.com/sprint-a"
    assert a.title == "Fixture sprint A & friends"
    assert a.tags == ("ai-safety", "research")
    assert b.date == "2026-11"


def test_private_entries_refused_without_private():
    with pytest.raises(ContentError, match="fixture-private-note.*private.*--private"):
        load_timeline([PUBLIC, PRIVATE], allow_private=False)


def test_private_entries_allowed_with_private():
    items = load_timeline([PUBLIC, PRIVATE], allow_private=True)
    assert "fixture-private-note" in [i.id for i in items]


def test_duplicate_ids_across_files_refused(tmp_path: Path):
    copy = tmp_path / "again.json"
    copy.write_text(PUBLIC.read_text())
    with pytest.raises(ContentError, match="duplicate timeline id 'fixture-old-course'"):
        load_timeline([PUBLIC, copy], allow_private=False)


@pytest.mark.parametrize("entry, message", [
    ({"id": "x", "date": {"year": 2020}, "title": "T", "tags": ["nope"]}, "unknown tag 'nope'"),
    ({"id": "x", "date": {"month": 3}, "title": "T", "tags": ["infra"]}, "date"),
    ({"id": "x", "date": {"year": 2020, "month": 13}, "title": "T", "tags": ["infra"]}, "date"),
    ({"id": "x", "date": {"year": 2020}, "title": "", "tags": ["infra"]}, "title"),
    ({"id": "x", "date": {"year": 2020}, "title": "T", "tags": ["infra"], "href": "http://example.com"}, "href"),
    ({"id": "x", "date": {"year": 2020}, "title": "T", "tags": ["infra"], "href": "https://a.b/{x}"}, "href"),
])
def test_malformed_entries_refused(tmp_path: Path, entry, message):
    path = tmp_path / "bad.json"
    path.write_text(json.dumps({"entries": [entry]}))
    with pytest.raises(ContentError, match=message):
        load_timeline([path], allow_private=False)


def test_missing_timeline_file_is_a_content_error(tmp_path: Path):
    with pytest.raises(ContentError, match="nowhere.json"):
        load_timeline([tmp_path / "nowhere.json"], allow_private=False)


# --- picking ------------------------------------------------------------------------


def test_profile_with_timeline_picks_by_tag_newest_first_capped():
    items = load_timeline([PUBLIC], allow_private=False)
    picked = pick_timeline(items, TimelineSpec(tags=("research", "infra"), cap=2))
    assert [i.id for i in picked] == ["fixture-sprint-b", "fixture-sprint-a"]
    picked = pick_timeline(items, TimelineSpec(tags=("research", "infra"), cap=5))
    assert [i.id for i in picked] == ["fixture-sprint-b", "fixture-sprint-a", "fixture-infra-tool"]


def test_pick_orders_by_day_within_a_month():
    def item(i, day):
        return TimelineItem(id=i, date="2026-05", title=i, href=None, tags=("research",), sort_key=(2026, 5, day))
    picked = pick_timeline([item("early", 1), item("late", 20)], TimelineSpec(tags=("research",), cap=2))
    assert [i.id for i in picked] == ["late", "early"]


def test_profile_with_timeline_renders_record_section(tmp_root: Path, tmp_path: Path):
    root = _root(tmp_root)
    name = _timeline_profile(root, tags="research", cap=2)
    tex = build_mod.build(name, root=root, out_dir=tmp_path / "out", pdf=False,
                          timeline_paths=[PUBLIC]).read_text()
    assert r"\section{Record}" in tex
    b = tex.index("Fixture sprint B")
    a = tex.index(r"\href{https://example.com/sprint-a}{Fixture sprint A \& friends}")
    assert b < a
    assert "Nov. 2026" in tex and "May 2026" in tex
    assert "Fixture infra tool" not in tex and "Fixture course" not in tex
    # the section sits where the profile's `sections` put it
    assert tex.index(r"\section{Experience}") < tex.index(r"\section{Record}")


def test_year_only_entry_renders_its_year(tmp_root: Path, tmp_path: Path):
    root = _root(tmp_root)
    name = _timeline_profile(root, tags="learning", cap=3)
    tex = build_mod.build(name, root=root, out_dir=tmp_path / "out", pdf=False,
                          timeline_paths=[PUBLIC]).read_text()
    assert r"\resumeListicleItem{2019}{Fixture course, year only}" in tex


def test_fmt_date_accepts_year_only():
    assert fmt_date("2019") == "2019"
    assert fmt_date("2024-05") == "May 2024"


def test_descriptions_never_reach_the_tex(tmp_root: Path, tmp_path: Path):
    root = _root(tmp_root)
    name = _timeline_profile(root, tags="ai-safety, research, infra, learning, day-job", cap=10)
    tex = build_mod.build(name, root=root, private=True, pdf=False,
                          timeline_paths=[PUBLIC, PRIVATE]).read_text()
    assert "Fixture private entry" in tex  # every entry was picked
    assert "DESCRIPTION" not in tex
    assert "Claude" not in tex and "fixture-" not in tex


# --- profile validation -------------------------------------------------------------


def test_timeline_tags_are_the_sites_tags_not_the_resumes(tmp_root: Path):
    content = load_content(tmp_root / "content")
    path = write_profile(tmp_root, "p", TIMELINE_PROFILE.format(name="p", tags="backend", cap=2))
    with pytest.raises(ContentError, match="unknown timeline tag 'backend'"):
        load_profile(path, content)


@pytest.mark.parametrize("cap", ["0", "-1", "many"])
def test_timeline_cap_must_be_positive(tmp_root: Path, cap):
    content = load_content(tmp_root / "content")
    path = write_profile(tmp_root, "p", TIMELINE_PROFILE.format(name="p", tags="research", cap=cap))
    with pytest.raises(ContentError, match="timeline.cap"):
        load_profile(path, content)


def test_record_section_needs_timeline_and_back(tmp_root: Path):
    content = load_content(tmp_root / "content")
    no_spec = write_profile(tmp_root, "a", """
        name: a
        summary: commercial
        clearance_line: false
        email: auto
        sections: [experience, record]
    """)
    with pytest.raises(ContentError, match="'record' section needs a timeline"):
        load_profile(no_spec, content)
    no_section = write_profile(tmp_root, "b", """
        name: b
        summary: commercial
        clearance_line: false
        email: auto
        sections: [experience]
        timeline: {tags: [research], cap: 2}
    """)
    with pytest.raises(ContentError, match="timeline needs 'record' in sections"):
        load_profile(no_section, content)


# --- the command line ---------------------------------------------------------------


def test_profile_asking_for_timeline_without_flag_fails_naming_it(tmp_root: Path, capsys):
    root = _root(tmp_root)
    name = _timeline_profile(root)
    assert build_mod.main(["--profile", name, "--no-pdf", "--root", str(root),
                           "--out", str(root / "out")]) == 1
    assert "--timeline" in capsys.readouterr().err
    assert not (root / "out").exists()


def test_cli_refuses_private_entries_without_private(tmp_root: Path, capsys):
    root = _root(tmp_root)
    name = _timeline_profile(root, tags="ai-safety", cap=3)
    code = build_mod.main(["--profile", name, "--no-pdf", "--root", str(root),
                           "--timeline", str(PUBLIC), "--timeline", str(PRIVATE)])
    assert code == 1
    assert "--private" in capsys.readouterr().err
    assert not (root / "dist").exists()


def test_private_writes_only_under_build_private_never_dist(tmp_root: Path):
    root = _root(tmp_root)
    name = _timeline_profile(root, tags="ai-safety", cap=3)
    code = build_mod.main(["--profile", name, "--no-pdf", "--root", str(root), "--private",
                           "--timeline", str(PUBLIC), "--timeline", str(PRIVATE)])
    assert code == 0
    assert not (root / "dist").exists()
    written = [p for p in root.rglob("*") if p.is_file() and p.suffix == ".tex"]
    assert written == [root / "build" / "private" / f"resume-{name}.tex"]
    assert "Fixture private entry" in written[0].read_text()


@pytest.mark.parametrize("extra", [["--all"], ["--profile", "p", "--out", "elsewhere"]])
def test_private_refuses_all_and_out(tmp_root: Path, capsys, extra):
    root = _root(tmp_root)
    _timeline_profile(root)
    argv = [a if a != "elsewhere" else str(root / "elsewhere") for a in extra]
    code = build_mod.main([*argv, "--private", "--no-pdf", "--root", str(root),
                           "--timeline", str(PRIVATE)])
    assert code == 1
    assert "--private" in capsys.readouterr().err
    assert not (root / "dist").exists() and not (root / "elsewhere").exists()


def test_build_private_is_git_ignored():
    r = subprocess.run(["git", "check-ignore", "-q", "build/private/resume-x.tex"], cwd=ROOT)
    if r.returncode == 128:
        pytest.skip("not a git checkout")
    assert r.returncode == 0
