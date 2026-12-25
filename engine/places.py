"""
Where Meshwright keeps its own files: settings, the models it can bring back after a
crash, pictures for the Open dialog, the web view's profile.

    Windows   %LOCALAPPDATA%\\Meshwright
    macOS     ~/Library/Application Support/Meshwright
    Linux     $XDG_DATA_HOME/Meshwright, usually ~/.local/share/Meshwright

LOCALAPPDATA is followed on every system when it is set, so the tests and a second copy
can be sent somewhere else with it.

This module imports nothing but the standard library.
"""
import contextlib
import os
import sys


def base() -> str:
    """The folder that holds Meshwright's own folder."""
    told = os.environ.get("LOCALAPPDATA")
    if told:
        return told
    home = os.path.expanduser("~")
    # Run from source on a Mac or on Linux, Meshwright used to write to ~/Meshwright. What is
    # there can be the only copy of someone's unsaved work, so a folder in use stays in use.
    if os.path.isdir(os.path.join(home, "Meshwright", "sessions")):
        return home
    if sys.platform == "darwin":
        return os.path.join(home, "Library", "Application Support")
    if sys.platform != "win32":
        data = os.environ.get("XDG_DATA_HOME", "")
        return data if os.path.isabs(data) else os.path.join(home, ".local", "share")
    return home


def own_folder(*parts: str) -> str:
    """A folder of Meshwright's own, made if it is not there yet, that no other account can look in."""
    own = os.path.join(base(), "Meshwright")
    folder = os.path.join(own, *parts)
    os.makedirs(folder, exist_ok=True)
    # %LOCALAPPDATA% is private by itself. Elsewhere a home folder is often open to read, and this
    # one holds the password of the inbox (engine/inbox.py) and copies of the person's models.
    if os.name != "nt" and os.stat(own).st_mode & 0o077:
        with contextlib.suppress(OSError):                  # a disk without permissions: nothing to set
            os.chmod(own, 0o700)
    return folder


def hold(name: str):
    """
    The hold on `name`, for one Meshwright process at a time: an open file, or None while
    another has it. Closing the file lets go, and so does the end of the process, however it
    ends. Only on a Mac and on Linux (Windows has mutexes); an OSError where it cannot be told.
    """
    import fcntl
    handle = open(os.path.join(own_folder("holds"), name), "a")  # noqa: SIM115 - open for as long as it is held
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return None
    except OSError:
        handle.close()
        raise
    return handle
