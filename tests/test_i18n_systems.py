"""On a Mac and on Linux the texts say nothing about Windows, and on a Mac they name its keys."""
import json
import os
import re

import pytest

from engine import i18n

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# True on every system: a code page is called that everywhere, and what only Windows measures.
# The web view texts are only ever shown on Windows.
NAMES_WINDOWS = {"engine.model_loader.code_page", "engine.resources.not_windows",
                 "engine.resources.no_gpu_counters", "engine.resources.no_counters"}


def _texts(entry):
    return list(entry.values()) if isinstance(entry, dict) else [entry]


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    i18n._catalogues.clear()
    yield
    i18n._catalogues.clear()


@pytest.mark.parametrize("system", ["darwin", "linux"])
@pytest.mark.parametrize("lang", list(i18n.LANGUAGES))
def test_no_text_names_windows(system, lang, monkeypatch):
    monkeypatch.setenv(i18n.WORDS_ENV, system)
    names = re.compile(r"Windows|Explorer|Проводник|Program Files|C:\\|\.exe\b|\.bat\b|WebView2|\bPC\b")
    left = {key: text for key, entry in i18n.catalogue(lang).items() for text in _texts(entry)
            if names.search(text) and key not in NAMES_WINDOWS and not key.startswith("engine.app.webview.")}
    assert left == {}


@pytest.mark.parametrize("lang", list(i18n.LANGUAGES))
def test_every_rule_is_used(lang, monkeypatch):
    """A text that was reworded leaves a rule behind that does nothing."""
    monkeypatch.setenv(i18n.WORDS_ENV, "win32")
    texts = [text for entry in i18n.catalogue(lang).values() for text in _texts(entry)]
    with open(os.path.join(ROOT, "ui", "locales", "systems.json"), encoding="utf-8") as handle:
        rules = json.load(handle)[lang]
    for old, new in rules:
        assert any(old in text for text in texts), old
        texts = [text.replace(old, new) for text in texts]


def test_a_mac_names_its_own_keys(monkeypatch):
    monkeypatch.setenv(i18n.WORDS_ENV, "darwin")
    assert i18n.t("chrome.open_tip") == "Open model (⌘O)"
    assert i18n.t("chrome.console_tip") == "Show activity log (⌃`)"
    assert i18n.t("diag.save_report_tip").endswith("(⇧⌘S)")
    assert i18n.t("app.keys.key.alt_drag") == "⌥ drag"
    assert not [k for k, v in i18n.catalogue("en").items() for text in _texts(v) if re.search(r"\b(Ctrl|Alt)\+", text)]


def test_windows_keeps_its_texts_as_written(monkeypatch):
    monkeypatch.setenv(i18n.WORDS_ENV, "win32")
    with open(os.path.join(ROOT, "ui", "locales", "en.json"), encoding="utf-8") as handle:
        assert i18n.catalogue("en") == json.load(handle)
