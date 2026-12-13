"""
--fail-on-skip fails the run if any test or test file is skipped. CI's
e2e-mocked job uses it, so a mocked test that can't run (Playwright missing,
say) fails instead of passing unnoticed. Real tests are left out with
-m "not real": they're deselected, not skipped.
"""
import pytest


def pytest_addoption(parser):
    parser.addoption("--fail-on-skip", action="store_true", help="fail the run if any test or test file is skipped")


def pytest_configure(config):
    if config.getoption("--fail-on-skip", default=False):
        config.pluginmanager.register(FailOnSkip(), "fail-on-skip")


class FailOnSkip:
    def __init__(self):
        self.skipped = 0

    def pytest_collectreport(self, report):
        self.skipped += report.skipped

    def pytest_runtest_logreport(self, report):
        self.skipped += report.skipped

    def pytest_terminal_summary(self, terminalreporter):
        if self.skipped:
            terminalreporter.write_line(
                f"--fail-on-skip: {self.skipped} test{'s' if self.skipped > 1 else ''} skipped", red=True)

    @pytest.hookimpl(trylast=True)
    def pytest_sessionfinish(self, session):
        if self.skipped and session.exitstatus == pytest.ExitCode.OK:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED
