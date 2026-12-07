"""The suite runs on the versions requirements.txt pins, and the demo server installs exactly those:
every line is an exact pin, and each installed package has its pinned version. Test and lint tools
are pinned the same way in requirements-dev.txt, which the demo server does not install; there is
one requirements file at the root for it to read (no pyproject.toml)."""

import re
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REQUIREMENTS = ROOT / "requirements.txt"
DEV = ROOT / "requirements-dev.txt"
DEV_TOOLS = {"pytest", "pytest-xdist", "ruff", "playwright"}
PIN = re.compile(r"([A-Za-z0-9_.-]+)==([A-Za-z0-9_.+-]+)")


def _pins(path: Path = REQUIREMENTS) -> dict[str, str]:
    lines = [line.split("#", 1)[0].strip() for line in path.read_text().splitlines()]
    lines = [line for line in lines if line and line != "-r requirements.txt"]
    assert all(PIN.fullmatch(line) for line in lines), "every requirement is an exact pin"
    return dict(line.split("==", 1) for line in lines)


def test_every_pinned_package_is_installed_at_its_pinned_version() -> None:
    wrong = {}
    for name, pinned in {**_pins(), **_pins(DEV)}.items():
        try:
            installed = version(name)
        except PackageNotFoundError:
            installed = "missing"
        if installed != pinned:
            wrong[name] = f"{installed} installed, {pinned} pinned"
    assert wrong == {}


def test_the_app_s_main_libraries_are_pinned() -> None:
    pins = {name.lower() for name in _pins()}
    assert {"pandas", "numpy", "streamlit", "plotly", "pyarrow"} <= pins


def test_the_demo_server_installs_no_test_or_lint_tools() -> None:
    app = {name.lower() for name in _pins()}
    dev = {name.lower() for name in _pins(DEV)}
    assert not app & DEV_TOOLS
    assert DEV_TOOLS <= dev and not app & dev  # each pinned once
    assert DEV.read_text().splitlines()[2] == "-r requirements.txt"


def test_one_requirements_file_for_the_demo_server() -> None:
    assert not (ROOT / "pyproject.toml").exists()  # Cloud would read it as a second one
    assert (ROOT / "ruff.toml").exists() and (ROOT / "pytest.ini").exists()
