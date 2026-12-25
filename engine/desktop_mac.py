"""
Meshwright's window on a Mac: its menu bar, models opened from Finder, its icon in the Dock.

pywebview brings a menu bar of its own with Edit and View, where Edit has no Undo and nothing
opens or saves a model. This puts Meshwright's in its place, with the keys a Mac uses. A menu
item presses the key the page knows (ui/js/app.js, "keyboard shortcuts"), so what a key does
is decided there and nowhere else. The page sees a key first, and only one it leaves alone
reaches the menu, so nothing is done twice.

Only imported on a Mac. AppKit comes with pywebview there.
"""
import json
import threading

import AppKit
import Foundation
import objc
from PyObjCTools import AppHelper

from engine import i18n

_CMD, _SHIFT, _CTRL = (AppKit.NSEventModifierFlagCommand, AppKit.NSEventModifierFlagShift,
                       AppKit.NSEventModifierFlagControl)

# (words, key on the menu, its modifiers, what it does). What it does is a key for the page, or
# with a colon, something every Mac program can do. None is a line between two groups.
MENUS = (
    ("menu.file", (
        ("menu.new_tab", "n", _CMD, "n"),
        ("menu.open", "o", _CMD, "o"),
        None,
        ("menu.close_tab", "w", _CMD, "w"),
        None,
        ("menu.export", "s", _CMD, "s"),
        ("menu.report", "s", _CMD | _SHIFT, "shift+s"),
    )),
    ("menu.edit", (
        ("menu.undo", "z", _CMD, "z"),
        ("menu.redo", "z", _CMD | _SHIFT, "shift+z"),
        None,
        ("menu.cut", "x", _CMD, "cut:"),
        ("menu.copy", "c", _CMD, "copy:"),
        ("menu.paste", "v", _CMD, "paste:"),
        ("menu.select_all", "a", _CMD, "selectAll:"),
    )),
    ("menu.model", (
        ("menu.repair", "r", _CMD, "r"),
        ("menu.reanalyse", "u", _CMD, "u"),
    )),
    ("menu.view", (
        ("menu.console", "`", _CTRL, "`"),
        ("menu.full_screen", "f", _CMD | _CTRL, "toggleFullScreen:"),
    )),
    ("menu.window", (
        ("menu.minimize", "m", _CMD, "performMiniaturize:"),
        ("menu.zoom", "", 0, "performZoom:"),
    )),
    ("menu.help", (
        ("menu.guide", "?", _CMD, "?"),
    )),
)

# Undo while typing belongs to the box being typed in; everything else goes to the page as a key.
_PRESS = """(function (key, shift) {
    const at = document.activeElement || document.body;
    const typing = at.isContentEditable || at.tagName === 'TEXTAREA' || (at.tagName === 'INPUT'
        && !['checkbox', 'radio', 'range', 'button'].includes(at.type));
    if (typing && key === 'z') { document.execCommand(shift ? 'redo' : 'undo'); return; }
    at.dispatchEvent(new KeyboardEvent('keydown', { key: key, shiftKey: shift, metaKey: key !== '?',
        bubbles: true, cancelable: true }));
})"""


def press(action: str) -> str:
    """The script that presses `action` ("o", "shift+s") in the page."""
    shift, _, key = action.rpartition("+")
    return f"{_PRESS}({json.dumps(key)}, {json.dumps(bool(shift))});"


class _Menu(AppKit.NSObject):
    """The target of the menu items that are keys for the page."""

    def initWithWindow_(self, window):
        self = objc.super(_Menu, self).init()
        self.window = window
        return self

    def press_(self, item):
        script = press(str(item.representedObject()))
        # Not here: the page answers through this thread, which would be waiting for the answer.
        threading.Thread(target=self.window.run_js, args=(script,), daemon=True).start()


_kept = {}                      # AppKit does not hold on to a menu's target or a delegate


def _item(menu, words, key, modifiers, action, target):
    item = menu.addItemWithTitle_action_keyEquivalent_(
        i18n.t(words), action if action.endswith(":") else "press:", key)
    if key:
        item.setKeyEquivalentModifierMask_(modifiers)
    if not action.endswith(":"):
        item.setTarget_(target)
        item.setRepresentedObject_(action)


def menu_bar(target):
    """The whole menu bar: Meshwright's own menu, then MENUS."""
    bar = AppKit.NSMenu.alloc().init()

    def add(title):
        menu = AppKit.NSMenu.alloc().initWithTitle_(title)
        holder = AppKit.NSMenuItem.alloc().init()
        holder.setSubmenu_(menu)
        bar.addItem_(holder)
        return menu

    app = add("Meshwright")
    _item(app, "menu.about", "", 0, "orderFrontStandardAboutPanel:", target)
    app.addItem_(AppKit.NSMenuItem.separatorItem())
    _item(app, "menu.hide", "h", _CMD, "hide:", target)
    _item(app, "menu.hide_others", "h", _CMD | AppKit.NSEventModifierFlagOption, "hideOtherApplications:", target)
    _item(app, "menu.show_all", "", 0, "unhideAllApplications:", target)
    app.addItem_(AppKit.NSMenuItem.separatorItem())
    _item(app, "menu.quit", "q", _CMD, "terminate:", target)
    for words, items in MENUS:
        menu = add(i18n.t(words))
        for item in items:
            if item is None:
                menu.addItem_(AppKit.NSMenuItem.separatorItem())
            else:
                _item(menu, *item, target)
        if words == "menu.window":
            AppKit.NSApplication.sharedApplication().setWindowsMenu_(menu)
    return bar


def bring_forward() -> None:
    AppHelper.callAfter(AppKit.NSApplication.sharedApplication().activateIgnoringOtherApps_, True)


def set_up(window, icon: str, on_open) -> None:
    """
    Before webview.start(): Meshwright's menu bar and icon once the window is there, the window
    back where it was, and `on_open(paths)` for models opened from Finder or dropped on the Dock.
    """
    app = AppKit.NSApplication.sharedApplication()
    # A name for the menu bar when it runs from source, where the program is Python.
    info = Foundation.NSBundle.mainBundle().infoDictionary()
    info.setdefault("CFBundleName", "Meshwright")
    target = _kept["menu"] = _Menu.alloc().initWithWindow_(window)

    def shown():
        def dress():
            app.setMainMenu_(menu_bar(target))
            image = AppKit.NSImage.alloc().initWithContentsOfFile_(icon)
            if image is not None and not Foundation.NSBundle.mainBundle().bundlePath().endswith(".app"):
                app.setApplicationIconImage_(image)
        AppHelper.callAfter(dress)

    def before_show():
        # AppKit keeps the place itself, and moves it onto a screen that is still there.
        window.native.setFrameAutosaveName_("Meshwright")

    window.events.shown += shown
    window.events.before_show += before_show

    from webview.platforms.cocoa import BrowserView

    def application_openURLs_(self, _app, urls):
        on_open([str(url.path()) for url in urls if url.isFileURL()])

    objc.classAddMethods(BrowserView.AppDelegate, [objc.selector(
        application_openURLs_, selector=b"application:openURLs:", signature=b"v@:@@")])


def forget_pages(seconds: float = 3.0) -> bool:
    """
    Drop the copies WebKit kept of this program's page. It keeps them in ~/Library/Caches, not
    in the folder the app chose, and by address: those of other addresses are left alone, and so
    is what the panels remember. Called before the window is there. True when it was done in time.
    """
    import WebKit

    store = WebKit.WKWebsiteDataStore.defaultDataStore()
    kinds = Foundation.NSSet.setWithArray_([WebKit.WKWebsiteDataTypeDiskCache, WebKit.WKWebsiteDataTypeMemoryCache])
    done = threading.Event()

    def found(records):
        ours = [r for r in records if r.displayName() in ("127.0.0.1", "localhost")]
        store.removeDataOfTypes_forDataRecords_completionHandler_(kinds, ours, done.set)
    store.fetchDataRecordsOfTypes_completionHandler_(kinds, found)
    until = Foundation.NSDate.dateWithTimeIntervalSinceNow_(seconds)
    while not done.is_set() and until.timeIntervalSinceNow() > 0:       # WebKit answers on this very thread
        Foundation.NSRunLoop.currentRunLoop().runMode_beforeDate_(
            Foundation.NSDefaultRunLoopMode, Foundation.NSDate.dateWithTimeIntervalSinceNow_(0.05))
    return done.is_set()
