from __future__ import annotations

import inspect
import sys


def test_logo_path_is_none_when_the_file_is_absent(tmp_path, monkeypatch):
    """The user drops the logo in themselves; the app must work before they do."""
    import wtr.gui.assets as assets
    monkeypatch.setattr(assets, "assets_dir", lambda: tmp_path)
    assert assets.logo_path() is None


def test_logo_path_finds_the_first_candidate_present(tmp_path, monkeypatch):
    import wtr.gui.assets as assets
    monkeypatch.setattr(assets, "assets_dir", lambda: tmp_path)
    (tmp_path / assets.LOGO_CANDIDATES[0]).write_bytes(b"\x89PNG\r\n\x1a\n")
    assert assets.logo_path() == tmp_path / assets.LOGO_CANDIDATES[0]


def test_logo_path_prefers_the_earliest_candidate_when_several_are_present(tmp_path, monkeypatch):
    """brand-logo.png -- the file the user actually supplied -- must win even if
    a stale contoso_logo.png (or another tolerated spelling) is also sitting
    in the folder. Written in reverse of LOGO_CANDIDATES order, so a pass
    here cannot be explained by creation-time coincidence."""
    import wtr.gui.assets as assets
    monkeypatch.setattr(assets, "assets_dir", lambda: tmp_path)
    for name in reversed(assets.LOGO_CANDIDATES):
        (tmp_path / name).write_bytes(b"\x89PNG\r\n\x1a\n")
    assert assets.logo_path() == tmp_path / assets.LOGO_CANDIDATES[0]


def test_logo_resolution_never_relies_on_directory_iteration_order():
    """iterdir()/glob() order differs by machine and filesystem, which would
    make the header depend on where the app happens to run. Resolution must
    check named candidates directly instead of listing the directory."""
    source = inspect.getsource(__import__("wtr.gui.assets", fromlist=["assets"]).logo_path)
    assert "iterdir" not in source
    assert "glob" not in source


def test_first_candidate_is_the_file_the_user_actually_supplied():
    """assets/brand-logo.png (committed at d58c682) must be tried first --
    everything else is a fallback for a future rename, not the primary name."""
    from wtr.gui import assets
    assert assets.LOGO_CANDIDATES[0] == "brand-logo.png"


def test_logo_path_finds_the_real_committed_logo():
    """No monkeypatching of assets_dir() here -- this proves the header will
    actually find the file the user supplied in this repo, not just a
    synthetic tmp_path stand-in."""
    from wtr.gui import assets
    found = assets.logo_path()
    assert found is not None
    assert found.name == "brand-logo.png"
    assert found.is_file()


def test_assets_dir_points_at_the_repos_assets_folder():
    from wtr.gui import assets
    assert (assets.assets_dir() / "brand-logo.png").is_file()


def test_assets_dir_resolves_under_meipass_when_frozen(tmp_path, monkeypatch):
    """PyInstaller unpacks data files under sys._MEIPASS, a temp directory
    that only exists in a frozen build -- not next to the source tree."""
    from wtr.gui import assets
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert assets.assets_dir() == tmp_path / "assets"
