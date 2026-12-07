"""Smoke tests for the Streamlit pages, run headlessly with Streamlit's AppTest.

All paths point into a temporary folder: these tests never open data/private/.
"""

import re
from datetime import date, timedelta
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from lookahead.generator.personas import PERSONAS
from lookahead.generator.writer import write_persona

pytestmark = pytest.mark.slow  # run with the full suite, before commits

APP = Path(__file__).resolve().parents[1] / "app"
HOME = APP / "Home.py"
TRANSACTIONS = APP / "pages" / "1_Transactions.py"


@pytest.fixture(autouse=True)
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    synthetic = tmp_path / "synthetic"
    for pid in "ABC":
        write_persona(
            PERSONAS[pid], synthetic, seed=42, start=date(2026, 6, 1), export_date=date(2026, 9, 30)
        )
    monkeypatch.setenv("LOOKAHEAD_SYNTHETIC_DIR", str(synthetic))
    monkeypatch.setenv("LOOKAHEAD_DEMO_DB", str(tmp_path / "demo.db"))
    monkeypatch.setenv("LOOKAHEAD_PRIVATE_DB", str(tmp_path / "private" / "missing.db"))
    monkeypatch.setenv("PSEUDONYM_KEY", bytes(range(32)).hex())
    return tmp_path


def run(path: Path) -> AppTest:
    at = AppTest.from_file(str(path), default_timeout=300).run()
    assert not at.exception, at.exception
    return at


def page_text(at: AppTest) -> str:
    parts = [e.value for e in (*at.markdown, *at.caption, *at.info, *at.warning, *at.success)]
    return "\n".join(str(p) for p in parts)


def test_home_page_renders_with_the_disclaimer() -> None:
    at = run(HOME)
    assert "Not financial advice" in page_text(at)


def test_home_page_shows_the_status_and_links_to_the_main_pages(isolated: Path) -> None:
    at = run(HOME)
    at.selectbox[0].set_value("synthetic-B").run()
    assert not at.exception, at.exception
    text = page_text(at)
    assert "A local-first cashflow planner" in text
    for label in ("Data to", "Account", "synthetic-B", "Transactions", "Recurring payments"):
        assert label in text
    assert "Oct 1, 2026" in text  # the day the made-up data ends
    for page in ("Forecast", "Recurring", "Transactions"):
        assert f'href="{page}?data=Synthetic+demo&amp;account=synthetic-B&amp;text=1"' in text


def test_home_page_without_my_data_says_how_to_import(isolated: Path) -> None:
    at = run(HOME)
    at.radio[0].set_value("My data").run()
    assert not at.exception, at.exception
    assert "python -m lookahead.ingest" in " ".join(str(c.value) for c in at.code)  # Get started


def test_transactions_page_defaults_to_the_synthetic_demo() -> None:
    at = run(TRANSACTIONS)
    assert at.radio[0].value == "Synthetic demo"
    assert at.selectbox[0].value == "synthetic-A"
    assert len(at.dataframe[0].value) > 100
    assert "reconciliation OK" in page_text(at)
    assert "Not financial advice" in page_text(at)


def test_pseudonymize_is_on_by_default() -> None:
    at = run(TRANSACTIONS)
    assert at.toggle[0].value is True
    at.selectbox[0].set_value("synthetic-C").run()
    texts = at.dataframe[0].value["Text"]
    assert not texts.str.contains("Nadia").any()
    assert texts.str.contains("PERSON_").any()


def test_turning_pseudonymize_off_shows_raw_text() -> None:
    at = run(TRANSACTIONS)
    at.selectbox[0].set_value("synthetic-C").run()
    at.toggle[0].set_value(False).run()
    assert at.dataframe[0].value["Text"].str.contains("1/Nadia Haddad").any()


def test_search_narrows_the_table() -> None:
    at = run(TRANSACTIONS)
    everything = len(at.dataframe[0].value)
    at.text_input(key="search").set_value("uber").run()
    narrowed = at.dataframe[0].value
    assert 0 < len(narrowed) < everything


def test_my_data_without_a_database_explains_how_to_import() -> None:
    at = run(TRANSACTIONS)
    at.radio[0].set_value("My data").run()
    assert not at.exception
    assert "python -m lookahead.ingest" in " ".join(str(c.value) for c in at.code)  # Get started
    assert len(at.dataframe) == 0


def test_app_is_only_reachable_from_this_computer() -> None:
    """With real data the pages run only when served on this computer (enforced in code, so the
    public demo can share the config file; DECISIONS.md 2026-10-11)."""
    import tomllib

    from streamlit import config as st_config

    config = tomllib.loads((APP.parent / ".streamlit" / "config.toml").read_text(encoding="utf-8"))
    assert "address" not in config["server"]  # Community Cloud reads this same file
    assert config["browser"]["gatherUsageStats"] is False
    for address in ("0.0.0.0", None, "192.168.1.20"):
        st_config.set_option("server.address", address)
        at = AppTest.from_file(str(HOME), default_timeout=300).run()
        assert any("runs on this computer only" in str(e.value) for e in at.error), address
        assert "Where things stand" not in page_text(at)  # stopped before any data
    st_config.set_option("server.address", "localhost")
    at = run(HOME)
    assert not at.error and "A local-first cashflow planner" in page_text(at)


def test_demo_mode_may_be_served_on_any_address(monkeypatch: pytest.MonkeyPatch) -> None:
    from streamlit import config as st_config

    monkeypatch.setenv("LOOKAHEAD_DEMO", "1")
    st_config.set_option("server.address", None)
    at = run(HOME)
    assert not at.error and "Demo with made-up data" in page_text(at)


def test_deploy_button_is_hidden() -> None:
    import tomllib

    config = tomllib.loads((APP.parent / ".streamlit" / "config.toml").read_text(encoding="utf-8"))
    assert config["client"]["toolbarMode"] == "minimal"


# --- Label review page ---

REVIEW = APP / "pages" / "2_Label_review.py"


def freeze_demo(tmp_path: Path, account: str = "synthetic-A") -> None:
    from lookahead.db import connect
    from lookahead.demo import build_demo_db
    from lookahead.labels import freeze_splits

    db = tmp_path / "demo.db"
    build_demo_db(db, tmp_path / "synthetic")
    conn = connect(db)
    freeze_splits(conn, account, seed=7)
    conn.close()


def metric(at: AppTest, label: str) -> str:
    return next(str(m.value) for m in at.metric if m.label == label)


def button(at: AppTest, start: str):  # type: ignore[no-untyped-def]
    return next(b for b in at.button if b.label.startswith(start))


def test_review_page_asks_to_freeze_the_splits_first() -> None:
    at = run(REVIEW)
    assert "python -m lookahead.labels freeze-splits" in page_text(at)
    assert len(at.dataframe) == 0


def test_review_page_labels_a_whole_merchant(isolated: Path) -> None:
    freeze_demo(isolated)
    at = run(REVIEW)
    total = metric(at, "Merchants done").split(" / ")[1]
    assert metric(at, "Merchants done") == f"0 / {total}"
    assert len(at.dataframe) == 1
    at.selectbox(key="category").set_value("Groceries")
    button(at, "Label all").click().run()
    assert not at.exception
    assert metric(at, "Merchants done") == f"1 / {total}"
    assert int(metric(at, "Labelled rows")) > 0


def test_review_page_skip(isolated: Path) -> None:
    freeze_demo(isolated)
    at = run(REVIEW)
    button(at, "Skip").click().run()
    assert int(metric(at, "Skipped rows")) > 0 and metric(at, "Labelled rows") == "0"


def test_review_page_shows_holdout_merchants_blind(isolated: Path) -> None:
    from lookahead.db import connect
    from lookahead.labels import review_queue

    freeze_demo(isolated)
    conn = connect(isolated / "demo.db")
    tasks = review_queue(conn, "synthetic-A")
    conn.close()
    blind = next(t for t in tasks if t.blind)
    at = run(REVIEW)
    at.selectbox(key="merchant").set_value(blind).run()
    assert not at.exception
    assert "shown blind, no model suggestion" in page_text(at)
    assert at.selectbox(key="category").value is None  # nothing pre-selected


def test_review_page_overrides_one_row(isolated: Path) -> None:
    freeze_demo(isolated)
    at = run(REVIEW)
    at.selectbox(key="row_category").set_value("Subscriptions")
    button(at, "Save for this row").click().run()
    assert not at.exception
    assert metric(at, "Labelled rows") == "1"


# --- Step 8a: categories on the Transactions page ---


def test_transactions_page_shows_categories_flow_types_and_flags() -> None:
    at = run(TRANSACTIONS)
    table = at.dataframe[0].value
    for column in ("Merchant", "Category", "Flow", "Flag", "From"):
        assert column in table.columns
    assert (table["Category"] == "Groceries").any()
    assert "says nothing about real accuracy" in page_text(at)
    everything = len(table)
    at.multiselect(key="categories").set_value(["Groceries"]).run()
    filtered = at.dataframe[0].value
    assert 0 < len(filtered) < everything and set(filtered["Category"]) == {"Groceries"}


def transactions_table(at: AppTest) -> str:
    return next(str(m.value) for m in at.markdown if "<thead>" in str(m.value))


def test_transactions_page_shows_a_trimmed_table_and_the_rest_behind_details() -> None:
    at = run(TRANSACTIONS)
    html = transactions_table(at)
    for header in ("Date", "Merchant", "Category", "Amount", "Balance"):
        assert f">{header}<" in html
    for hidden in ("Flow", "Flag", "From", "Type"):  # not in the trimmed table
        assert f">{hidden}<" not in html
    assert html.count("<tr") == 51  # the header and the first 50

    def holds_the_gear(block: object) -> bool:
        kids = getattr(block, "children", {}).values()
        return any(getattr(c, "type", "") == "popover" for c in kids)

    gear = next(b for b in at.main.children.values() if holds_the_gear(b))
    assert not gear.text_input  # search and filters are on the page, not under the gear
    assert at.text_input  # (the search box itself)
    assert [e.label for e in at.expander if e.label.startswith("Details")]
    assert len(at.dataframe[0].value) > 100  # every row, every column, behind Details


def test_show_more_adds_rows_and_a_new_filter_starts_again() -> None:
    at = run(TRANSACTIONS)
    button(at, "Show 50 more").click().run()
    assert transactions_table(at).count("<tr") == 101
    at.text_input(key="search").set_value("uber").run()
    assert 1 < transactions_table(at).count("<tr") < 101  # fewer rows, from the top again


# --- Step 8b: the "To check" page ---

TO_CHECK = APP / "pages" / "3_To_check.py"


def demo_categories(tmp_path: Path, account: str = "synthetic-A") -> dict[str, str]:
    from lookahead.db import connect_readonly

    conn = connect_readonly(tmp_path / "demo.db")
    rows = conn.execute(
        "SELECT fingerprint, category FROM category_predictions WHERE account = ?", (account,)
    ).fetchall()
    conn.close()
    return dict(rows)


def test_to_check_page_says_so_when_nothing_is_flagged() -> None:
    at = run(TO_CHECK)
    assert "Nothing to check" in page_text(at) or len(at.selectbox) >= 1
    assert "optional" in page_text(at)


def test_to_check_page_needs_a_confirmation_for_a_whole_merchant(isolated: Path) -> None:
    at = run(TO_CHECK)
    at.toggle[1].set_value(True).run()  # show every merchant
    merchants = [o for o in at.selectbox(key="merchant").options if "no merchant" not in o]
    pick = next(o for o in merchants if o.startswith("Maxi"))
    at.selectbox(key="merchant").select(pick).run()
    before = demo_categories(isolated)
    at.selectbox(key="category").select("Shopping")
    button(at, "Apply to the merchant").click().run()
    assert "Tick the box to confirm" in page_text(at)
    assert demo_categories(isolated) == before  # nothing stored without the confirmation
    at.selectbox(key="category").select("Shopping")
    at.checkbox(key="confirm").check()
    button(at, "Apply to the merchant").click().run()
    after = demo_categories(isolated)
    changed = {f for f in after if after[f] != before[f]}
    assert changed and {after[f] for f in changed} == {"Shopping"}


def test_to_check_page_refuses_a_category_that_contradicts_the_flow(isolated: Path) -> None:
    at = run(TO_CHECK)
    at.toggle[1].set_value(True).run()
    pick = next(o for o in at.selectbox(key="merchant").options if o.startswith("Maxi"))
    at.selectbox(key="merchant").select(pick).run()
    before = demo_categories(isolated)
    at.selectbox(key="row_category").select("Income")
    button(at, "Save for this row").click().run()
    assert any("does not fit" in str(e.value) for e in at.error)
    assert demo_categories(isolated) == before


# --- Step 8c: the Retrain button ---


def test_retrain_button_reports_what_changed(isolated: Path) -> None:
    at = run(TO_CHECK)
    at.toggle[1].set_value(True).run()
    button(at, "Retrain the model").click().run()
    assert "Retrained on" in page_text(at) and "changed category" in page_text(at)
    assert not list(isolated.glob("**/*.joblib"))  # the demo model is not kept


# --- Step 8d: the LLM fallback setting ---


def test_llm_fallback_is_not_offered_for_the_demo() -> None:
    at = run(TO_CHECK)
    assert "not offered for the synthetic demo" in page_text(at)
    assert not [t for t in at.toggle if t.key == "llm_fallback"]


def test_llm_fallback_is_off_by_default_and_sends_only_on_click(
    db: Path, isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import shutil

    import lookahead.llm_categorizer as llm
    import lookahead.llm_fallback as fallback
    from lookahead.categorize import Settings, categorize
    from lookahead.db import connect
    from lookahead.labels import load_rows
    from tests.test_llm_categorizer import FakeClient

    private = isolated / "data" / "private"
    (private / "db").mkdir(parents=True)
    path = Path(shutil.copy(db, private / "db" / "lookahead.db"))
    conn = connect(path)
    rows = load_rows(conn, "scotia-chequing")
    with conn:  # unreviewed new merchants, all flagged
        conn.executemany(
            "DELETE FROM category_labels WHERE fingerprint = ?",
            [(f,) for f in rows.query("split == 'test_b'")["fingerprint"]],
        )
    categorize(conn, "scotia-chequing", Settings(threshold=1.1, synthetic_months=4))
    conn.close()
    monkeypatch.setenv("LOOKAHEAD_PRIVATE_DB", str(path))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    client = FakeClient("Entertainment")
    monkeypatch.setattr(llm, "make_client", lambda *_: client)

    at = AppTest.from_file(str(TO_CHECK), default_timeout=300).run()
    at.radio[0].set_value("My data").run()
    assert not at.exception, at.exception
    toggle = at.toggle(key="llm_fallback")
    assert toggle.value is False and client.requests == []  # off by default
    toggle.set_value(True).run()
    assert "would be sent" in page_text(at)
    assert client.requests == []  # turning it on sends nothing
    button(at, "Send ").click().run()
    assert not at.exception, at.exception
    assert client.requests and all(set(r) == {"model", "max_tokens", "system", "messages",
                                              "extra_body"} for r in client.requests)  # fmt: skip
    check = connect(path)
    assert fallback.is_on(check)
    assert (
        check.execute(
            "SELECT COUNT(*) FROM category_predictions WHERE source = 'LLM' AND flagged = 1"
        ).fetchone()[0]
        > 0
    )
    check.close()
    assert (private / "cache" / "llm_categories.json").exists()


# --- Step 3a-iii: the Recurring page ---

RECURRING = APP / "pages" / "4_Recurring.py"


def stored_series(tmp_path: Path, account: str) -> dict:  # type: ignore[type-arg]
    from lookahead.db import connect_readonly
    from lookahead.recurring_store import load_series

    conn = connect_readonly(tmp_path / "demo.db")
    series = {s.name or s.kind: s for s in load_series(conn, account)}
    conn.close()
    return series


def series_cards(at: AppTest) -> list[str]:
    """The HTML of each series card on the Recurring page (the "Add one I pay" card is not one)."""
    return [
        str(m.value)
        for m in at.markdown
        if 'class="la-series"' in str(m.value) and "Add one I pay" not in str(m.value)
    ]


def open_series(at: AppTest, name: str) -> None:
    """Click a series' card (a see-through button laid over it, named "Open <name>")."""
    button(at, f"Open {name}").click().run()
    assert not at.exception, at.exception


def test_recurring_page_lists_detected_series_with_their_evidence(isolated: Path) -> None:
    at = run(RECURRING)
    at.selectbox[0].set_value("synthetic-B").run()
    assert not at.exception, at.exception
    cards = series_cards(at)
    series = stored_series(isolated, "synthetic-B")
    assert len(cards) == len(series) == 6
    assert {s.status for s in series.values()} == {"detected"}
    assert all("Detected" in card for card in cards)
    assert {"semimonthly", "monthly"} <= {s.cadence for s in series.values()}
    assert any("Transfer to my own account" in card for card in cards)
    assert "estimates" in page_text(at) and "Not financial advice" in page_text(at)
    assert "6 to review" in page_text(at)
    first = at.session_state["series"]
    assert first in {s.key for s in series.values()}  # the first card is open
    assert "Balance after" in page_text(at)  # the payments behind it


def test_recurring_page_confirms_rejects_and_adds(isolated: Path) -> None:
    at = run(RECURRING)
    at.selectbox[0].set_value("synthetic-B").run()
    first_key = at.session_state["series"]

    def status() -> str:
        from lookahead.db import connect_readonly
        from lookahead.recurring_store import load_series

        conn = connect_readonly(isolated / "demo.db")
        found = {s.key: s.status for s in load_series(conn, "synthetic-B")}
        conn.close()
        return found[first_key]

    button(at, "Confirm").click().run()
    assert not at.exception, at.exception
    after = stored_series(isolated, "synthetic-B")
    assert after and status() == "confirmed"
    assert at.session_state["series"] == first_key  # the selection stays put
    button(at, "Not recurring").click().run()
    assert status() == "rejected"
    assert len(series_cards(at)) == 5  # rejected ones are hidden by default

    button(at, "Add one I pay").click().run()  # the card opens the form
    at.text_input(key="add_name").set_value("Bursary")
    at.radio(key="add_direction").set_value("Money in")
    at.number_input(key="add_amount").set_value(1200.0)
    next(b for b in at.button if b.label == "Add").click().run()
    assert not at.exception, at.exception
    added = stored_series(isolated, "synthetic-B")["Bursary"]
    assert (added.status, added.direction, added.expected_cents) == ("user-added", "in", 120000)
    assert at.session_state["series"] == added.key  # and it is the one shown now


def test_looks_right_confirm_all_confirms_every_detected_series_and_logs_each(
    isolated: Path,
) -> None:
    from lookahead.db import connect_readonly
    from lookahead.recurring_store import load_decisions

    at = run(RECURRING)
    at.selectbox[0].set_value("synthetic-B").run()
    before = stored_series(isolated, "synthetic-B")
    assert {s.status for s in before.values()} == {"detected"} and len(before) == 6
    button(at, "Looks right, confirm all").click().run()  # one click
    assert not at.exception, at.exception
    after = stored_series(isolated, "synthetic-B")
    assert {s.status for s in after.values()} == {"confirmed"}
    conn = connect_readonly(isolated / "demo.db")
    log = load_decisions(conn, "synthetic-B")
    conn.close()
    assert sorted(d.key for d in log if d.action == "confirm") == sorted(
        s.id for s in before.values()
    )  # decisions are written against the stable id
    assert len(log) == 6  # one decision each, nothing else
    assert not [b for b in at.button if b.label.startswith("Looks right")]  # nothing left
    assert "nothing left to review" in page_text(at)
    assert all("Confirmed" in card for card in series_cards(at))


def test_recurring_page_hides_a_persons_name_when_pseudonymizing(isolated: Path) -> None:
    from lookahead.db import connect
    from lookahead.demo import build_demo_db
    from lookahead.recurring_store import add_series, refresh

    build_demo_db(isolated / "demo.db", isolated / "synthetic")
    conn = connect(isolated / "demo.db")
    for month in range(1, 7):  # made-up monthly credit memos from one person
        conn.execute(
            "INSERT INTO transactions (account, posted_date, amount_cents, description,"
            " sub_description, balance_after_cents, fingerprint, source_file, imported_at)"
            " VALUES ('synthetic-B', ?, 50000, 'credit memo', '1/Jane Doe ', 0, ?, 'f', 'x')",
            (f"2026-{month:02d}-07", f"memo{month}"),
        )
    conn.commit()
    add_series(conn, "synthetic-B", "Rent share", "in", "monthly", date(2026, 7, 1), 40000)
    refresh(conn, "synthetic-B", bytes(range(32)))
    conn.close()
    at = run(RECURRING)
    at.selectbox[0].set_value("synthetic-B").run()
    cards = " ".join(series_cards(at))
    assert "(hidden)" in cards and "Jane" not in cards
    assert "Rent share" in cards  # a name I typed myself stays
    assert not any("Jane" in b.label for b in at.button)
    at.toggle[0].set_value(False).run()
    assert "Jane Doe" in " ".join(series_cards(at))


# --- Recurring page: the edit form follows the series; category; continuation ---


def test_edit_form_shows_the_selected_series_values(isolated: Path) -> None:
    at = run(RECURRING)
    at.selectbox[0].set_value("synthetic-B").run()
    series = stored_series(isolated, "synthetic-B")
    seen = set()
    for name in [
        n for n in series if n in ("Netflix", "Gestion Immobiliere", "Groupe Conseil Plateau")
    ]:
        open_series(at, name)
        button(at, "Edit").click().run()  # the form opens on request
        chosen = series[name]
        assert at.session_state["series"] == chosen.key
        shown_date = at.date_input(key=f"next_date|{chosen.key}").value
        shown_amount = at.number_input(key=f"amount|{chosen.key}").value
        assert shown_date == chosen.next_expected
        assert shown_amount == abs(chosen.expected_cents) / 100
        seen.add((shown_date, shown_amount))
    assert len(seen) >= 2  # the form really changed with the series


def test_the_edit_form_is_closed_until_asked_for(isolated: Path) -> None:
    at = run(RECURRING)
    at.selectbox[0].set_value("synthetic-B").run()
    key = at.session_state["series"]
    assert not [d for d in at.date_input if d.key == f"next_date|{key}"]
    button(at, "Edit").click().run()
    assert [d for d in at.date_input if d.key == f"next_date|{key}"]


def test_a_confirmed_fixed_series_can_get_a_category(isolated: Path) -> None:
    at = run(RECURRING)
    at.selectbox[0].set_value("synthetic-B").run()
    open_series(at, "Netflix")
    key = at.session_state["series"]
    assert not [s for s in at.selectbox if s.key == f"series_category|{key}"]  # not confirmed yet
    button(at, "Confirm").click().run()
    at.selectbox(key=f"series_category|{key}").select("Entertainment")
    button(at, "Save category").click().run()
    assert not at.exception, at.exception
    assert stored_series(isolated, "synthetic-B")["Netflix"].category == "Entertainment"
    assert any("Entertainment" in card for card in series_cards(at))


# --- Recurring page: estimated categories, data date, saved copy, rent form ---


def test_a_series_shows_an_estimated_category_until_i_choose_one(isolated: Path) -> None:
    at = run(RECURRING)
    at.selectbox[0].set_value("synthetic-B").run()
    assert any("(estimate)" in card for card in series_cards(at))
    assert "Data to " in page_text(at)  # the top bar's date chip


def test_the_top_bar_links_carry_the_account_so_the_next_page_opens_on_it(isolated: Path) -> None:
    at = run(RECURRING)
    at.selectbox[0].set_value("synthetic-C").run()
    text = page_text(at)
    assert 'href="Forecast?data=Synthetic+demo&amp;account=synthetic-C&amp;text=1"' in text


def test_a_confirmed_series_can_get_a_rent_rule_form_and_a_category(isolated: Path) -> None:
    at = run(RECURRING)
    at.selectbox[0].set_value("synthetic-B").run()
    open_series(at, "Netflix")
    key = at.session_state["series"]
    assert not [t for t in at.text_input if t.key == f"rent_amounts|{key}"]  # not confirmed yet
    button(at, "Confirm").click().run()
    assert [t for t in at.text_input if t.key == f"rent_amounts|{key}"]


def test_the_page_refreshes_an_older_saved_copy_by_itself(isolated: Path) -> None:
    from lookahead.db import connect
    from lookahead.recurring_store import cache_current

    at = run(RECURRING)
    at.selectbox[0].set_value("synthetic-B").run()
    conn = connect(isolated / "demo.db")
    with conn:  # as if the saved copy came from an older version of the code
        conn.execute("UPDATE recurring_cache_info SET version = -1")
    assert not cache_current(conn, "synthetic-B")
    conn.close()
    run(RECURRING).selectbox[0].set_value("synthetic-B").run()
    conn = connect(isolated / "demo.db")
    assert cache_current(conn, "synthetic-B")
    conn.close()


# --- Step 3b-iv: the Forecast page ---

FORECAST = APP / "pages" / "5_Forecast.py"


def test_forecast_page_shows_the_start_the_assumptions_and_the_placed_payments(
    isolated: Path,
) -> None:
    at = run(FORECAST)
    at.selectbox[0].set_value("synthetic-B").run()
    assert not at.exception, at.exception
    text = page_text(at)
    assert "Data to " in text and "the day after the data ends" in text
    assert "Today is " in text  # not demo mode: the real date (the data ends before it)
    assert "Starting point:" in text and "Everyday spending:" in text  # the assumptions
    assert "Bank fees:" in text and "recent daily average" in text
    assert "Not financial advice" in text
    start_card = next(m for m in at.metric if m.label.startswith("Balance on "))
    assert start_card.value.startswith("$")
    assert metric(at, "Safety buffer") == "$200.00"  # the default buffer
    placed = next(d.value for d in at.dataframe if "Why" in d.value.columns)
    assert list(placed.columns) == ["Date", "Name", "Amount ($)", "Based on", "Why"]
    assert set(placed["Based on"]) <= {"detected", "confirmed", "entered"}


def test_forecast_page_says_so_when_no_income_is_assumed(isolated: Path) -> None:
    from lookahead.db import connect
    from lookahead.recurring_store import ensure_current, reject

    at = run(FORECAST)
    at.selectbox[0].set_value("synthetic-B").run()
    conn = connect(isolated / "demo.db")
    for s in ensure_current(conn, "synthetic-B"):
        if s.direction == "in":
            reject(conn, "synthetic-B", s)  # no income series left
    conn.close()
    at = run(FORECAST)
    at.selectbox[0].set_value("synthetic-B").run()
    assert "no regular income found; irregular deposits estimated from your history" in page_text(
        at
    )


def test_the_safety_buffer_can_be_changed_and_is_kept(isolated: Path) -> None:
    at = run(FORECAST)
    at.selectbox[0].set_value("synthetic-B").run()
    at.number_input(key="buffer").set_value(500.0)
    at.button[0].click().run()  # "Save buffer"
    assert not at.exception, at.exception
    assert metric(at, "Safety buffer") == "$500.00"
    again = run(FORECAST)
    again.selectbox[0].set_value("synthetic-B").run()
    assert metric(again, "Safety buffer") == "$500.00"


def test_forecast_page_can_switch_the_spending_baseline(isolated: Path) -> None:
    at = run(FORECAST)
    at.selectbox[0].set_value("synthetic-B").run()
    assert "average for each weekday" in page_text(at)
    at.selectbox[1].set_value("recent").run()
    assert not at.exception, at.exception
    assert "average of the last 28 days" in page_text(at)


def test_forecast_page_shows_what_is_in_everyday_spending(isolated: Path) -> None:
    at = run(FORECAST)
    at.selectbox[0].set_value("synthetic-B").run()
    assert not at.exception, at.exception
    assert "adds these up over the weekdays" in page_text(at)
    tables = [d.value for d in at.dataframe if "Per week" in d.value.columns]
    assert tables and "All types" in set(tables[0]["Type"])


def test_forecast_page_lists_the_big_one_time_events_it_leaves_out(isolated: Path) -> None:
    at = run(FORECAST)
    at.selectbox[0].set_value("synthetic-B").run()
    assert not at.exception, at.exception
    text = page_text(at)
    assert "at least $500 and at least 5 times your typical row" in text  # the explanation
    events = [
        d.value for d in at.dataframe if list(d.value.columns) == ["Date", "Type", "Amount ($)"]
    ]
    assert events or "No big one-time rows in the last 13 weeks" in text


def insert_rows(db: Path, rows: list[tuple[str, int, str, str]]) -> None:
    from lookahead.db import connect

    conn = connect(db)
    with conn:
        for n, (day, cents, description, sub) in enumerate(rows):
            conn.execute(
                "INSERT INTO transactions (account, posted_date, amount_cents, description,"
                " sub_description, balance_after_cents, fingerprint, source_file, imported_at)"
                " VALUES ('synthetic-B', ?, ?, ?, ?, 0, ?, 'f', 'x')",
                (day, cents, description, sub, f"planted{n}"),
            )
    conn.close()


def test_forecast_page_says_what_keeps_coming_is_drawn_and_lists_what_is_not_placed(
    isolated: Path,
) -> None:
    run(FORECAST).selectbox[0].set_value("synthetic-B").run()  # builds the demo database
    yoga = [
        (
            (date(2026, 7, 2) + timedelta(weeks=k)).isoformat(),
            -2500,
            "pos purchase",
            "Apos Studio Yoga #12     Montr ",
        )
        for k in range(13)
    ]  # weekly card purchases: (a)
    big = [(d, c, "deposit", "Atelier Photo Rive ") for d, c in
           (("2026-06-20", 400000), ("2026-08-04", 350000), ("2026-09-08", 420000))]  # fmt: skip
    insert_rows(isolated / "demo.db", yoga + big)
    at = run(FORECAST)
    at.selectbox[0].set_value("synthetic-B").run()
    assert not at.exception, at.exception
    text = page_text(at)
    assert "1 recurring-size deposit" in text and "drawn as random arrivals" in text
    assert "Recurring series not placed:" in text and "weekly card purchases" in text
    assert "never drawn" not in text and "not repeated in the forecast" not in text


def test_the_transactions_page_refreshes_an_older_saved_copy_too(isolated: Path) -> None:
    from lookahead.db import connect
    from lookahead.recurring_store import cache_current

    first = run(RECURRING)  # builds the demo database and the saved series
    first.selectbox[0].set_value("synthetic-B").run()
    conn = connect(isolated / "demo.db")
    with conn:  # as if the saved copy came from an older version of the code
        conn.execute("UPDATE recurring_cache_info SET version = -1")
    assert not cache_current(conn, "synthetic-B")
    conn.close()
    page = run(TRANSACTIONS)
    page.selectbox[0].set_value("synthetic-B").run()
    assert not page.exception, page.exception
    conn = connect(isolated / "demo.db")
    assert cache_current(conn, "synthetic-B")
    conn.close()


def test_forecast_page_shows_the_shortfall_probability_plainly(isolated: Path) -> None:
    at = run(FORECAST)
    at.selectbox[0].set_value("synthetic-B").run()
    assert not at.exception, at.exception
    text = page_text(at)
    assert "below your" in text  # the callout sentence
    assert any("of 500 simulated futures" in str(m.delta) for m in at.metric)  # the card note
    assert "without irregular deposits" in text
    chance = metric(at, "Chance below buffer")
    assert chance.endswith("%") and 0 <= float(chance.rstrip("%")) <= 100
    assert metric(at, "Chance below $0").endswith("%")
    assert "Simulated futures:" in text and "not rescaled" in text


def test_forecast_page_asks_for_a_planned_deposit_only_when_large_deposits_were_seen(
    isolated: Path,
) -> None:
    from lookahead.db import connect

    sentence = (
        "You sometimes receive large deposits. If you expect one, add it as a planned deposit."
    )
    without = run(FORECAST)  # also builds the demo database
    without.selectbox[0].set_value("synthetic-B").run()
    assert not without.exception, without.exception
    assert sentence not in page_text(without)
    conn = connect(isolated / "demo.db")
    with conn:  # a large deposit that nothing paid back out
        conn.execute(
            "INSERT INTO transactions (account, posted_date, amount_cents, description,"
            " sub_description, balance_after_cents, fingerprint, source_file, imported_at)"
            " VALUES ('synthetic-B', '2026-09-10', 1500000, 'credit memo', 'Family ', 0,"
            " 'bigdep1', 'f', 'x')"
        )
    conn.close()
    with_deposit = run(FORECAST)
    with_deposit.selectbox[0].set_value("synthetic-B").run()
    assert not with_deposit.exception, with_deposit.exception
    assert sentence in page_text(with_deposit)
    wanted = ["Date", "Type", "Amount ($)", "What"]  # the big events table, not the deposit weeks
    events = [d.value for d in with_deposit.dataframe if list(d.value.columns) == wanted]
    assert events and any("Large deposit" in w for w in events[0]["What"])


def add_planned_item(at: AppTest, day: date, direction: str, dollars: float, what: str) -> None:
    at.date_input(key="planned_date").set_value(day)
    at.radio(key="planned_direction").set_value(direction)
    at.number_input(key="planned_amount").set_value(dollars)
    at.text_input(key="planned_description").set_value(what)
    button(at, "Add planned item").click().run()


def test_a_planned_payment_can_be_added_and_shows_in_the_forecast_as_entered(
    isolated: Path,
) -> None:
    at = run(FORECAST)
    at.selectbox[0].set_value("synthetic-B").run()
    day = at.date_input(key="planned_date").value  # the default is the first forecast day
    add_planned_item(at, day, "Money out", 500.0, "Concert tickets")
    assert not at.exception, at.exception
    planned = next(d.value for d in at.dataframe if "Entered on" in d.value.columns)
    assert list(planned["What"]) == ["Concert tickets"]
    assert list(planned["Amount ($)"]) == [-500.0] and list(planned["In this forecast"]) == ["yes"]
    placed = next(d.value for d in at.dataframe if "Why" in d.value.columns)
    row = placed[placed["Name"] == "Concert tickets"]
    assert list(row["Based on"]) == ["entered"] and list(row["Amount ($)"]) == [-500.0]


def test_a_planned_deposit_is_money_in(isolated: Path) -> None:
    at = run(FORECAST)
    at.selectbox[0].set_value("synthetic-B").run()
    day = at.date_input(key="planned_date").value
    add_planned_item(at, day, "Money in", 2000.0, "Family, for the term")
    planned = next(d.value for d in at.dataframe if "Entered on" in d.value.columns)
    assert list(planned["Amount ($)"]) == [2000.0]


def test_a_planned_item_can_be_removed(isolated: Path) -> None:
    at = run(FORECAST)
    at.selectbox[0].set_value("synthetic-B").run()
    day = at.date_input(key="planned_date").value
    add_planned_item(at, day, "Money out", 500.0, "Concert tickets")
    button(at, "Remove planned item").click().run()
    assert not at.exception, at.exception
    assert not [d for d in at.dataframe if "Entered on" in d.value.columns]
    assert "No planned items" in page_text(at)


def test_a_planned_item_with_no_description_is_refused(isolated: Path) -> None:
    at = run(FORECAST)
    at.selectbox[0].set_value("synthetic-B").run()
    day = at.date_input(key="planned_date").value
    add_planned_item(at, day, "Money out", 500.0, "   ")
    assert "Could not save" in " ".join(str(w.value) for w in at.warning)
    assert not [d for d in at.dataframe if "Entered on" in d.value.columns]


def test_forecast_page_shows_whats_in_irregular_deposits_week_by_week(isolated: Path) -> None:
    at = run(FORECAST)
    at.selectbox[0].set_value("synthetic-C").run()  # a persona that receives deposits
    assert not at.exception, at.exception
    assert "picks one of the weeks below at random" in page_text(at)
    tables = [
        d.value for d in at.dataframe if list(d.value.columns)[:2] == ["Week", "In the stream ($)"]
    ]
    assert tables and 1 <= len(tables[0]) <= 13
    assert list(tables[0].columns) == ["Week", "In the stream ($)", "What", "Set aside"]


# --- What if? A conditional scenario on the Forecast page ---


def scenario_page() -> AppTest:
    at = run(FORECAST)
    at.selectbox[0].set_value("synthetic-B").run()
    assert not at.exception, at.exception
    return at


def choose(at: AppTest, *options: str) -> None:
    """Press what-if pills (the pills hold a list of the chosen options)."""
    at.pills(key="wi_pills").set_value(list(options)).run()
    assert not at.exception, at.exception


def panel_pair(text: str, label_start: str) -> tuple[str, str]:
    """The `before` and `after` shown in the result panel for one row."""
    found = re.search(
        rf"{re.escape(label_start)}[^<]*</span>.*?Before</span><span[^>]*>([^<]*)</span>"
        r".*?After</span><span[^>]*>([^<]*)</span>",
        text,
        re.DOTALL,
    )
    assert found, label_start
    return found.group(1), found.group(2)


def test_the_what_if_section_waits_until_something_is_changed(isolated: Path) -> None:
    at = scenario_page()
    assert "Choose something above to see what would happen" in page_text(at)
    assert "Conditional scenario" not in page_text(at)


def test_no_other_money_expected_is_a_scenario_control(isolated: Path) -> None:
    at = scenario_page()
    choose(at, "No other money coming")
    text = page_text(at)
    assert "Conditional scenario" in text and "not a forecast of what will happen" in text
    assert "No other money expected" in text
    for label in (
        "Chance below buffer",
        "Lowest expected balance",
        "Chance below $0",
        "Balance on",
    ):
        assert panel_pair(text, label)


def test_spending_less_by_a_percent_improves_the_scenario_metrics(isolated: Path) -> None:
    at = scenario_page()
    choose(at, "Spend less")
    at.radio(key="wi_spend_mode").set_value("By a percent").run()
    at.number_input(key="wi_spend_value").set_value(30.0).run()
    assert not at.exception, at.exception
    text = page_text(at)
    before, after = (
        float(v.replace("−", "-").replace("$", "").replace(",", ""))
        for v in panel_pair(text, "Balance on")
    )
    assert after > before  # spending less leaves more on the last day
    assert "lower by 30 percent" in text


def test_a_bad_scenario_is_explained_not_run(isolated: Path) -> None:
    at = scenario_page()
    choose(at, "Spend less")
    at.radio(key="wi_spend_mode").set_value("By a percent").run()
    at.number_input(key="wi_spend_value").set_value(0.0).run()  # a cut of nothing
    assert not at.exception, at.exception
    assert "Could not run the scenario" in " ".join(str(w.value) for w in at.warning)
    assert "Conditional scenario" not in page_text(at)


def test_a_purchase_added_in_a_scenario_is_not_saved(isolated: Path) -> None:
    at = scenario_page()
    choose(at, "Add a purchase")
    at.number_input(key="wi_extra_amount").set_value(500.0).run()
    at.text_input(key="wi_extra_what").set_value("Laptop repair").run()
    assert not at.exception, at.exception
    assert "Laptop repair" in page_text(at) and "this scenario only" in page_text(at)
    assert "No planned items" in page_text(at)  # nothing was saved to the planned items


def test_delaying_money_in_and_moving_a_payment_are_scenario_controls(isolated: Path) -> None:
    at = scenario_page()
    choose(at, "Money arrives late", "Move a bill")
    at.number_input(key="wi_delay").set_value(10).run()
    assert not at.exception, at.exception
    assert "10 days later" in page_text(at)
    picks = at.selectbox(key="wi_move_pick").options
    assert len(picks) >= 2  # "Don't move anything" and at least one placed payment
    at.selectbox(key="wi_move_pick").select_index(1).run()
    assert not at.exception, at.exception
    assert "A payment moved from" in page_text(at)


def test_review_page_escapes_the_merchant_name_it_shows(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A merchant name is bank text: it must not become markup."""
    import dataclasses

    import lookahead.labels as labels

    freeze_demo(isolated)
    real = labels.review_queue

    def hostile(conn, account, model=None):  # type: ignore[no-untyped-def]
        tasks = real(conn, account, model)
        return [dataclasses.replace(tasks[0], group="<script>alert(1)</script>"), *tasks[1:]]

    monkeypatch.setattr(labels, "review_queue", hostile)
    at = run(REVIEW)
    heading = next(str(m.value) for m in at.markdown if "<h2>" in str(m.value))
    assert "<script>" not in heading and "&lt;script&gt;" in heading


def test_review_page_has_the_top_bar_with_the_data_date(isolated: Path) -> None:
    freeze_demo(isolated)
    at = run(REVIEW)
    assert "Data to " in page_text(at) and "Label review" in page_text(at)


def test_to_check_page_has_the_top_bar_and_a_plain_table(isolated: Path) -> None:
    at = run(TO_CHECK)
    at.toggle[1].set_value(True).run()  # show every merchant
    text = page_text(at)
    assert "Data to " in text and 'aria-current="page">To check<' in text
    table = at.dataframe[0].value
    assert "Amount ($)" in table.columns  # the data keeps its names; the headers shown are plain


def test_the_comparison_chart_is_a_full_width_card_below_the_what_if_row(isolated: Path) -> None:
    at = scenario_page()
    assert len(at.get("plotly_chart")) == 1  # only the main chart before a scenario
    choose(at, "No other money coming")
    assert len(at.get("plotly_chart")) == 2  # the comparison chart is added, not folded away
    texts = [str(m.value) for m in at.markdown]
    heading = next(t for t in texts if "<h2" in t and "Original and with your change" in t)
    assert "With your change" in next(t for t in texts if "la-legend" in t and "Original" in t)
    assert "<h2" in heading  # a normal card heading, not a title inside the plot


# --- 3c: shortfall alerts on the Forecast page ---


def alert_episodes(tmp_path: Path, account: str) -> list:  # type: ignore[type-arg]
    from lookahead.alerts import episodes
    from lookahead.db import connect_readonly

    conn = connect_readonly(tmp_path / "demo.db")
    found = episodes(conn, account)
    conn.close()
    return found


def alert_page(account: str) -> AppTest:
    at = run(FORECAST)
    at.selectbox[0].set_value(account).run()
    assert not at.exception, at.exception
    return at


def test_a_shortfall_shows_an_alert_with_its_evidence_and_the_provisional_label(
    isolated: Path,
) -> None:
    at = alert_page("synthetic-C")
    text = page_text(at)
    assert "chosen on development data" in text
    assert "Possible shortfall:" in text  # the alert's own sentence
    [episode] = alert_episodes(isolated, "synthetic-C")
    assert episode.status == "open"
    evidence = next(e for e in at.expander if e.label == "Evidence for this alert")
    shown = " ".join(str(m.value) for m in evidence.markdown)
    for part in ("Lowest balance", "Largest payments before the low", "detected",
                 "Set aside, not forecast", "Data to", "Everyday spending"):  # fmt: skip
        assert part in shown, part


def test_a_calm_account_has_no_alert_and_says_so(isolated: Path) -> None:
    at = alert_page("synthetic-B")
    assert "No shortfall alert" in page_text(at)
    assert alert_episodes(isolated, "synthetic-B") == []
    assert not [e for e in at.expander if e.label == "Evidence for this alert"]


def test_the_callout_follows_the_alert_rule(isolated: Path) -> None:
    shortfall = " ".join(str(m.value) for m in alert_page("synthetic-C").markdown)
    calm = " ".join(str(m.value) for m in alert_page("synthetic-B").markdown)
    assert "Possible shortfall" in shortfall and "la-callout" in shortfall
    assert "On track" in calm


def test_looking_at_the_page_again_does_not_repeat_the_alert(isolated: Path) -> None:
    from lookahead.db import connect_readonly

    alert_page("synthetic-C")
    alert_page("synthetic-C")
    conn = connect_readonly(isolated / "demo.db")
    assert (
        conn.execute("SELECT COUNT(*) FROM alert_events WHERE account = 'synthetic-C'").fetchone()[
            0
        ]
        == 1
    )
    conn.close()


def test_an_alert_can_be_dismissed_and_brought_back(isolated: Path) -> None:
    at = alert_page("synthetic-C")
    button(at, "Dismiss this alert").click().run()
    assert not at.exception, at.exception
    assert [e.status for e in alert_episodes(isolated, "synthetic-C")] == ["dismissed"]
    assert "You dismissed this alert" in page_text(at)
    assert not [b for b in at.button if b.label == "Dismiss this alert"]
    button(at, "Bring it back").click().run()
    assert [e.status for e in alert_episodes(isolated, "synthetic-C")] == ["open"]


def test_past_episodes_are_listed(isolated: Path) -> None:
    from lookahead.alerts import dismiss
    from lookahead.db import connect

    alert_page("synthetic-C")
    [episode] = alert_episodes(isolated, "synthetic-C")
    conn = connect(isolated / "demo.db")
    dismiss(conn, "synthetic-C", episode.episode_id, date(2026, 10, 2))
    conn.close()
    at = run(FORECAST)
    at.selectbox[0].set_value("synthetic-C").run()
    text = page_text(at)
    assert "Earlier and dismissed alerts" in text and "Dismissed" in text


def test_review_page_warns_about_screenshots_only_for_my_data(isolated: Path) -> None:
    freeze_demo(isolated)
    at = run(REVIEW)
    assert "do not screenshot" not in page_text(at)  # synthetic text is safe to show


# --- Safe to spend (DECISIONS.md, 2026-10-11) ---


def on(path: Path, account: str) -> AppTest:
    at = run(path)
    at.selectbox[0].set_value(account).run()
    assert not at.exception, at.exception
    return at


def test_the_safe_to_spend_card_is_on_home_and_one_line_elsewhere(isolated: Path) -> None:
    """Polish batch 2-6 (his Q5 A): the full card on Home only; the Forecast and Budgets pages
    say it in one line with a link to Home."""
    home = on(HOME, "synthetic-B")
    afford = metric(home, "Everyday spending you can afford")
    usual = metric(home, "Your usual everyday spending")
    assert re.fullmatch(r"\$[\d,]+\+?/day", afford) or afford in (
        "No safe amount",
        "Plenty of room",
    )
    assert re.fullmatch(r"\$[\d,]+\.\d\d/day", usual)
    forecast = on(FORECAST, "synthetic-B")
    text = page_text(forecast)
    assert not [m for m in forecast.metric if m.label == "Everyday spending you can afford"]
    line = re.search(r'la-note">Safe to spend: (.*?) <a href="(\./[^"]*)" target="_self">See the '
                     r"card on Home →</a>", text)  # fmt: skip
    assert line is not None and line.group(2).startswith("./?")
    assert any(line.group(1) in str(m.value) for m in home.markdown)  # the card's sentence
    # one daily spend (polish batch 2): the banner's "about $X a day" is the card's usual figure
    banner = re.search(r"Everyday spending is about (\$[\d,]+\.\d\d) a day", text)
    assert banner is not None and usual == f"{banner.group(1)}/day"
    assert "We warn when more than 40 in 100 simulated futures dip below your buffer" in text
    if afford == "Plenty of room":  # far above the usual: the exact figure only in small print
        assert "Plenty of room: you could spend well above your usual" in page_text(home)
        assert re.search(r"Exact figure: about \$[\d,]+/day", page_text(home))
    budgets = on(APP / "pages" / "10_Budgets.py", "synthetic-B")
    assert re.search(r"Safe to spend, for all everyday spending \(not changed by budgets\): "
                     r".*See the card on Home →", page_text(budgets))  # fmt: skip
    assert not [m for m in budgets.metric if m.label == "Everyday spending you can afford"]


@pytest.mark.parametrize("account", ["synthetic-A", "synthetic-C"])
def test_no_safe_amount_shows_the_forecast_pages_dip(isolated: Path, account: str) -> None:
    """Polish batch 2-6 (his Q3 A): with no safe amount, Home's card shows the day the middle
    future first goes below the buffer (the Forecast warning's "around" day) and how far below
    the buffer its lowest point is: the buffer less the Forecast page's "Lowest expected
    balance", on the same day. Nothing new is worked out."""
    from app.theme import money

    home = on(HOME, account)
    assert metric(home, "Everyday spending you can afford") == "No safe amount"
    forecast = on(FORECAST, account)
    low = next(m for m in forecast.metric if m.label == "Lowest expected balance")
    low_day = str(low.delta).split(",")[0]
    buffer = int(metric(forecast, "Safety buffer").replace("$", "").replace(",", "").split(".")[0])
    low_cents = round(
        float(str(low.value).replace("−", "-").replace("$", "").replace(",", "")) * 100
    )
    gap = next(m for m in home.metric if m.label == "Below your buffer at the lowest")
    assert gap.value == money(buffer * 100 - low_cents)
    assert f"the middle future: {low.value} on {low_day}," in str(gap.delta)
    if account == "synthetic-A":  # starts below the buffer (polish batch 2-6b)
        assert metric(home, "Possible shortfall") == "Below your buffer now"
        assert not [m for m in home.metric if m.label == "Possible shortfall from"]
    else:
        day = metric(home, "Possible shortfall from")
        assert f"around <strong>{day}</strong>" in page_text(forecast)
        # one day for the dip in the card: the sentence names its window, not a day of its own
        assert ("more than 1 in 5 simulated futures go below your &#36;200 buffer in the next 30 "
                "days.") in page_text(home)  # fmt: skip
        assert "even with no everyday spending." not in page_text(home)
    assert "$-" not in page_text(home) and "No safe amount" in page_text(forecast)


def test_with_a_safe_amount_the_card_shows_no_dip(isolated: Path) -> None:
    home = on(HOME, "synthetic-B")
    assert metric(home, "Everyday spending you can afford") != "No safe amount"
    labels = {m.label for m in home.metric}
    assert not labels & {"Possible shortfall from", "Below your buffer at the lowest"}


def test_home_page_shows_safe_to_spend(isolated: Path) -> None:
    at = run(HOME)
    at.selectbox[0].set_value("synthetic-B").run()
    assert not at.exception, at.exception
    assert "Safe to spend" in page_text(at)
    assert metric(at, "Your usual everyday spending").endswith("/day")


def test_home_counts_the_recurring_payments_found_and_confirmed_without_saving(
    isolated: Path,
) -> None:
    """Home shows "N found · M confirmed" from the first visit (before the Recurring page has
    saved anything), links it to Recurring, and writes nothing to the database."""
    import hashlib
    import sqlite3

    from lookahead.recurring_store import load_series, refresh

    at = run(HOME)
    at.selectbox[0].set_value("synthetic-C").run()
    assert not at.exception, at.exception
    db = isolated / "demo.db"
    before = hashlib.sha256(db.read_bytes()).hexdigest()
    at.run()
    assert hashlib.sha256(db.read_bytes()).hexdigest() == before  # Home saved nothing
    conn = sqlite3.connect(db)
    assert load_series(conn, "synthetic-C") == []  # nothing saved by the Recurring page yet
    found = [s for s in refresh(conn, "synthetic-C") if s.status != "rejected"]
    conn.close()
    assert found  # the made-up account has recurring payments
    text = page_text(at)
    assert f"{len(found)} found · 0 confirmed" in text
    assert re.search(r'href="Recurring\?[^"]*account=synthetic-C', text)


def test_the_forecast_what_if_box_links_to_the_plan_calculator(isolated: Path) -> None:
    """Polish batch 2-2: each of the two what-if tools points to the other."""
    at = run(FORECAST)
    at.selectbox[0].set_value("synthetic-B").run()
    assert not at.exception, at.exception
    text = page_text(at)
    assert "Try a change on the simulated futures" in text
    assert re.search(r'<a href="Scenario[^"]*" target="_self">Plan calculator</a>', text)
