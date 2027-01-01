"""
Shared filesystem locations both apps use — one AppData folder for all
persistent data (config, tokens, macros, custom assets, mod-install
markers), regardless of which folder either .exe happens to run from.
"""
import os
import sys
import json
import shutil
import hashlib

def _app_dir():
    if getattr(sys, "frozen", False): return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def _tavern_data_dir():
    """The one shared place BOTH launchers' persistent data lives --
    config, tokens, macros, custom assets, the player database,
    whitelist/blacklist, the console token, mod-install markers -- all of
    it, regardless of which folder either .exe happens to be running
    from. Means downloading a new build to a different folder, or a
    fresh install replacing the old one, never requires manually moving
    files over; they were never next to the exe in the first place. (The
    Patch/ folder and per-game-install files like .tavern_mods_meta.json
    deliberately stay where they are -- see the comments at their own
    definitions for why.)"""
    base = os.environ.get("APPDATA", os.path.join(os.path.expanduser("~"), "AppData", "Roaming"))
    path = os.path.join(base, "TheModdingTavern")
    try: os.makedirs(path, exist_ok=True)
    except Exception: pass
    return path

def save_json(path, data):
    """Writes data to path through a temporary file beside it, so a failed
    write leaves the old file as it was. Raises OSError."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def _last_rejection_path():
    """Twin of TavernLib's TavernDirectories.LastRejection."""
    return os.path.join(_tavern_data_dir(), "last_rejection.json")


def quick_join_on():
    """Quick join: install a refusing server's mods and rejoin without asking.
    On while TavernDirectories.QuickJoin exists; TavernLib switches it too."""
    return os.path.exists(os.path.join(_tavern_data_dir(), "quick_join"))


def set_quick_join(on):
    path = os.path.join(_tavern_data_dir(), "quick_join")
    if on:
        open(path, "a").close()
    elif os.path.exists(path):
        os.remove(path)


def _delete_last_rejection_file():
    """Before every launch, so a file present afterwards is that attempt's."""
    try: os.remove(_last_rejection_path())
    except OSError: pass


def _record_launcher_path():
    """TavernDirectories.LauncherPath: TavernLib starts the launcher from it."""
    if not getattr(sys, "frozen", False):
        return
    try:
        with open(os.path.join(_tavern_data_dir(), "launcher_path.txt"), "w", encoding="utf-8") as f:
            f.write(sys.executable)
    except OSError:
        pass


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()



def _migrate_legacy_file(old_path, new_path):
    """One-time move from before file storage was unified into
    _tavern_data_dir(). Safe to call every startup — a no-op once the file
    has already been moved, or if it never existed at the old location."""
    try:
        if os.path.isfile(old_path) and not os.path.isfile(new_path):
            os.makedirs(os.path.dirname(new_path), exist_ok=True)
            shutil.move(old_path, new_path)
    except Exception:
        pass

