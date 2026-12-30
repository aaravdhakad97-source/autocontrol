"""Where the engine keeps its data, and the warning for the Microsoft Store Python.

Windows redirects what the Store Python writes under AppData into the app's private storage,
which is deleted when the app is reset or uninstalled, so data must not end up there unnoticed.
"""
from __future__ import annotations

from pathlib import Path

from app.config import data_dir_at_risk, pick_data_dir


def _layout(tmp_path: Path) -> dict[str, Path]:
    return {
        "engine": tmp_path / "OneDrive" / "Documents" / "repo" / "engine",
        "plain_engine": tmp_path / "code" / "repo" / "engine",
        "local": tmp_path / "AppData" / "Local",
        "roaming": tmp_path / "AppData" / "Roaming",
        "home": tmp_path / "home",
    }


def test_explicit_folder_always_wins(tmp_path):
    p = _layout(tmp_path)
    chosen = pick_data_dir(str(tmp_path / "mine"), engine_dir=p["engine"], windows=True,
                           local_appdata=str(p["local"]), store_python=True, home=p["home"])
    assert chosen == tmp_path / "mine"


def test_repo_elsewhere_keeps_data_next_to_the_engine(tmp_path):  # pytest names tmp_path after the test
    p = _layout(tmp_path)
    for windows in (True, False):
        chosen = pick_data_dir("", engine_dir=p["plain_engine"], windows=windows,
                               local_appdata=str(p["local"]), store_python=False, home=p["home"])
        assert chosen == p["plain_engine"] / "data"


def test_onedrive_repo_on_regular_python_uses_local_appdata(tmp_path):
    p = _layout(tmp_path)
    chosen = pick_data_dir("", engine_dir=p["engine"], windows=True,
                           local_appdata=str(p["local"]), store_python=False, home=p["home"])
    assert chosen == p["local"] / "master-engine" / "data"


def test_onedrive_repo_on_store_python_uses_the_home_folder(tmp_path):
    p = _layout(tmp_path)
    chosen = pick_data_dir("", engine_dir=p["engine"], windows=True,
                           local_appdata=str(p["local"]), store_python=True, home=p["home"])
    assert chosen == p["home"] / "LumiskData"
    assert not data_dir_at_risk(chosen, store_python=True, local_appdata=str(p["local"]),
                                appdata=str(p["roaming"]))


def test_existing_store_python_data_stays_put_and_is_flagged(tmp_path):
    p = _layout(tmp_path)
    legacy = p["local"] / "master-engine" / "data"
    legacy.mkdir(parents=True)
    (legacy / "engine.db").write_bytes(b"")
    chosen = pick_data_dir("", engine_dir=p["engine"], windows=True,
                           local_appdata=str(p["local"]), store_python=True, home=p["home"])
    assert chosen == legacy  # never switch to an empty database behind the user's back
    assert data_dir_at_risk(chosen, store_python=True, local_appdata=str(p["local"]), appdata=str(p["roaming"]))


def test_risk_check(tmp_path):
    p = _layout(tmp_path)
    kw = {"local_appdata": str(p["local"]), "appdata": str(p["roaming"])}
    inside_local = p["local"] / "Packages" / "PythonSoftwareFoundation.Python.3.13_x" / "LocalCache" / "data"
    assert data_dir_at_risk(inside_local, store_python=True, **kw)
    assert data_dir_at_risk(p["roaming"] / "lumisk", store_python=True, **kw)
    assert not data_dir_at_risk(p["local"] / "Temp" / "engine-test-1", store_python=True, **kw)
    assert not data_dir_at_risk(p["home"] / "LumiskData", store_python=True, **kw)
    # A regular Python writes where it says, so AppData is fine there.
    assert not data_dir_at_risk(inside_local, store_python=False, **kw)
    # A sibling folder whose name merely starts the same is not inside.
    assert not data_dir_at_risk(tmp_path / "AppData" / "LocalBackup", store_python=True, **kw)
