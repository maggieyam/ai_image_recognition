import json

import pytest

import design_check
from design_check import MARKER, check_approved, check_one_design, code_designs


def issue(number, title, *labels):
    return {"number": number, "title": title, "labels": {"nodes": [{"name": name} for name in labels]}}


def test_only_code_design_issues_are_kept():
    closed = [issue(8, "[Project] Robot conversation"), issue(12, "[Feature Design] Voice"),
              issue(30, "[UX Design] Voice", "approved"), issue(34, "[Code Design] Voice", "approved")]
    assert code_designs(closed) == [{"number": 34, "labels": ["approved"]}]


def test_one_design_passes():
    assert check_one_design([{"number": 34, "labels": []}]) is None


@pytest.mark.parametrize("count", [0, 2])
def test_no_design_or_several_fail_with_the_count(count):
    designs = [{"number": n, "labels": ["approved"]} for n in range(count)]
    assert check_one_design(designs) == f"it must close exactly one `[Code Design]` issue, and it closes {count}."


@pytest.mark.parametrize("labels", [["approved"], ["pending review", "approved"]])
def test_approved_design_passes(labels):
    assert check_approved([{"number": 34, "labels": labels}]) is None


@pytest.mark.parametrize("labels", [[], ["pending review"]])
def test_design_without_approved_label_fails(labels):
    assert check_approved([{"number": 34, "labels": labels}]) == "code design #34 doesn't have the `approved` label."


# The steps, with GitHub replaced by a fake that records what was written.

@pytest.fixture
def github(monkeypatch, tmp_path):
    env, output = tmp_path / "env", tmp_path / "output"
    monkeypatch.setenv("GITHUB_ENV", str(env))
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    writes = []
    monkeypatch.setattr(design_check, "post_comment", lambda repo, pr, body: writes.append(("post", pr, body)))
    monkeypatch.setattr(design_check, "edit_comment", lambda repo, id, body: writes.append(("edit", id, body)))
    monkeypatch.setattr(design_check, "delete_comment", lambda repo, id: writes.append(("delete", id)))

    class GitHub:
        def __init__(self):
            self.writes = writes

        def saved(self, file):
            path = env if file == "env" else output
            return path.read_text().splitlines() if path.exists() else []

    return GitHub()


def test_get_saves_the_code_designs_and_earlier_warning(github, monkeypatch):
    monkeypatch.setattr(design_check, "closed_issues",
                        lambda repo, pr: [issue(12, "[Feature Design] Voice"), issue(34, "[Code Design] Voice", "approved")])
    monkeypatch.setattr(design_check, "earlier_warning", lambda repo, pr: "777")
    design_check.get("owner/repo", "7")
    assert github.saved("env") == ['DESIGNS=[{"number": 34, "labels": ["approved"]}]', "WARNING=777"]
    assert github.saved("output") == ["design=34"]


def test_failed_check_saves_its_reason_and_fails(github, monkeypatch):
    monkeypatch.setenv("DESIGNS", json.dumps([{"number": 34, "labels": ["pending review"]}]))
    with pytest.raises(SystemExit) as exit:
        design_check.STEPS["approved"]("owner/repo", "7")
    assert exit.value.code == 1
    assert github.saved("env") == ["REASON=code design #34 doesn't have the `approved` label."]


def test_passed_check_saves_nothing(github, monkeypatch):
    monkeypatch.setenv("DESIGNS", json.dumps([{"number": 34, "labels": ["approved"]}]))
    design_check.STEPS["approved"]("owner/repo", "7")
    assert github.saved("env") == []


def test_first_failure_posts_a_warning(github, monkeypatch):
    monkeypatch.setenv("WARNING", "")
    monkeypatch.setenv("REASON", "code design #34 doesn't have the `approved` label.")
    design_check.post_warning("owner/repo", "7")
    assert github.writes == [("post", "7", f"{MARKER}\n⚠️ **Claude didn't review this PR:** "
                                           "code design #34 doesn't have the `approved` label. A person has to review it.")]


def test_later_failure_edits_the_earlier_warning(github, monkeypatch):
    monkeypatch.setenv("WARNING", "777")
    monkeypatch.setenv("REASON", "it must close exactly one `[Code Design]` issue, and it closes 0.")
    design_check.post_warning("owner/repo", "7")
    [(action, id, body)] = github.writes
    assert (action, id) == ("edit", "777")
    assert "and it closes 0." in body


@pytest.mark.parametrize("warning, writes", [("777", [("delete", "777")]), ("", [])])
def test_pass_removes_the_earlier_warning(github, monkeypatch, warning, writes):
    monkeypatch.setenv("WARNING", warning)
    design_check.remove_warning("owner/repo", "7")
    assert github.writes == writes
