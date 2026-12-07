import json

import pytest

import design_check
from design_check import MARKER, WORKFLOW, check_approved, check_linked, check_workflow, check_one_issue, check_one_label, issues_of_kind, pr_kind


def issue(number, type, *labels):
    return {"number": number, "issueType": type and {"name": type},
            "labels": {"nodes": [{"name": name} for name in labels]}}


@pytest.mark.parametrize("labels, kind", [
    (["enhancement"], "enhancement"), (["bugfix", "documentation"], "bugfix"), (["automations"], "automations"),
    ([], ""), (["bug"], ""), (["bugfix", "enhancement"], ""), (["bugfix", "automations"], ""),
])
def test_kind_comes_from_exactly_one_kind_label(labels, kind):
    assert pr_kind(labels) == kind


CLOSED = [issue(25, None, "approved", "test"), issue(34, "Feature", "approved"),
          issue(27, "Bug", "bug"), issue(29, "Task", "automations")]


@pytest.mark.parametrize("kind, number, labels", [
    ("enhancement", 34, ["approved"]), ("bugfix", 27, ["bug"]), ("automations", 29, ["automations"]),
])
def test_keeps_only_issues_of_the_kinds_type(kind, number, labels):
    assert issues_of_kind(kind, CLOSED) == [{"number": number, "labels": labels}]


def test_no_kind_keeps_nothing():
    assert issues_of_kind("", CLOSED) == []


def test_no_linked_issue_fails():
    assert check_linked(0) == "it has no linked issue."


@pytest.mark.parametrize("linked", [1, 3])
def test_one_or_more_linked_issues_pass(linked):
    assert check_linked(linked) is None


def test_no_kind_fails():
    assert check_one_label("", []) == ("it needs exactly one of the `bugfix`, `enhancement` and `automations` labels, "
                                      "so Claude knows how to review it.")


@pytest.mark.parametrize("kind", ["enhancement", "bugfix", "automations"])
def test_one_issue_passes(kind):
    assert check_one_label(kind, []) is None
    assert check_one_issue(kind, [{"number": 34, "labels": []}]) is None


@pytest.mark.parametrize("kind, name", [("enhancement", "Feature issue"), ("bugfix", "Bug issue"),
                                        ("automations", "Task issue")])
@pytest.mark.parametrize("count", [0, 2])
def test_no_issue_or_several_fail_with_the_count(kind, name, count):
    issues = [{"number": n, "labels": ["approved"]} for n in range(count)]
    assert check_one_issue(kind, issues) == f"it has no design: it must link exactly one {name}, and it links {count}."


@pytest.mark.parametrize("kind", ["enhancement", "bugfix", "automations"])
@pytest.mark.parametrize("labels", [["approved"], ["pending review", "approved"]])
def test_approved_issue_passes(kind, labels):
    assert check_approved(kind, [{"number": 34, "labels": labels}]) is None


@pytest.mark.parametrize("kind, name", [("enhancement", "Feature issue"), ("bugfix", "Bug issue"),
                                        ("automations", "Task issue")])
@pytest.mark.parametrize("labels", [[], ["pending review"]])
def test_issue_without_approved_label_fails(kind, name, labels):
    assert check_approved(kind, [{"number": 34, "labels": labels}]) == f"its design, {name} #34, isn't `approved`."


def test_changing_the_review_workflow_fails():
    assert check_workflow(True) == ("it changes the review workflow (`.github/workflows/claude-review.yml`), "
                                    "which Claude's action never reviews.")


def test_not_changing_the_review_workflow_passes():
    assert check_workflow(False) is None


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


@pytest.mark.parametrize("label, argument, issues", [
    ("enhancement", "design=34", '[{"number": 34, "labels": ["approved"]}]'),
    ("bugfix", "bug=27", '[{"number": 27, "labels": ["bug", "approved"]}]'),
    ("automations", "automation=29", '[{"number": 29, "labels": ["automations", "approved"]}]'),
])
def test_get_saves_the_kind_its_issue_and_earlier_warning(github, monkeypatch, label, argument, issues):
    closed = [issue(25, None, "approved", "test"), issue(34, "Feature", "approved"),
              issue(27, "Bug", "bug", "approved"), issue(29, "Task", "automations", "approved")]
    monkeypatch.setattr(design_check, "pull_request", lambda repo, pr: ([label, "documentation"], closed))
    monkeypatch.setattr(design_check, "changed_files", lambda repo, pr: ["app.py"])
    monkeypatch.setattr(design_check, "earlier_warning", lambda repo, pr: "777")
    design_check.get("owner/repo", "7")
    assert github.saved("env") == ["LINKED=4", f"KIND={label}", f"ISSUES={issues}", "WORKFLOW_CHANGED=false",
                                   "WARNING=777"]
    assert github.saved("output") == [f"argument={argument}"]


def test_get_without_a_kind_label_saves_no_issue(github, monkeypatch):
    monkeypatch.setattr(design_check, "pull_request",
                        lambda repo, pr: (["documentation"], [issue(34, "Feature", "approved")]))
    monkeypatch.setattr(design_check, "changed_files", lambda repo, pr: ["app.py", WORKFLOW])
    monkeypatch.setattr(design_check, "earlier_warning", lambda repo, pr: "")
    design_check.get("owner/repo", "7")
    assert github.saved("env") == ["LINKED=1", "KIND=", "ISSUES=[]", "WORKFLOW_CHANGED=true", "WARNING="]
    assert github.saved("output") == []


def test_failed_check_saves_its_reason_and_fails(github, monkeypatch):
    monkeypatch.setenv("KIND", "bugfix")
    monkeypatch.setenv("ISSUES", json.dumps([{"number": 27, "labels": ["bug", "pending review"]}]))
    with pytest.raises(SystemExit) as exit:
        design_check.STEPS["approved"]("owner/repo", "7")
    assert exit.value.code == 1
    assert github.saved("env") == ["REASON=its design, Bug issue #27, isn't `approved`."]


def test_no_linked_issue_fails_its_step(github, monkeypatch):
    monkeypatch.setenv("LINKED", "0")
    with pytest.raises(SystemExit):
        design_check.STEPS["linked"]("owner/repo", "7")
    assert github.saved("env") == ["REASON=it has no linked issue."]


def test_changed_workflow_fails_its_step(github, monkeypatch):
    monkeypatch.setenv("WORKFLOW_CHANGED", "true")
    with pytest.raises(SystemExit):
        design_check.STEPS["workflow"]("owner/repo", "7")
    assert github.saved("env") == [f"REASON={check_workflow(True)}"]


def test_unchanged_workflow_passes_its_step(github, monkeypatch):
    monkeypatch.setenv("WORKFLOW_CHANGED", "false")
    design_check.STEPS["workflow"]("owner/repo", "7")
    assert github.saved("env") == []


def test_changed_files_reads_every_page(monkeypatch):
    pages = [[{"filename": "app.py"}], [{"filename": WORKFLOW}]]
    monkeypatch.setattr(design_check, "gh", lambda *args: json.dumps(pages))
    assert design_check.changed_files("owner/repo", "7") == ["app.py", WORKFLOW]


def test_missing_label_fails_its_step(github, monkeypatch):
    monkeypatch.setenv("KIND", "")
    monkeypatch.setenv("ISSUES", "[]")
    with pytest.raises(SystemExit):
        design_check.STEPS["one-label"]("owner/repo", "7")
    assert github.saved("env") == ["REASON=it needs exactly one of the `bugfix`, `enhancement` and `automations` labels, so Claude knows how to review it."]


def test_passed_check_saves_nothing(github, monkeypatch):
    monkeypatch.setenv("KIND", "enhancement")
    monkeypatch.setenv("ISSUES", json.dumps([{"number": 34, "labels": ["approved"]}]))
    design_check.STEPS["approved"]("owner/repo", "7")
    assert github.saved("env") == []


def test_first_failure_posts_a_warning(github, monkeypatch):
    monkeypatch.setenv("WARNING", "")
    monkeypatch.setenv("REASON", "it has no linked issue.")
    design_check.post_warning("owner/repo", "7")
    assert github.writes == [("post", "7", f"{MARKER}\n⚠️ **Claude can't review this PR:** "
                                           "it has no linked issue. It needs a human review.")]


def test_later_failure_edits_the_earlier_warning(github, monkeypatch):
    monkeypatch.setenv("WARNING", "777")
    monkeypatch.setenv("REASON", "its design, Bug issue #27, isn't `approved`.")
    design_check.post_warning("owner/repo", "7")
    assert github.writes == [("edit", "777", f"{MARKER}\n⚠️ **Claude can't review this PR:** "
                                             "its design, Bug issue #27, isn't `approved`. It needs a human review.")]


@pytest.mark.parametrize("warning, writes", [("777", [("delete", "777")]), ("", [])])
def test_pass_removes_the_earlier_warning(github, monkeypatch, warning, writes):
    monkeypatch.setenv("WARNING", warning)
    design_check.remove_warning("owner/repo", "7")
    assert github.writes == writes


def test_earlier_warning_is_only_the_bots_marked_comment(monkeypatch):
    pages = [[{"id": 1, "user": {"login": "someone"}, "body": f"{MARKER} copied"},
              {"id": 2, "user": {"login": "github-actions[bot]"}, "body": "another bot comment"}],
             [{"id": 3, "user": {"login": "github-actions[bot]"}, "body": f"{MARKER}\n⚠️ old warning"}]]
    monkeypatch.setattr(design_check, "gh", lambda *args: json.dumps(pages))
    assert design_check.earlier_warning("owner/repo", "7") == "3"


def test_no_earlier_warning(monkeypatch):
    monkeypatch.setattr(design_check, "gh", lambda *args: json.dumps([[{"id": 1, "user": {"login": "someone"}, "body": "hi"}]]))
    assert design_check.earlier_warning("owner/repo", "7") == ""
