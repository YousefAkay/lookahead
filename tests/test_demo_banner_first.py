"""On the demo the banner is drawn before a page reads anything (bar_slot), so a page that fails
or stalls on its first database read still says it is the demo, and the smoke test's wait for the
page's own heading is what shows the page got through. Synthetic data only."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from tests.test_navigation import isolated  # noqa: F401  (the fixture)

pytestmark = pytest.mark.slow

APP = Path(__file__).resolve().parents[1] / "app"
PAGES = ["home_page.py", "pages/1_Transactions.py", "pages/5_Forecast.py", "pages/10_Budgets.py",
         "pages/11_Ask.py"]  # fmt: skip


def texts(at: AppTest) -> str:
    return "\n".join(str(m.value) for m in at.markdown)


@pytest.mark.parametrize("page", PAGES)
def test_the_banner_shows_even_when_the_first_read_fails(
    isolated: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    page: str,
) -> None:
    import lookahead.views

    def stuck(*_: object) -> list[str]:
        raise RuntimeError("the database could not be read")

    monkeypatch.setenv("LOOKAHEAD_DEMO", "1")
    monkeypatch.setattr(lookahead.views, "accounts", stuck)
    at = AppTest.from_file(str(APP / page), default_timeout=300).run()
    assert at.exception  # the page itself failed ...
    text = texts(at)
    assert 'class="la-demo-banner"' in text  # ... and still says it is the demo
    if page != "home_page.py":  # Home's title comes first; there the script's end is the proof
        assert "<h1>" not in text  # no heading of its own: what the smoke test now waits for


@pytest.mark.parametrize("page", PAGES)
def test_the_banner_is_drawn_once(isolated: Path, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
                                  page: str) -> None:  # fmt: skip
    monkeypatch.setenv("LOOKAHEAD_DEMO", "1")
    at = AppTest.from_file(str(APP / page), default_timeout=300).run()
    assert not at.exception, at.exception
    assert texts(at).count('class="la-demo-banner"') == 1
