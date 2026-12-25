"""
After an update the window runs the new page files, not cached copies of the old ones.

The web view's profile is kept between runs so the panels remember their choices, and
the HTTP cache is kept with it. The local server sends no caching instructions, so a
script seen last week could be treated as fresh: a test window ran the new index.html
with the old colour.js, and the new controls did nothing.
"""
import os
import sys
import time

import pytest

import app
from engine import desktop

cleared = []


@pytest.fixture(autouse=True)
def webkit(monkeypatch):
    """On a Mac and on Linux the copies are elsewhere: asked for here, not dropped from the tester's own."""
    cleared.clear()
    if sys.platform == "darwin":
        from engine import desktop_mac as desktop_here
    elif sys.platform != "win32":
        from engine import desktop_linux as desktop_here
    else:
        return
    monkeypatch.setattr(desktop_here, "forget_pages", lambda: cleared.append(True) or True)


def _profile(tmp_path):
    storage = tmp_path / "webview"
    for parts in app._PAGE_CACHES:
        folder = storage.joinpath(*parts)
        folder.mkdir(parents=True)
        (folder / "old-colour.js").write_text("stale")
    keep = storage / "EBWebView" / "Default" / "Local Storage"
    keep.mkdir(parents=True)
    (keep / "choices").write_text("the panels' choices")
    return storage, keep


def _ui(tmp_path):
    ui = tmp_path / "ui"
    (ui / "js").mkdir(parents=True)
    (ui / "index.html").write_text("<html>")
    (ui / "js" / "colour.js").write_text("new")
    return ui


def test_changed_page_files_clear_the_cache_and_keep_the_choices(tmp_path):
    storage, keep = _profile(tmp_path)
    ui = _ui(tmp_path)

    assert app._forget_stale_page_cache(str(storage), str(ui)) is True

    for parts in app._PAGE_CACHES:
        assert not storage.joinpath(*parts).exists(), parts
    assert (keep / "choices").read_text() == "the panels' choices", "remembered choices must survive"


def test_the_same_files_leave_the_cache_alone(tmp_path):
    storage, _ = _profile(tmp_path)
    ui = _ui(tmp_path)
    app._forget_stale_page_cache(str(storage), str(ui))
    cache = storage.joinpath(*app._PAGE_CACHES[0])
    cache.mkdir(parents=True)
    (cache / "fresh.js").write_text("cached this run")

    assert app._forget_stale_page_cache(str(storage), str(ui)) is False
    assert (cache / "fresh.js").exists(), "an unchanged page keeps its cache, so starting stays quick"


def test_an_edited_file_or_a_new_version_counts_as_changed(tmp_path, monkeypatch):
    storage, _ = _profile(tmp_path)
    ui = _ui(tmp_path)
    app._forget_stale_page_cache(str(storage), str(ui))
    before = app._page_files_stamp(str(ui))

    later = time.time() + 120
    os.utime(ui / "js" / "colour.js", (later, later))
    assert app._page_files_stamp(str(ui)) != before

    monkeypatch.setattr(app, "__version__", "99.0.0")
    assert app._page_files_stamp(str(ui)).startswith("99.0.0 ")


def test_a_missing_profile_is_not_an_error(tmp_path):
    ui = _ui(tmp_path)
    assert app._forget_stale_page_cache(str(tmp_path / "nothing-yet"), str(ui)) is True


@pytest.mark.skipif(sys.platform == "win32", reason="on Windows they are in the profile's folder")
def test_the_copies_kept_outside_the_profile_are_dropped_once(tmp_path):
    """WebKit's and Qt's are not in the app's own folder: a window from before an update kept the old page."""
    ui = _ui(tmp_path)
    storage = tmp_path / "webview"
    storage.mkdir()
    assert app._forget_stale_page_cache(str(storage), str(ui)) is True and cleared == [True]
    assert app._forget_stale_page_cache(str(storage), str(ui)) is False and cleared == [True]


def test_no_page_file_is_kept_by_the_web_view(tmp_path, monkeypatch):
    """Kept and asked about is not enough: the server says "not changed" to a file older than the copy,
    which is what putting an earlier version back, or a second copy of Meshwright, looks like."""
    from webview import http as pages

    monkeypatch.setattr(pages.bottle, "static_file", pages.bottle.static_file)     # put back afterwards
    (tmp_path / "app.js").write_text("new")
    assert "Cache-Control" not in pages.bottle.static_file("app.js", root=str(tmp_path)).headers
    desktop.serve_pages_afresh()
    desktop.serve_pages_afresh()                                                    # twice is once
    assert pages.bottle.static_file("app.js", root=str(tmp_path)).headers["Cache-Control"] == "no-store"
