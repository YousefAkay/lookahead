"""Polish batch 2-7: the public demo leaves Label review and Since last time out of its links
(Home's card and button, the tab row, the phone menu); their addresses still open and say they are
not part of the demo. Off the demo nothing changes. Ask's intro no longer offers a what-if: it
points to the Forecast page's "What if…" box."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from app.navigation import APP_PAGES, DEMO_HIDDEN, menu_entries, tabs_of
from tests.test_navigation import ROUTER, isolated  # noqa: F401  (the fixture)


def test_the_demo_menu_and_tabs_leave_the_two_pages_out() -> None:
    assert DEMO_HIDDEN == {"Label review", "Since last time"}
    assert {name for *_, name in menu_entries(demo=True)} & DEMO_HIDDEN == set()
    assert {"Label review"} <= {name for *_, name in menu_entries()}  # off the demo: as before
    assert len(menu_entries()) == len(menu_entries(demo=True)) + 1  # Since last time has no tab
    assert "Label review" not in [label for label, _, _ in tabs_of("Transactions", demo=True)]
    assert "Label review" in [label for label, _, _ in tabs_of("Transactions")]
    assert {p.name for p in APP_PAGES} >= DEMO_HIDDEN


def text_of(at: AppTest) -> str:
    return "\n".join(str(e.value) for e in (*at.markdown, *at.info, *at.caption))


def opened(page: str) -> AppTest:
    at = AppTest.from_file(str(ROUTER), default_timeout=300).run()
    assert not at.exception, at.exception
    if page != "home_page.py":
        at.switch_page(page).run()
        assert not at.exception, at.exception
    return at


@pytest.mark.slow
def test_the_demo_leaves_them_out(isolated: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    monkeypatch.setenv("LOOKAHEAD_DEMO", "1")
    home = text_of(opened("home_page.py"))
    assert "Where things stand" in home and "See the forecast" in home  # Home itself is there
    assert "Since last time" not in home and "What changed" not in home
    assert "Label_review" not in home  # no button, no tab, no menu entry
    transactions = text_of(opened("pages/1_Transactions.py"))
    assert "Label_review" not in transactions and "Since_last_time" not in transactions
    for file, title in (("pages/2_Label_review.py", "Label review"),
                        ("pages/8_Since_last_time.py", "Since last time")):  # fmt: skip
        text = text_of(opened(file))
        assert f"<h1>{title}</h1>" in text and "It is not part of the demo." in text
        assert "Back to Home" in text and "Demo with made-up data" in text


@pytest.mark.slow
def test_off_the_demo_nothing_changes(isolated: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    monkeypatch.delenv("LOOKAHEAD_DEMO", raising=False)
    home = opened("home_page.py")
    text = text_of(home)
    assert "It is not part of the demo" not in text
    assert "Label_review" in text  # the button and the menu entry
    label = text_of(opened("pages/2_Label_review.py"))
    assert "It is not part of the demo" not in label


@pytest.mark.slow
@pytest.mark.parametrize("demo", [True, False])
def test_ask_points_to_the_forecast_for_a_what_if(
    isolated: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    demo: bool,
) -> None:
    if demo:
        monkeypatch.setenv("LOOKAHEAD_DEMO", "1")
    else:
        monkeypatch.delenv("LOOKAHEAD_DEMO", raising=False)
    text = text_of(opened("pages/11_Ask.py"))
    assert "Ask about your spending, your forecast, your budgets or safe to spend." in text
    assert "a what-if, your budgets" not in text
    assert "For a what-if, use the &ldquo;What if&hellip;&rdquo; box on the" in text
    assert 'href="Forecast' in text


@pytest.mark.slow
def test_a_hidden_page_keeps_the_account_its_address_carries(
    isolated: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An old or typed link to a hidden page keeps its account in Back to Home and the bar's
    links (it stops before its account choice); Home checks the value against its accounts."""
    import re

    monkeypatch.setenv("LOOKAHEAD_DEMO", "1")
    page = ROUTER.parent / "pages" / "8_Since_last_time.py"  # a fresh visit straight to it
    at = AppTest.from_file(str(page), default_timeout=300)
    at.query_params["account"] = "synthetic-B"
    at.run()
    assert not at.exception, at.exception
    text = text_of(at)
    back = re.search(r'href="([^"]*)" target="_self">Back to Home', text)
    assert back is not None and "account=synthetic-B" in back.group(1)
    assert "account=synthetic-C" not in text
