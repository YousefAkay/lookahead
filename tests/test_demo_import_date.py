"""Polish audit item 17: on the demo, "last import" is the demo's own "today" (the day after its
data ends), not the real date the demo database happened to be built."""

import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.slow
def test_the_demo_shows_its_own_import_date(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from streamlit.testing.v1 import AppTest

    from lookahead.demo import build_demo_db

    shutil.copytree(ROOT / "data" / "synthetic", tmp_path / "synthetic")
    build_demo_db(tmp_path / "demo.db", tmp_path / "synthetic")
    monkeypatch.setenv("LOOKAHEAD_DEMO", "1")
    monkeypatch.setenv("LOOKAHEAD_SYNTHETIC_DIR", str(tmp_path / "synthetic"))
    monkeypatch.setenv("LOOKAHEAD_DEMO_DB", str(tmp_path / "demo.db"))
    monkeypatch.setenv("LOOKAHEAD_PRIVATE_DB", str(tmp_path / "private" / "missing.db"))
    at = AppTest.from_file(str(ROOT / "app" / "pages" / "1_Transactions.py"),
                           default_timeout=300).run()  # fmt: skip
    assert not at.exception, at.exception
    text = " ".join(str(m.value) for m in at.markdown)
    assert "to Oct 1, 2026 · last import Oct 2, 2026" in text  # synthetic-C's data ends Oct 1
