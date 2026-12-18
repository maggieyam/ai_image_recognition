import json

import pytest

import check_steps
import link_issue_check
from link_issue_check import MARKER, check_approved, check_linked, check_one_issue, check_one_label, issues_of_kind, pr_kind


def issue(number, type, *labels):
    return {"number": number, "issueType": type and {"name": type},
            "labels": {"nodes": [{"name": name} for name in labels]}}


@pytest.mark.parametrize("labels, kind", [
    (["enhancement"], "enhancement"), (["bugfix", "documentation"], "bugfix"), (["automations"], "automations"), (["refactor"], "refactor"),
    (["test"], "test"),
    ([], ""), (["bug"], ""), (["bugfix", "enhancement"], ""), (["bugfix", "automations"], ""), (["automations", "refactor"], ""),
    (["refactor", "test"], ""),
])
def test_kind_comes_from_exactly_one_kind_label(labels, kind):
    assert pr_kind(labels) == kind


CLOSED = [issue(25, None, "approved", "test"), issue(34, "Feature", "approved"),
          issue(27, "Bug", "bug"), issue(29, "Task", "automations"), issue(46, "Task", "refactor"),
          issue(54, "Task", "approved", "test")]


@pytest.mark.parametrize("kind, number, labels", [
    ("enhancement", 34, ["approved"]), ("bugfix", 27, ["bug"]), ("automations", 29, ["automations"]),
    ("refactor", 46, ["refactor"]), ("test", 54, ["approved", "test"]),
])
def test_keeps_only_issues_of_the_kinds_type_and_label(kind, number, labels):
    assert issues_of_kind(kind, CLOSED) == [{"number": number, "labels": labels}]


@pytest.mark.parametrize("kind", ["automations", "refactor", "test"])
def test_task_issue_without_the_kinds_label_is_skipped(kind):
    assert issues_of_kind(kind, [issue(48, "Task", "approved")]) == []


def test_no_kind_keeps_nothing():
    assert issues_of_kind("", CLOSED) == []


def test_no_linked_issue_fails():
    assert check_linked(0) == "it has no linked issue."


@pytest.mark.parametrize("linked", [1, 3])
def test_one_or_more_linked_issues_pass(linked):
    assert check_linked(linked) is None


def test_no_kind_fails():
    assert check_one_label("", []) == ("it needs exactly one of the `bugfix`, `enhancement`, `automations`, `refactor` and `test` labels, "
                                      "so Claude knows how to review it.")


@pytest.mark.parametrize("kind", ["enhancement", "bugfix", "automations", "refactor", "test"])
def test_one_issue_passes(kind):
    assert check_one_label(kind, []) is None
    assert check_one_issue(kind, [{"number": 34, "labels": []}]) is None


@pytest.mark.parametrize("kind, name", [("enhancement", "Feature issue"), ("bugfix", "Bug issue"),
                                        ("automations", "Task issue labelled `automations`"),
                                        ("refactor", "Task issue labelled `refactor`"), ("test", "Task issue labelled `test`")])
@pytest.mark.parametrize("count", [0, 2])
def test_no_issue_or_several_fail_with_the_count(kind, name, count):
    issues = [{"number": n, "labels": ["approved"]} for n in range(count)]
    assert check_one_issue(kind, issues) == f"it has no design: it must link exactly one {name}, and it links {count}."


@pytest.mark.parametrize("kind", ["enhancement", "bugfix", "automations", "refactor", "test"])
@pytest.mark.parametrize("labels", [["approved"], ["pending review", "approved"]])
def test_approved_issue_passes(kind, labels):
    assert check_approved(kind, [{"number": 34, "labels": labels}]) is None


@pytest.mark.parametrize("kind, name", [("enhancement", "Feature issue"), ("bugfix", "Bug issue"),
                                        ("automations", "Task issue"), ("refactor", "Task issue"), ("test", "Task issue")])
@pytest.mark.parametrize("labels", [[], ["pending review"]])
def test_issue_without_approved_label_fails(kind, name, labels):
    assert check_approved(kind, [{"number": 34, "labels": labels}]) == f"its design, {name} #34, isn't `approved`."


# The steps, with GitHub faked (see conftest.py).

@pytest.mark.parametrize("label, argument, issues", [
    ("enhancement", "design=34", '[{"number": 34, "labels": ["approved"]}]'),
    ("bugfix", "bug=27", '[{"number": 27, "labels": ["bug", "approved"]}]'),
    ("automations", "automation=29", '[{"number": 29, "labels": ["automations", "approved"]}]'),
    ("refactor", "refactor=46", '[{"number": 46, "labels": ["refactor", "approved"]}]'),
    ("test", "test=54", '[{"number": 54, "labels": ["test", "approved"]}]'),
])
def test_get_saves_the_kind_its_issue_and_earlier_warning(github, monkeypatch, label, argument, issues):
    closed = [issue(25, None, "approved", "test"), issue(34, "Feature", "approved"),
              issue(27, "Bug", "bug", "approved"), issue(29, "Task", "automations", "approved"),
              issue(46, "Task", "refactor", "approved"), issue(54, "Task", "test", "approved")]
    monkeypatch.setattr(link_issue_check, "pull_request", lambda repo, pr: ([label, "documentation"], closed))
    monkeypatch.setattr(check_steps, "earlier_warning", lambda repo, pr, marker: "777" if marker == MARKER else "")
    link_issue_check.get("owner/repo", "7")
    assert github.saved("env") == ["LINKED=6", f"KIND={label}", f"ISSUES={issues}", "WARNING=777"]
    assert github.saved("output") == [f"argument={argument}"]


def test_get_without_a_kind_label_saves_no_issue(github, monkeypatch):
    monkeypatch.setattr(link_issue_check, "pull_request",
                        lambda repo, pr: (["documentation"], [issue(34, "Feature", "approved")]))
    monkeypatch.setattr(check_steps, "earlier_warning", lambda repo, pr, marker: "")
    link_issue_check.get("owner/repo", "7")
    assert github.saved("env") == ["LINKED=1", "KIND=", "ISSUES=[]", "WARNING="]
    assert github.saved("output") == []


def test_failed_check_saves_its_reason_and_fails(github, monkeypatch):
    monkeypatch.setenv("KIND", "bugfix")
    monkeypatch.setenv("ISSUES", json.dumps([{"number": 27, "labels": ["bug", "pending review"]}]))
    with pytest.raises(SystemExit) as exit:
        link_issue_check.STEPS["approved"]("owner/repo", "7")
    assert exit.value.code == 1
    assert github.saved("env") == ["REASON=its design, Bug issue #27, isn't `approved`."]


def test_no_linked_issue_fails_its_step(github, monkeypatch):
    monkeypatch.setenv("LINKED", "0")
    with pytest.raises(SystemExit):
        link_issue_check.STEPS["linked"]("owner/repo", "7")
    assert github.saved("env") == ["REASON=it has no linked issue."]


def test_missing_label_fails_its_step(github, monkeypatch):
    monkeypatch.setenv("KIND", "")
    monkeypatch.setenv("ISSUES", "[]")
    with pytest.raises(SystemExit):
        link_issue_check.STEPS["one-label"]("owner/repo", "7")
    assert github.saved("env") == ["REASON=it needs exactly one of the `bugfix`, `enhancement`, `automations`, `refactor` and `test` labels, so Claude knows how to review it."]


def test_passed_check_saves_nothing(github, monkeypatch):
    monkeypatch.setenv("KIND", "enhancement")
    monkeypatch.setenv("ISSUES", json.dumps([{"number": 34, "labels": ["approved"]}]))
    link_issue_check.STEPS["approved"]("owner/repo", "7")
    assert github.saved("env") == []

