"""The sample workbooks in tests/fixtures/ hold real measurements and are not in the repository.
Without them, tests that read them are skipped (not failed); everything else still runs."""
import os

import pytest

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def _missing_fixture(excinfo) -> bool:
    if excinfo is None:
        return False
    for entry in (excinfo.value, excinfo.value.__context__):
        name = getattr(entry, "filename", None)
        if isinstance(entry, FileNotFoundError) and name and os.path.abspath(str(name)).startswith(FIX):
            return True
    return False


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    rep = outcome.get_result()
    if rep.failed and not os.path.isdir(FIX) and _missing_fixture(call.excinfo):
        rep.outcome = "skipped"
        rep.longrepr = (str(item.path), item.location[1] or 0, "Skipped: sample data (tests/fixtures/) not available")
