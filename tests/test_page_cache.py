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
    """On a Mac the copies are WebKit's to drop: asked here, not done to the tester's own."""
    cleared.clear()
    if sys.platform == "darwin":
        from engine import desktop_mac
        monkeypatch.setattr(desktop_mac, "forget_pages", lambda: cleared.append(True) or True)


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


@pytest.mark.skipif(sys.platform != "darwin", reason="WebKit keeps the page's copies only on a Mac")
def test_on_a_mac_webkit_is_asked_to_drop_its_copies_once(tmp_path):
    """They are not in the app's own folder: a window from before an update kept the old page."""
    ui = _ui(tmp_path)
    storage = tmp_path / "webview"
    storage.mkdir()
    assert app._forget_stale_page_cache(str(storage), str(ui)) is True and cleared == [True]
    assert app._forget_stale_page_cache(str(storage), str(ui)) is False and cleared == [True]


def test_every_page_file_says_it_must_be_asked_for_again(tmp_path, monkeypatch):
    from webview import http as pages

    monkeypatch.setattr(pages.bottle, "static_file", pages.bottle.static_file)     # put back afterwards
    (tmp_path / "app.js").write_text("new")
    assert "Cache-Control" not in pages.bottle.static_file("app.js", root=str(tmp_path)).headers
    desktop.serve_pages_afresh()
    desktop.serve_pages_afresh()                                                    # twice is once
    assert pages.bottle.static_file("app.js", root=str(tmp_path)).headers["Cache-Control"] == "no-cache"
