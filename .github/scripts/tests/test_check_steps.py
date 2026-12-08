import json

import pytest

import check_steps

MARKER = "<!-- some-check -->"


def test_failed_step_saves_its_reason_and_fails(github):
    with pytest.raises(SystemExit) as exit:
        check_steps.fail_if("it has no linked issue.")
    assert exit.value.code == 1
    assert github.saved("env") == ["REASON=it has no linked issue."]


def test_passed_step_saves_nothing(github):
    check_steps.fail_if(None)
    assert github.saved("env") == []


def test_first_failure_posts_a_warning(github, monkeypatch):
    monkeypatch.setenv("WARNING", "")
    monkeypatch.setenv("REASON", "it has no linked issue.")
    check_steps.post_warning("owner/repo", "7", MARKER)
    assert github.writes == [("post", "7", f"{MARKER}\n⚠️ **Claude can't review this PR:** "
                                           "it has no linked issue. It needs a human review.")]


def test_later_failure_edits_the_earlier_warning(github, monkeypatch):
    monkeypatch.setenv("WARNING", "777")
    monkeypatch.setenv("REASON", "its design, Bug issue #27, isn't `approved`.")
    check_steps.post_warning("owner/repo", "7", MARKER)
    assert github.writes == [("edit", "777", f"{MARKER}\n⚠️ **Claude can't review this PR:** "
                                             "its design, Bug issue #27, isn't `approved`. It needs a human review.")]


@pytest.mark.parametrize("warning, writes", [("777", [("delete", "777")]), ("", [])])
def test_pass_removes_the_earlier_warning(github, monkeypatch, warning, writes):
    monkeypatch.setenv("WARNING", warning)
    check_steps.remove_warning("owner/repo")
    assert github.writes == writes


def test_earlier_warning_is_only_the_bots_comment_with_this_marker(monkeypatch):
    pages = [[{"id": 1, "user": {"login": "someone"}, "body": f"{MARKER} copied"},
              {"id": 2, "user": {"login": "github-actions[bot]"}, "body": "<!-- another-check -->\n⚠️ its warning"}],
             [{"id": 3, "user": {"login": "github-actions[bot]"}, "body": f"{MARKER}\n⚠️ old warning"}]]
    monkeypatch.setattr(check_steps, "gh", lambda *args: json.dumps(pages))
    assert check_steps.earlier_warning("owner/repo", "7", MARKER) == "3"


def test_no_earlier_warning(monkeypatch):
    monkeypatch.setattr(check_steps, "gh", lambda *args: json.dumps([[{"id": 1, "user": {"login": "someone"}, "body": "hi"}]]))
    assert check_steps.earlier_warning("owner/repo", "7", MARKER) == ""
