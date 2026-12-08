import pytest

import check_steps


@pytest.fixture
def github(monkeypatch, tmp_path):
    """GitHub replaced by a fake that records the comments written and the values the steps save."""
    env, output = tmp_path / "env", tmp_path / "output"
    monkeypatch.setenv("GITHUB_ENV", str(env))
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    writes = []
    monkeypatch.setattr(check_steps, "post_comment", lambda repo, pr, body: writes.append(("post", pr, body)))
    monkeypatch.setattr(check_steps, "edit_comment", lambda repo, id, body: writes.append(("edit", id, body)))
    monkeypatch.setattr(check_steps, "delete_comment", lambda repo, id: writes.append(("delete", id)))

    class GitHub:
        def __init__(self):
            self.writes = writes

        def saved(self, file):
            path = env if file == "env" else output
            return path.read_text().splitlines() if path.exists() else []

    return GitHub()
