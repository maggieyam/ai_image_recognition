import json

import pytest

import check_steps
import workflow_check
from workflow_check import MARKER, WORKFLOW, check_unchanged


def test_changing_the_review_workflow_fails():
    assert check_unchanged(True) == ("it changes the review workflow (`.github/workflows/claude-review.yml`), "
                                     "which Claude's action never reviews.")


def test_not_changing_the_review_workflow_passes():
    assert check_unchanged(False) is None


def test_changed_files_reads_every_page(monkeypatch):
    pages = [[{"filename": "app.py"}], [{"filename": WORKFLOW}]]
    monkeypatch.setattr(check_steps, "gh", lambda *args: json.dumps(pages))
    assert workflow_check.changed_files("owner/repo", "7") == ["app.py", WORKFLOW]


@pytest.mark.parametrize("files, changed", [(["app.py", WORKFLOW], "true"), (["app.py"], "false")])
def test_get_saves_whether_it_changes_the_workflow_and_its_own_earlier_warning(github, monkeypatch, files, changed):
    monkeypatch.setattr(workflow_check, "changed_files", lambda repo, pr: files)
    markers = []
    monkeypatch.setattr(check_steps, "earlier_warning", lambda repo, pr, marker: markers.append(marker) or "888")
    workflow_check.get("owner/repo", "7")
    assert github.saved("env") == [f"CHANGED={changed}", "WARNING=888"]
    assert markers == [MARKER]


def test_changed_workflow_fails_its_step(github, monkeypatch):
    monkeypatch.setenv("CHANGED", "true")
    with pytest.raises(SystemExit):
        workflow_check.STEPS["unchanged"]("owner/repo", "7")
    assert github.saved("env") == [f"REASON={check_unchanged(True)}"]


def test_unchanged_workflow_passes_its_step(github, monkeypatch):
    monkeypatch.setenv("CHANGED", "false")
    workflow_check.STEPS["unchanged"]("owner/repo", "7")
    assert github.saved("env") == []


def test_its_warning_uses_its_own_marker(github, monkeypatch):
    monkeypatch.setenv("WARNING", "")
    monkeypatch.setenv("REASON", check_unchanged(True))
    workflow_check.STEPS["post-warning"]("owner/repo", "7")
    [(action, pr, body)] = github.writes
    assert body.startswith(MARKER)
