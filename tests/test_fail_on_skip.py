"""--fail-on-skip, from tests/e2e/conftest.py: CI's mocked end-to-end run fails if any test is skipped."""
from pathlib import Path

import pytest

pytest_plugins = ["pytester"]

CONFTEST = (Path(__file__).parent / "e2e" / "conftest.py").read_text()


@pytest.fixture
def run(pytester):
    pytester.makeconftest(CONFTEST)
    pytester.makeini("[pytest]\nmarkers =\n    real: uses the running app\n")
    return pytester


def test_a_skipped_test_fails_the_run(run):
    run.makepyfile("import pytest\n\ndef test_passes(): pass\n\n"
                   "@pytest.mark.skip(reason='no browser')\ndef test_skipped(): pass\n")
    result = run.runpytest("--fail-on-skip")
    result.assert_outcomes(passed=1, skipped=1)
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    result.stdout.fnmatch_lines(["*--fail-on-skip: 1 test skipped*"])


def test_a_file_skipped_for_a_missing_package_fails_the_run(run):
    run.makepyfile(test_needs_playwright="import pytest\n\npytest.importorskip('no_such_package')\n\n"
                                         "def test_never_runs(): pass\n",
                   test_other="def test_passes(): pass\n")
    result = run.runpytest("--fail-on-skip")
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    result.stdout.fnmatch_lines(["*--fail-on-skip: 1 test skipped*"])


def test_a_failed_test_still_fails_the_run(run):
    run.makepyfile("import pytest\n\ndef test_fails(): assert False\n\n"
                   "@pytest.mark.skip\ndef test_skipped(): pass\n")
    assert run.runpytest("--fail-on-skip").ret == pytest.ExitCode.TESTS_FAILED


def test_it_passes_when_nothing_is_skipped(run):
    run.makepyfile("def test_passes(): pass\n")
    assert run.runpytest("--fail-on-skip").ret == pytest.ExitCode.OK


def test_a_deselected_real_test_is_not_a_skip(run):
    run.makepyfile("import pytest\n\ndef test_mocked(): pass\n\n"
                   "@pytest.mark.real\n@pytest.mark.skipif(True, reason='no pictures')\ndef test_real(): pass\n")
    result = run.runpytest("--fail-on-skip", "-m", "not real")
    result.assert_outcomes(passed=1, deselected=1)
    assert result.ret == pytest.ExitCode.OK


def test_skips_are_fine_without_the_option(run):
    run.makepyfile("import pytest\n\ndef test_passes(): pass\n\n"
                   "@pytest.mark.skip\ndef test_skipped(): pass\n")
    assert run.runpytest().ret == pytest.ExitCode.OK
