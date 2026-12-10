from pathlib import Path

import pytest

from jobsys import collect, profile
from jobsys.cli import main

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "samples" / "data"


def ev(id, type, verified=True, **kw):
    return {"id": id, "type": type, "source": "test", "verified": verified, **kw}


def sk(name, proposed, refs, **kw):
    return {"name": name, "proposed_level": proposed, "evidence": refs, **kw}


def run(skills, evidence, cfg):
    out, problems = profile.validate(skills, evidence, cfg)
    return {s["name"]: s for s in out}, problems


# ---- caps ----

def test_certificate_alone_capped_at_1(cfg):
    s, _ = run([sk("Docker", 3, ["E1"])], [ev("E1", "certificate")], cfg)
    assert s["Docker"]["level"] == 1 and "capped" in s["Docker"]


def test_fork_and_tutorial_do_not_count(cfg):
    s, _ = run([sk("Go", 2, ["E1", "E2"])], [ev("E1", "fork", own_work=False), ev("E2", "tutorial")], cfg)
    assert s["Go"]["level"] == 0 and s["Go"]["ceiling"] == 0


def test_one_project_is_2_two_projects_is_3(cfg):
    s, _ = run([sk("Python", 3, ["E1"]), sk("SQL", 3, ["E1", "E2"])],
               [ev("E1", "own_project"), ev("E2", "hackathon")], cfg)
    assert s["Python"]["level"] == 2 and s["SQL"]["level"] == 3


def test_internship_is_3_and_4_needs_production_and_metric(cfg):
    evid = [ev("E1", "internship"), ev("E2", "job", production=True, metrics=[]),
            ev("E3", "job", production=True, metrics=["cut p95 latency 40%"])]
    s, _ = run([sk("A", 4, ["E1"]), sk("B", 4, ["E2"]), sk("C", 4, ["E3"])], evid, cfg)
    assert (s["A"]["level"], s["B"]["level"], s["C"]["level"]) == (3, 3, 4)


def test_dsa_thresholds(cfg):
    evid = [ev("E1", "dsa_platform", stats={"platform": "leetcode", "solved": 120}),
            ev("E2", "dsa_platform", stats={"platform": "codeforces", "solved": 50, "max_rating": 1450}),
            ev("E3", "dsa_platform", stats={"platform": "codeforces", "solved": 900, "max_rating": 1950})]
    s, _ = run([sk("DSA", 4, ["E1"]), sk("Data Structures and Algorithms", 4, ["E2"]), sk("Competitive Programming", 4, ["E3"])],
               evid, cfg)
    assert s["DSA"]["level"] == 2  # synonym of Data Structures and Algorithms
    assert s["Data Structures and Algorithms"]["level"] == 3
    assert s["Competitive Programming"]["level"] == 4


def test_dsa_platform_gives_language_at_most_1(cfg):
    s, _ = run([sk("C++", 3, ["E1"])], [ev("E1", "dsa_platform", stats={"platform": "leetcode", "solved": 500})], cfg)
    assert s["C++"]["level"] == 1


# ---- confidence & checks ----

def test_confidence_levels(cfg):
    evid = [ev("E1", "own_project"), ev("E2", "own_project"), ev("E3", "own_project", verified=False)]
    s, _ = run([sk("Hi", 3, ["E1", "E2"]), sk("Mid", 2, ["E1"]), sk("Low", 2, ["E3"])], evid, cfg)
    assert s["Hi"]["confidence"] == "high" and not s["Hi"]["needs_check"]
    assert s["Mid"]["confidence"] == "medium" and not s["Mid"]["needs_check"]
    assert s["Low"]["confidence"] == "low" and s["Low"]["needs_check"]


def test_level_3_with_one_verified_item_needs_check(cfg):
    s, _ = run([sk("Python", 3, ["E1"])], [ev("E1", "internship")], cfg)
    assert s["Python"]["confidence"] == "medium" and s["Python"]["needs_check"]


def test_check_pass_and_fail(cfg):
    evid = [ev("E1", "own_project", verified=False)]
    s, _ = run([sk("A", 2, ["E1"], check={"result": "pass"}), sk("B", 2, ["E1"], check={"result": "fail"})], evid, cfg)
    assert s["A"]["confidence"] == "medium" and not s["A"]["needs_check"] and s["A"]["level"] == 2
    assert s["B"]["level"] == 0 and s["B"]["confidence"] == "low"


def test_user_override_down_ok_up_capped(cfg):
    evid = [ev("E1", "own_project")]
    s, _ = run([sk("A", 2, ["E1"], user_override={"level": 1}), sk("B", 2, ["E1"], user_override={"level": 4})], evid, cfg)
    assert s["A"]["level"] == 1
    assert s["B"]["level"] == 2 and "capped" in s["B"]


def test_problems_reported(cfg):
    _, problems = run([sk("A", 2, ["E9"])], [{"id": "E1", "type": "magic"}], cfg)
    assert any("E9" in p for p in problems) and any("unknown evidence type" in p for p in problems)
    assert any("no source" in p for p in problems)


def test_sample_profile_is_consistent(cfg):
    evidence, skills = profile.load(SAMPLE)
    out, problems = profile.validate(skills, evidence, cfg)
    assert problems == []
    stored = {s["name"]: s["level"] for s in skills}
    assert {s["name"]: s["level"] for s in out} == stored


# ---- collectors (no network) ----

def test_summarize_repo_kinds():
    assert collect.summarize_repo({"name": "x", "fork": True}, None)["kind"] == "fork"
    assert collect.summarize_repo({"name": "react-tutorial-todo"}, None)["kind"] == "possible_tutorial"
    r = collect.summarize_repo({"name": "expense-tracker", "description": "My app"}, {"Python": 300, "HTML": 100})
    assert r["kind"] == "own" and r["languages_pct"] == {"Python": 75.0, "HTML": 25.0}


def test_summarize_codeforces():
    subs = [{"verdict": "OK", "problem": {"contestId": 1, "index": "A", "tags": ["math", "*special"], "rating": 800}},
            {"verdict": "OK", "problem": {"contestId": 1, "index": "A", "tags": ["math"], "rating": 800}},
            {"verdict": "WRONG_ANSWER", "problem": {"contestId": 2, "index": "B", "tags": ["dp"]}},
            {"verdict": "OK", "problem": {"contestId": 3, "index": "C", "tags": ["dp", "graphs"], "rating": 1400}}]
    out = collect.summarize_codeforces({"handle": "h", "rating": 1200, "maxRating": 1300}, [{}, {}], subs)
    assert out["solved"] == 2 and out["contests"] == 2
    assert out["top_tags"] == {"math": 1, "dp": 1, "graphs": 1}
    assert out["solved_by_difficulty"] == {800: 1, 1400: 1}


def test_bad_handles_rejected():
    with pytest.raises(ValueError):
        collect.github_profile("../etc")
    with pytest.raises(ValueError):
        collect.codeforces_profile("a&b=c")


def _minimal_pdf(text: str) -> bytes:
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)


def test_extract_cv_pdf_and_docx(tmp_path):
    pdf = tmp_path / "cv.pdf"
    pdf.write_bytes(_minimal_pdf("Sample Candidate Python Django SQL internship at ExampleCorp 2025 projects"))
    r = collect.extract_cv(pdf)
    assert r["has_text_layer"] and "Django" in r["text"] and r["pages"] == 1

    import docx
    d = docx.Document()
    d.add_paragraph("Sample Candidate")
    t = d.add_table(rows=1, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text = "Skills", "Python, SQL"
    d.save(tmp_path / "cv.docx")
    r = collect.extract_cv(tmp_path / "cv.docx")
    assert "Sample Candidate" in r["text"] and "Python, SQL" in r["text"]

    with pytest.raises(ValueError):
        collect.extract_cv(tmp_path / "cv.txt")


def test_cli_profile_show_on_sample(capsys):
    assert main(["--data", str(SAMPLE), "profile", "show"]) == 0
    out = capsys.readouterr().out
    assert "Docker" in out and "Capped" in out and "TypeScript" in out
