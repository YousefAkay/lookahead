"""Polish batch 2-9 (audit item 7): on my own data, a missing or empty database shows one plain
"Get started" panel (what to import and how) on every page, and an account with no categories
shows a "Categorize now" button instead of a command line. Synthetic data only, in temporary
folders: the "My data" database here is a temporary file."""

from datetime import datetime
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from tests.test_app import isolated, page_text  # noqa: F401  (the fixture)

pytestmark = pytest.mark.slow

APP = Path(__file__).resolve().parents[1] / "app"
PAGES = ["home_page.py", *(f"pages/{name}" for name in (
    "1_Transactions.py", "2_Label_review.py", "3_To_check.py", "4_Recurring.py", "5_Forecast.py",
    "8_Since_last_time.py", "9_Scenario.py", "10_Budgets.py", "11_Ask.py",
))]  # fmt: skip


def mine(page: str) -> AppTest:
    """A page on "My data", opened fresh."""
    at = AppTest.from_file(str(APP / page), default_timeout=300)
    at.query_params["data"] = "My data"
    at.run()
    assert not at.exception, at.exception
    return at


def everything(at: AppTest) -> str:
    return page_text(at) + "\n".join(str(c.value) for c in at.code)


@pytest.mark.parametrize("page", PAGES)
def test_no_database_shows_get_started(isolated: Path, page: str) -> None:  # noqa: F811
    text = everything(mine(page))
    assert "<h2>Get started</h2>" in text and "There is no data on this computer yet." in text
    assert "python -m lookahead.ingest data/private/raw --db" in text  # the one step it needs
    assert "No database found" not in text


@pytest.mark.parametrize("page", ["home_page.py", "pages/1_Transactions.py", "pages/11_Ask.py"])
def test_an_empty_database_shows_get_started(
    isolated: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    page: str,
) -> None:
    from lookahead.db import connect

    db = isolated / "data" / "private" / "db" / "empty.db"
    db.parent.mkdir(parents=True)
    connect(db).close()
    monkeypatch.setenv("LOOKAHEAD_PRIVATE_DB", str(db))
    text = everything(mine(page))
    assert "<h2>Get started</h2>" in text and "Your database has no transactions yet." in text


@pytest.fixture
def uncategorized(isolated: Path, monkeypatch: pytest.MonkeyPatch) -> Path:  # noqa: F811
    """A "My data" database with one synthetic account imported and no categories."""
    from lookahead.db import connect
    from lookahead.ingest.scotiabank import parse_export
    from lookahead.ingest.store import store_exports

    db = isolated / "data" / "private" / "db" / "lookahead.db"
    db.parent.mkdir(parents=True)
    export = isolated / "synthetic" / "persona_B.csv"
    conn = connect(db)
    store_exports(conn, "scotia-chequing", [(export.name, parse_export(export))],
                  datetime(2026, 10, 1))  # fmt: skip
    conn.close()
    monkeypatch.setenv("LOOKAHEAD_PRIVATE_DB", str(db))
    return db


def test_categorize_now_categorizes_the_account(uncategorized: Path) -> None:
    from lookahead.db import connect
    from lookahead.views import has_categories

    at = mine("pages/1_Transactions.py")
    text = page_text(at)
    assert "This account has no categories yet." in text and "python -m" not in text
    at.button(key="categorize_now").click().run()
    assert not at.exception, at.exception
    conn = connect(uncategorized)
    assert has_categories(conn, "scotia-chequing")
    conn.close()
    notes = [str(s.value) for s in at.success]
    assert any(n.startswith("Categorized ") and "To check" in n for n in notes)
    assert not [b for b in at.button if b.key == "categorize_now"]  # the panel is gone


@pytest.mark.parametrize("page", ["pages/3_To_check.py", "pages/10_Budgets.py"])
def test_pages_that_need_categories_offer_the_button(uncategorized: Path, page: str) -> None:
    at = mine(page)
    assert [b for b in at.button if b.key == "categorize_now"]
    assert "python -m" not in page_text(at)
    at.button(key="categorize_now").click().run()
    assert not at.exception, at.exception
    assert any(str(s.value).startswith("Categorized ") for s in at.success)  # shown here
    assert "categorized" not in at.session_state  # so no other page shows it later


def test_ask_only_reads_so_it_links_to_the_button(uncategorized: Path) -> None:
    at = mine("pages/11_Ask.py")
    assert not [b for b in at.button if b.key == "categorize_now"]
    assert "Categorize now on the Transactions page →" in page_text(at)
