import pytest


@pytest.fixture(scope="session")
def browser():
    """Headless Google Chrome, shared by every end-to-end test file: Playwright runs once per session."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        chrome = p.chromium.launch(channel="chrome", headless=True)
        yield chrome
        chrome.close()
