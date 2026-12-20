"""Optional client add-on hooks, registered before ClientLauncher is created.

An addon's buttons go in one of three places: row "mods", under Mod Manager
in Setup & Tools; row "servers", in World & server tools on the same page; and
register_main_button's, on Play under Check server. after= names another
addon's button to follow in the same place; anything else goes at the end.
launcher.button(key) returns any button once the window exists, an addon's or
one of the built-in setup, mod_manager, saved, community, tickets,
remote_console, tavernkeeper, check, join and menu.
register_app_ready(fn) calls fn(launcher) once the window is fully built.
"""
from tavern_shared.app_ready import register_app_ready  # noqa: F401  (re-exported for addons)
_actions = {}
_main_buttons = {}
_before_launch = {}


def register_launcher_action(key, label, callback, after=None, row="servers"):
    """callback(launcher). A button in Setup & Tools, where row says."""
    _actions[key] = (label, callback, row, after)


def register_main_button(key, label, command, after=None):
    """command(launcher). A button on Play, under Check server."""
    _main_buttons[key] = (label, command, after)


def register_before_launch_hook(key, callback):
    """callback(host, game_exe, log_fn), after validation/auth and before Popen.

    Runs on the launcher's own thread for normal and headless joins, including
    localhost; not for the main menu. An optional add-on failure is reported
    without preventing the game launch. launch_hooks.register_launch_hook sees
    every launch, gets the arguments and the process, and can stop a launch.
    """
    _before_launch[key] = callback


def _guarded(key, fn, launcher):
    def run():
        try:
            fn(launcher)
        except Exception as e:
            launcher._print(f"[{key}] {e}", "err")
    return run


def build_launcher_actions(launcher):
    """Makes every addon button, then packs each one after its target once
    that target is in place. A target that is missing or in another place puts
    the button at the end of its own."""
    from client.core.dashboard.widgets import button
    rows, named = launcher._button_rows, launcher._named_buttons
    todo = []
    for key, (label, callback, row, after) in list(_actions.items()):
        todo.append((key, button(rows.get(row, rows["servers"]), label, _guarded(key, callback, launcher),
                                 compact=True), after))
    for key, (label, command, after) in list(_main_buttons.items()):
        todo.append((key, button(rows["main"], label, _guarded(key, command, launcher), compact=True), after))
    for key, b, _ in todo:
        named.setdefault(key, b)
    while todo:
        placed = False
        for item in list(todo):
            key, b, after = item
            target = named.get(after) if after else None
            if after and (target is None or target.master is not b.master or not target.winfo_manager()):
                continue
            b.pack(fill="x", pady=(5, 0), after=target)
            todo.remove(item)
            placed = True
        if not placed:
            for key, b, _ in todo:
                b.pack(fill="x", pady=(5, 0))
            break


def run_before_launch_hooks(host, game_exe, log_fn):
    for key, callback in list(_before_launch.items()):
        try:
            callback(host, game_exe, log_fn)
        except Exception:
            # Add-ons can handle their own detailed errors. Do not log credentials.
            log_fn("[" + key + "] Could not prepare the add-on. Open its settings and reconnect.")
