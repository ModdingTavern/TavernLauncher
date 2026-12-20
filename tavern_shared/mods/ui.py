"""The Mod Manager window and the Get Mods, Mod Sources and Change
Version windows it opens, shared by both launchers."""
import io
import math
import json
import os
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox, simpledialog

from tavern_shared.bg import post, run_bg
from tavern_shared.game_guard import confirm_while_game_running
from tavern_shared.mod_install import (
    MELONLOADER_PINNED_NAME, MELONLOADER_PINNED_TAG, _melonloader_installed, _tavernlib_installed,
    format_version, melonloader_pin_mismatch,
)
from tavern_shared.theme import (
    AMBER, AMBERDIM, BG, BORDER, CYAN, GREEN, MUTED, PARCH, RED, SURF, _btn,
    _mk_tree, _scroll_stack, _window_header,
)
from tavern_shared.window_chrome import _finish_dark_window, _start_hidden

from tavern_shared.mods.base import ModManagerError, _parse_version, load_cfg
from tavern_shared.mods.cache import cached_icon, clear_mod_cache, ensure_mod_libraries
from tavern_shared.mods.install import (
    _highest_by_id, _is_pre_v2, _verify_memo, disable_mod, disable_untracked_dll, enable_mod,
    enable_untracked_dll, enabled_clashes, has_target, install_clashes, install_dependencies,
    install_mod_set, installed_targets, list_installed_mods, list_mods, list_untracked_mods,
    missing_dependencies, mod_status, plan_mod_install, replaced_by, retire_replaced, uninstall_mod,
    uninstall_untracked, withdrawn_from,
)
from tavern_shared.mods.manifest import runs_in_scene
from tavern_shared.mods.modlist import (
    apply_import, export_modlist, import_modlist, modlist_import_disables,
)
from tavern_shared.mods.pins import _parse_pin_entry, add_pin, list_pinned, remove_pin
from tavern_shared.mods.repos import (
    _is_official, _source_display, add_repo, fetch_indexes, is_own_mod, list_repos, mod_repo_url,
    remove_repo,
)
from tavern_shared.mods.resolve import _fetch_manifest, resolve_mod_by_id

try:    # icons need Pillow; without it rows just have none
    from PIL import Image as _PILImage, ImageTk as _PILImageTk
except Exception:
    _PILImage = None


def record_matches_target(rec, target):
    """Whether this launcher lists the record: it holds `target`, or predates
    v2 (listed as damaged, so a reinstall moves it to the per-target layout)."""
    return has_target(rec, target) or _is_pre_v2(rec)


_TARGET_NAMES = {"client_windows": "Windows", "server": "Server", "client_android": "Android"}


def target_label(targets):
    """"Windows + Server", "Server only", ..."""
    names = [_TARGET_NAMES.get(t, t) for t in sorted(targets, key=list(_TARGET_NAMES).index)
             if t in _TARGET_NAMES]
    if not names:
        return "-"
    return names[0] + " only" if len(names) == 1 else " + ".join(names)


def icon_url(icons, px):
    """The smallest of {size: url} at least px across, else the largest; None for none."""
    if not icons:
        return None
    fits = [size for size in icons if size >= px]
    return icons[min(fits) if fits else max(icons)]


def _draw_star(img, centre, radius, colour):
    """A five-point star on a PIL image."""
    from PIL import ImageDraw
    cx, cy = centre
    points = [(cx + (radius if i % 2 == 0 else radius * 0.45) * math.sin(math.pi * i / 5),
               cy - (radius if i % 2 == 0 else radius * 0.45) * math.cos(math.pi * i / 5)) for i in range(10)]
    ImageDraw.Draw(img).polygon(points, fill=colour)


def _wrapping(label):
    """Wraps a label's text at whatever width it's given, so it follows the window."""
    label.bind("<Configure>", lambda e: label.config(wraplength=max(e.width - 4, 80)))
    return label


def _bind_tree(widget, sequence, handler):
    """Binds a widget and everything inside it."""
    widget.bind(sequence, handler)
    for child in widget.winfo_children():
        _bind_tree(child, sequence, handler)


def source_label(source_repo):
    return "Modding Tavern" if _is_official(source_repo) else _source_display(source_repo)


class _Dialog(tk.Toplevel):
    """Sets itself up around the subclass's _build; a fixed size without minsize."""

    def __init__(self, parent, title, size, minsize=None):
        super().__init__(parent)
        _start_hidden(self)     # shown once built, so it never opens as a blank white window
        self.title(title)
        self.configure(bg=BG)
        self.geometry(size)
        if minsize:
            self.minsize(*minsize)
        else:
            self.resizable(False, False)
        self._build()
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.transient(parent)
        _finish_dark_window(self)


class ModListWindow(_Dialog):
    """What the Mod Manager and Get Mods windows share. A subclass
    builds _refresh_btn and _status in _build and provides _load, _state_ids,
    _apply_states, _read_installed and _apply_installed."""

    def __init__(self, parent, title, size, minsize, game_dir, target, on_change,
                 is_game_running, server_scene, open_setup=None):
        self._game_dir = game_dir
        self._target = target
        self._on_change = on_change
        self._is_game_running = is_game_running     # see game_guard
        self._server_scene = server_scene           # server only: () -> its scene
        self._open_setup = open_setup               # () -> Setup, installing the pinned MelonLoader
        self._index = []
        self._installed_recs = []   # install records, enabled or not
        self._rows = {}
        self._busy = False
        self._icon_photos = {}      # url -> PhotoImage, kept so Tk doesn't drop it
        self._icon_images = {}      # url -> the PIL image, for views that draw it into another
        super().__init__(parent, title, size, minsize)
        self._load(force=False)

    def _busy_changed(self):
        pass

    def _load_icons(self, wanted, px, show):
        """show(key, photo) for each {key: url}, from memory or fetched in the background."""
        if _PILImage is None:
            return
        todo = {}
        for key, url in wanted.items():
            if url in self._icon_photos:
                show(key, self._icon_photos[url])
            elif url:
                todo[key] = url
        def fetch():
            for key, url in todo.items():
                try:
                    post(self, self._icon_ready, key, url, cached_icon(url), px, show)
                except Exception:
                    pass    # a missing icon is just a blank
        if todo:
            run_bg(self, fetch)

    def _icon_ready(self, key, url, data, px, show):
        if url not in self._icon_photos:
            try:
                img = _PILImage.open(io.BytesIO(data), formats=["PNG"])
                if max(img.size) > 1024:
                    return
                img = img.convert("RGBA").resize((px, px), _PILImage.LANCZOS)
            except Exception:
                return
            self._icon_images[url] = img
            self._icon_photos[url] = _PILImageTk.PhotoImage(img, master=self)
        show(key, self._icon_photos[url])

    def _set_busy(self, busy, msg=""):
        self._busy = busy
        self._refresh_btn.config(state="disabled" if busy else "normal")
        if msg or not busy:
            self._status.set(msg)
        self._busy_changed()

    def _refresh_states(self):
        ids = self._state_ids()
        if not ids:
            return
        index, game_dir, target = self._index, self._game_dir, self._target
        def check():
            states = {}
            for mod_id in ids:
                try:
                    states[mod_id] = mod_status(game_dir, mod_id, index, target)
                except Exception:
                    states[mod_id] = "unknown"
            return states
        run_bg(self, check, on_ok=self._apply_states)

    def _finish(self, msg):
        """After an action that changed Mods/."""
        self._set_busy(False, msg)
        def reread(data):
            self._apply_installed(data)
            self._refresh_states()
        run_bg(self, self._read_installed, on_ok=reread, on_err=lambda e: None)
        if self._on_change:
            self._on_change()

    def _loader_ready(self, subject):
        """Before anything that installs mods: MelonLoader and TavernLib are
        there, and a MelonLoader other than the pin is offered the pinned one
        (declining goes ahead anyway)."""
        Subject = subject[:1].upper() + subject[1:]
        if not _melonloader_installed(self._game_dir):
            messagebox.showwarning("Install MelonLoader first",
                f"{Subject} needs MelonLoader. Install it from the Setup window "
                "first.", parent=self)
            return False
        wrong = melonloader_pin_mismatch(self._game_dir)
        if wrong and messagebox.askyesno("MelonLoader version",
                f"This game has MelonLoader {format_version(wrong)}, but mods need "
                f"{MELONLOADER_PINNED_NAME}. On other versions they may not load.\n\n"
                f"Install {MELONLOADER_PINNED_TAG} now? Choose No to go on with "
                f"{subject} anyway.", parent=self):
            if self._open_setup:
                self._open_setup()
                self._status.set(f"Installing {MELONLOADER_PINNED_NAME} in Setup. "
                                 f"Come back to {subject} once it's done.")
            else:
                messagebox.showinfo("MelonLoader version",
                    f"Open Setup and click Install on the MelonLoader row to get "
                    f"{MELONLOADER_PINNED_NAME}.", parent=self)
            return False
        if not _tavernlib_installed(self._game_dir):
            messagebox.showwarning("Install TavernLib first",
                f"{Subject} needs TavernLib. Install it from the Setup window "
                "first.", parent=self)
            return False
        return True

    def _install(self, mod, version=None):
        """Installs `mod` at `version`, default its highest, asking first about
        dependencies not yet installed (_confirm_install). The game-running
        guard comes last, right before the write it protects."""
        if self._busy:
            return
        if not self._loader_ready(mod.name):
            return
        # Asked, not refused: the operator may be about to change the scene.
        server_scene = self._server_scene() if self._server_scene else None
        if not runs_in_scene(mod.scenes, server_scene):
            if not messagebox.askyesno("Not made for this scene",
                    f"{mod.name} says it works in the {', '.join(mod.scenes)} "
                    f"scene{'s' if len(mod.scenes) > 1 else ''}, and this server is set "
                    f"to run the {server_scene} scene.\n\nInstall it anyway?",
                    parent=self):
                return
        label = f"{mod.name} {version}" if version else mod.name
        self._set_busy(True, f"Checking what {label} needs...")
        index, game_dir, target = self._index, self._game_dir, self._target
        run_bg(self, lambda: plan_mod_install(game_dir, mod, index, list_repos(load_cfg()),
                                              target, version),
               on_ok=lambda planned: self._confirm_install(label, *planned),
               on_err=lambda e: self._set_busy(False, f"Install failed: {e}"))

    def _confirm_install(self, label, root, deps, needed):
        """Asks about the dependencies not installed yet, which the player may
        leave out, then installs."""
        self._set_busy(False)
        mods, skipped = deps + [root], []
        if needed:
            choice = _DependencyPrompt(self, root.name, [self._dep_line(d) for d in needed]).choice
            if choice is None:
                self._status.set("Install cancelled.")
                return
            if choice == "alone":
                mods, skipped = [root], needed
        try:
            clash = install_clashes(self._game_dir, mods, self._index, self._target)
        except ModManagerError as e:
            self._status.set(f"Install failed: {e}")
            return
        off = sorted({other for _inc, other in clash})
        if clash and not messagebox.askyesno("Doesn't work with an installed mod",
                "\n".join(f"{self._name_by(next(i for i in inc.below if i != other))} doesn't work "
                          f"with {self._name_by(other)}: {inc.note}" for inc, other in clash)
                + f"\n\nInstall it and disable {', '.join(self._mod_name(o) for o in off)}?",
                parent=self):
            self._status.set("Install cancelled.")
            return
        if not confirm_while_game_running(self, self._is_game_running,
                                          f"Installing {root.name}"):
            return
        self._set_busy(True, f"Installing {label}...")
        game_dir, target = self._game_dir, self._target
        done = f"{label} installed."
        if skipped:
            done += f" It still needs {len(skipped)} other mod(s)."
        if off:
            done += f" Disabled {', '.join(self._mod_name(o) for o in off)}, which it doesn't work with."
        def install():
            progress = lambda m: post(self, self._status.set, m)
            install_mod_set(game_dir, mods, target, progress)
            for other in off:
                disable_mod(game_dir, other)
            return self._retire(progress)
        run_bg(self, install,
               on_ok=lambda retired: self._finish(done + self._retired(*retired)),
               on_err=lambda e: self._finish(f"Install failed: {e}"))

    def _retire(self, progress):
        """In the worker after an install: (removed, note) from retire_replaced.
        The install itself succeeded, so a failure here is only a note."""
        try:
            return retire_replaced(self._game_dir, self._index, progress), ""
        except Exception as e:
            return [], f" Couldn't remove the mod it replaces: {e}"

    def _retired(self, removed, note):
        """On the Tk thread: moves retired mods' pins to their replacements.
        Returns text for the status line."""
        if removed and self._target == "client_windows":
            cfg = load_cfg()
            pinned = {_parse_pin_entry(p)[0] for p in list_pinned(cfg)}
            for old_id, new_id in removed:
                if old_id in pinned:
                    remove_pin(cfg, old_id)
                    if new_id not in pinned:
                        add_pin(cfg, new_id)
        return note + "".join(f" Removed {old_id}, which it replaces." for old_id, _new in removed)

    def _record(self, mod_id):
        return next((r for r in self._installed_recs if r.get("id") == mod_id), None)

    def _mod_name(self, mod_id):
        return next((s.name for s in self._index if s.id == mod_id), mod_id)

    def _name_by(self, mod_id):
        """"Name by Author", from the index, else the install record: a
        replacement often keeps its old mod's name."""
        s = next((s for s in self._index if s.id == mod_id), None)
        rec = self._record(mod_id) or {}
        name = s.name if s else rec.get("name") or mod_id
        author = s.author if s else rec.get("author") or mod_id.split(".", 1)[0]
        return f"{name} by {author}"

    def _dep_line(self, dep):
        """(title, note, description) for one row of the dependency prompt."""
        title = f"{dep.name} {dep.version}" + (f"  ·  {dep.author}" if dep.author else "")
        rec = self._record(dep.id)
        if rec is None:
            note = ""
        elif not rec.get("enabled", True):
            note = "Installed but turned off. This turns it back on."
        else:
            note = f"Updates the {rec.get('version', '?')} you have."
        desc = dep.description or ""
        return title, note, desc if len(desc) <= 160 else desc[:157].rstrip() + "..."

    def _missing_for(self, mod_id):
        """An installed, enabled mod's unmet dependencies (see missing_dependencies)."""
        rec = self._record(mod_id)
        if rec is None or not rec.get("enabled", True) or not has_target(rec, self._target):
            return []
        return missing_dependencies(rec, self._installed_recs, self._index, self._target)

    def _missing_text(self, missing):
        notes = {"missing": "not installed", "disabled": "turned off", "too old": "older than {}",
                 "wrong major": "needs {}"}
        return ", ".join(f"{self._mod_name(dep_id)} ({notes[why].format(min_v)})"
                         for dep_id, min_v, why in missing)

    def _install_deps(self, mod_id, name):
        if self._busy:
            return
        missing = self._missing_for(mod_id)
        if not missing:
            return
        if not self._loader_ready(name):
            return
        if not messagebox.askokcancel("Install dependencies",
                f"{name} needs: {self._missing_text(missing)}.\n\n"
                f"Install them now? Anything they need comes too.", parent=self):
            return
        if not confirm_while_game_running(self, self._is_game_running,
                                          f"Installing what {name} needs"):
            return
        self._set_busy(True, f"Installing what {name} needs...")
        rec, index, game_dir, target = self._record(mod_id), self._index, self._game_dir, self._target
        def install():
            progress = lambda m: post(self, self._status.set, m)
            install_dependencies(game_dir, rec, index, list_repos(load_cfg()), target, progress)
            return self._retire(progress)
        run_bg(self, install,
               on_ok=lambda retired: self._finish(f"Installed what {name} needs."
                                                  + self._retired(*retired)),
               on_err=lambda e: self._finish(f"Install failed: {e}"))


class _DependencyPrompt(_Dialog):
    """Lists the mods an install would add and asks whether to add them. Once
    it closes, .choice is "all", "alone" or None (cancelled)."""

    def __init__(self, parent, name, deps):
        self.choice = None
        self._mod, self._deps = name, deps
        super().__init__(parent, "Install dependencies", "")
        self.bind("<Escape>", lambda e: self.destroy())
        self.grab_set()
        parent.wait_window(self)

    def _build(self):
        _window_header(self, f"{self._mod} needs other mods")
        tk.Label(self, text=f"{self._mod} uses these mods and may not load without them.",
                 bg=BG, fg=PARCH, font=("Segoe UI",9), wraplength=480, justify="left"
        ).pack(anchor="w", padx=16, pady=(12,8))
        for title, note, desc in self._deps:
            row = tk.Frame(self, bg=SURF, highlightbackground=BORDER, highlightthickness=1)
            row.pack(fill="x", padx=16, pady=(0,6))
            tk.Label(row, text=title, bg=SURF, fg=PARCH, font=("Segoe UI",9,"bold"),
                     anchor="w").pack(fill="x", padx=8, pady=(6,0))
            for text, color in ((note, AMBER), (desc, MUTED)):
                if text:
                    tk.Label(row, text=text, bg=SURF, fg=color, font=("Segoe UI",8),
                             wraplength=460, justify="left", anchor="w").pack(fill="x", padx=8)
            tk.Frame(row, bg=SURF, height=6).pack()
        tk.Label(self, text=f"If you leave them out, {self._mod} is marked in Get Mods and "
                            f"the Mod Manager until they're installed.",
                 bg=BG, fg=MUTED, font=("Segoe UI",8), wraplength=480, justify="left"
        ).pack(anchor="w", padx=16, pady=(4,10))
        bar = tk.Frame(self, bg=BG)
        bar.pack(fill="x", padx=16, pady=(0,14))
        _btn(bar, "Install all", lambda: self._pick("all"), style="primary",
             font=("Segoe UI",9), pady=5, padx=14).pack(side="left")
        _btn(bar, f"Only {self._mod}", lambda: self._pick("alone"),
             font=("Segoe UI",9), pady=5, padx=14).pack(side="left", padx=8)
        _btn(bar, "Cancel", self.destroy, style="dim",
             font=("Segoe UI",9), pady=5, padx=14).pack(side="right")

    def _pick(self, choice):
        self.choice = choice
        self.destroy()


# (id, version) -> "Requires: ..." text, kept across windows.
_DEPS_CACHE = {}


class CommunityModsWindow(ModListWindow):
    """Browse the merged index and install from it, as cards with a search box."""

    _COL_LABELS = ("Status", "Author", "Mod", "Installed", "Latest", "Source")
    _WIDTHS     = (86,       100,      170,   66,          60,       116)
    _ICON = 36      # px; the icon column is this plus its padding
    _STATE_STYLE = {    # state -> (status, its colour, button)
        "missing":  ("Available",    PARCH, "Install"),
        "damaged":  ("Damaged",      RED,   "Reinstall"),
        "current":  ("Installed",    GREEN, "Reinstall"),
        "outdated": ("Update ready", AMBER, "Update"),
        "unknown":  ("Installed",    MUTED, "Reinstall"),
    }

    def __init__(self, parent, game_dir, target, on_change, is_game_running, server_scene,
                 open_setup=None):
        self._repos = []
        self._visible_ids = []
        self._card_widgets = {}     # id -> widgets updated in place
        self._deps_pending = set()
        self._filter_job = None
        self._sources_win = None
        super().__init__(parent, "Get Mods", "860x580", (760, 440), game_dir,
                         target, on_change, is_game_running, server_scene, open_setup)

    def _build(self):
        h = _window_header(self, "Get Mods")
        _btn(h, "Manage Sources", self._open_sources, style="dim",
             font=("Segoe UI",9), pady=4, padx=10).pack(side="right", padx=12)

        desc = ("Mods available from your configured sources. Sources other than "
                "Modding Tavern are not vetted; you install from them at your "
                "own risk.")
        tk.Label(self, text=desc, bg=BG, fg=MUTED, font=("Segoe UI",9),
                 wraplength=800, justify="left"
        ).pack(anchor="w", padx=16, pady=(10,6))

        sf = tk.Frame(self, bg=BG)
        sf.pack(fill="x", padx=16, pady=(0,8))
        tk.Label(sf, text="🔍", bg=BG, fg=MUTED, font=("Segoe UI",10)).pack(side="left")
        self.v_search = tk.StringVar(value="")
        self.v_search.trace_add("write", lambda *_: self._schedule_filter())
        tk.Entry(sf, textvariable=self.v_search, bg=SURF, fg=PARCH,
                 insertbackground=AMBER, relief="flat", font=("Consolas",10),
                 bd=6).pack(side="left", fill="x", expand=True, padx=(6,0))

        list_wrap = tk.Frame(self, bg=BG)
        list_wrap.pack(fill="both", expand=True, padx=16)

        header = tk.Frame(list_wrap, bg=SURF)
        header.pack(fill="x")
        tk.Frame(header, bg=SURF, width=self._ICON + 30, height=24).pack(side="left")   # star and icon
        for text, width in zip(self._COL_LABELS, self._WIDTHS):
            cell = tk.Frame(header, bg=SURF, width=width, height=24)
            cell.pack(side="left", fill="y"); cell.pack_propagate(False)
            tk.Label(cell, text=text, bg=SURF, fg=AMBER, font=("Segoe UI",8,"bold"),
                     anchor="w").pack(fill="both", padx=6)
        self._cards_frame = _scroll_stack(list_wrap)

        bar = tk.Frame(self, bg=BG)
        bar.pack(fill="x", padx=16, pady=(8,4))
        self._refresh_btn = _btn(bar, "Refresh", lambda: self._load(force=True),
                                 style="dim", font=("Segoe UI",9), pady=5, padx=12)
        self._refresh_btn.pack(side="right")
        if self._target == "client_windows":
            _btn(bar, "Clear Mod Cache", self._on_clear_cache, style="dim",
                 font=("Segoe UI",9), pady=5, padx=12).pack(side="right", padx=(0,8))

        self._status = tk.StringVar(value="Loading mods...")
        tk.Label(self, textvariable=self._status, bg=BG, fg=CYAN,
                 font=("Segoe UI",9), wraplength=800, justify="left"
        ).pack(anchor="w", padx=16, pady=(10,10))

    def _load(self, force=False):
        self._set_busy(True, "Loading mods...")
        game_dir, target = self._game_dir, self._target
        def load():
            repos = list_repos(load_cfg())
            index = fetch_indexes(repos, force=force)
            return repos, index, list_mods(index, target), list_installed_mods(game_dir)
        run_bg(self, load, on_ok=lambda r: self._render(*r),
               on_err=lambda e: self._set_busy(False, f"Couldn't load mods: {e}"))

    def _render(self, repos, index, available, installed):
        self._repos, self._index, self._installed_recs = repos, index, installed
        installed_by_id = self._installed_versions(installed)
        self._rows = {s.id: {
            "id": s.id, "name": s.name, "author": s.author or "",
            "description": s.description or "",
            "latest": s.highest(), "summary": s,
            "installed": installed_by_id.get(s.id), "state": "missing",
            "own": is_own_mod(s.id, s.source_repo),
            "missing": self._missing_for(s.id),
        } for s in available}
        for child in self._cards_frame.winfo_children():
            child.destroy()
        self._card_widgets = {}
        self._visible_ids = []
        for mod_id in self._sorted_ids():
            self._mk_card(mod_id)
        self._apply_filter()
        self._set_busy(False, "")
        self._refresh_states()
        self._load_icons({i: icon_url(r["summary"].icons, self._ICON) for i, r in self._rows.items()},
                         self._ICON, self._show_card_icon)

    def _show_card_icon(self, mod_id, photo):
        w = self._card_widgets.get(mod_id)
        if w:
            w["icon"].config(image=photo)

    def _installed_versions(self, installed):
        return {m["id"]: m.get("version", "?") for m in installed
                if m.get("id") and record_matches_target(m, self._target)}

    def _sorted_ids(self):
        """A source's own mods first (see is_own_mod), then by name."""
        return sorted(self._rows, key=lambda i: (not self._rows[i]["own"], self._rows[i]["name"].lower()))

    def _schedule_filter(self):
        if self._filter_job:
            self.after_cancel(self._filter_job)
        self._filter_job = self.after(150, self._apply_filter)

    def _apply_filter(self):
        """Shows the matching cards in list order. A re-packed card lands at
        the end, so when the set changes all of them go and come back."""
        self._filter_job = None
        query = self.v_search.get().strip().lower()
        def matches(mod_id):
            r = self._rows[mod_id]
            return query in f"{r['name']} {r['author']} {r['id']} {r['description']}".lower()
        visible = [mid for mid in self._sorted_ids() if not query or matches(mid)]
        if visible != self._visible_ids:
            for w in self._card_widgets.values():
                w["card"].pack_forget()
            for mod_id in visible:
                self._card_widgets[mod_id]["card"].pack(fill="x", pady=(0,6))
            self._visible_ids = visible

        if query and self._rows:
            self._status.set(f"{len(visible)} of {len(self._rows)} mod(s) match '{query}'.")
        self._queue_dep_fetches()

    def _mk_card(self, mod_id):
        r = self._rows[mod_id]
        s = r["summary"]
        card = tk.Frame(self._cards_frame, bg=SURF,
                        highlightbackground=BORDER, highlightthickness=1)
        # One row of star, icon and columns; the description and details below span the card.
        top = tk.Frame(card, bg=SURF)
        top.pack(fill="x", pady=(6,0))
        # As on the TavernMods site: a source's own mods are starred, left of the icon.
        tk.Label(top, text="★" if r["own"] else "", bg=SURF, fg=AMBER, width=2,
                 font=("Segoe UI",10)).pack(side="left", padx=(4,0))
        icon_box = tk.Frame(top, bg=SURF, width=self._ICON, height=self._ICON)
        icon_box.pack(side="left", padx=(0,2))
        icon_box.pack_propagate(False)
        icon = tk.Label(icon_box, bg=SURF, bd=0)
        icon.pack(fill="both", expand=True)
        cells = []
        for width in self._WIDTHS:
            cell = tk.Frame(top, bg=SURF, width=width, height=26)
            cell.pack(side="left"); cell.pack_propagate(False)     # centred on the icon
            cells.append(cell)

        status_lbl = tk.Label(cells[0], bg=SURF, font=("Segoe UI",9), anchor="w")
        status_lbl.pack(fill="both", padx=6)
        installed_var = tk.StringVar(value=r["installed"] or "-")
        for cell, text, bold, color in ((cells[1], r["author"] or "-", False, PARCH),
                                        (cells[2], r["name"], True, PARCH),
                                        (cells[3], installed_var, False, PARCH),
                                        (cells[4], r["latest"], False, PARCH),
                                        (cells[5], source_label(s.source_repo), False, PARCH)):
            opts = {"textvariable": text} if isinstance(text, tk.StringVar) else {"text": text}
            tk.Label(cell, **opts, bg=SURF, fg=color, anchor="w",
                     font=("Segoe UI",9,"bold") if bold else ("Segoe UI",9)
            ).pack(fill="both", padx=6)

        btn = _btn(top, "Install", lambda: self._install(s),
                   style="primary", font=("Segoe UI",9), pady=4, padx=10, width=11)
        btn.pack(side="right", padx=(6,10))

        desc_row = tk.Frame(card, bg=SURF)
        desc_row.pack(fill="x", padx=10, pady=(4,8))
        toggle = tk.Button(desc_row, text="Details ▸", bg=SURF, fg=MUTED,
                           activebackground=SURF, activeforeground=AMBER,
                           relief="flat", bd=0, cursor="hand2", font=("Segoe UI",8),
                           command=lambda: self._toggle_details(mod_id))
        toggle.pack(side="right", anchor="n")
        _wrapping(tk.Label(desc_row, text=r["description"] or "No description provided.",
                           bg=SURF, fg=PARCH, font=("Segoe UI",8), justify="left", anchor="w")
        ).pack(side="left", fill="x", expand=True)

        needs_row = tk.Frame(card, bg=SURF)
        needs_var = tk.StringVar()
        _wrapping(tk.Label(needs_row, textvariable=needs_var, bg=SURF, fg=AMBER, font=("Segoe UI",8),
                           justify="left", anchor="w")
        ).pack(side="left", fill="x", expand=True)
        deps_btn = _btn(needs_row, "Install deps", lambda: self._install_deps(mod_id, r["name"]),
                        font=("Segoe UI",8), pady=2, padx=8)
        deps_btn.pack(side="right")

        details = tk.Frame(card, bg=SURF)
        parity_text = "Exact version required" if s.parity_required else "Any compatible version"
        tag_text = f"{target_label(s.targets)}  ·  {parity_text}"
        if s.scenes:
            tag_text += "  ·  " + ", ".join(x.capitalize() for x in s.scenes) + " scene" \
                + ("s" if len(s.scenes) > 1 else "") + " only"
        _wrapping(tk.Label(details, text=tag_text, bg=SURF, fg=CYAN,
                           font=("Segoe UI",8), justify="left", anchor="w")
        ).pack(fill="x", pady=(0,2))

        requires_var = tk.StringVar(value="Loading dependencies…")
        _wrapping(tk.Label(details, textvariable=requires_var, bg=SURF, fg=PARCH,
                           font=("Segoe UI",8,"italic"), justify="left", anchor="w")
        ).pack(fill="x")

        _bind_tree(card, "<Button-3>", lambda e: self._card_menu(e, mod_id))
        self._card_widgets[mod_id] = {
            "card": card, "icon": icon, "status_lbl": status_lbl, "installed_var": installed_var,
            "btn": btn, "requires_var": requires_var,
            "desc_row": desc_row, "details": details, "toggle": toggle, "expanded": False,
            "needs_row": needs_row, "needs_var": needs_var, "deps_btn": deps_btn,
        }
        self._apply_card_state(mod_id)

    def _card_menu(self, event, mod_id):
        url = mod_repo_url(mod_id)
        if not url:
            return
        menu = tk.Menu(self, tearoff=0, bg=SURF, fg=PARCH, activebackground=AMBERDIM, activeforeground=PARCH)
        menu.add_command(label="Open Source Repo", command=lambda: webbrowser.open(url))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _toggle_details(self, mod_id):
        w = self._card_widgets[mod_id]
        w["expanded"] = not w["expanded"]
        if w["expanded"]:
            w["details"].pack(fill="x", padx=10, pady=(0,8), after=w["desc_row"])
            w["desc_row"].pack_configure(pady=(4,4))
            w["toggle"].config(text="Details ▾")
            self._queue_dep_fetches()
        else:
            w["details"].pack_forget()
            w["desc_row"].pack_configure(pady=(4,8))
            w["toggle"].config(text="Details ▸")

    def _apply_card_state(self, mod_id):
        r = self._rows[mod_id]
        word, color, label = self._STATE_STYLE[r["state"]]
        w = self._card_widgets[mod_id]
        if r["missing"] and r["state"] != "missing":
            word, color = "Needs mods", AMBER
        w["status_lbl"].config(text=word, fg=color)
        w["btn"].config(text=label, state="disabled" if self._busy else "normal")
        w["deps_btn"].config(state="disabled" if self._busy else "normal")
        if r["missing"]:
            w["needs_var"].set("Needs " + self._missing_text(r["missing"]))
            if not w["needs_row"].winfo_manager():
                w["needs_row"].pack(fill="x", padx=10, pady=(0,8), after=w["desc_row"])
        else:
            w["needs_row"].pack_forget()

    def _busy_changed(self):
        for mod_id in self._card_widgets:
            self._apply_card_state(mod_id)

    def _state_ids(self):
        return list(self._rows)

    def _apply_states(self, states):
        for mod_id, st in states.items():
            if mod_id in self._rows:
                self._rows[mod_id]["state"] = st
        self._busy_changed()

    def _read_installed(self):
        return list_installed_mods(self._game_dir)

    def _apply_installed(self, installed):
        self._installed_recs = installed
        versions = self._installed_versions(installed)
        for mod_id, r in self._rows.items():
            r["installed"] = versions.get(mod_id)
            r["missing"] = self._missing_for(mod_id)
            self._card_widgets[mod_id]["installed_var"].set(r["installed"] or "-")
            self._apply_card_state(mod_id)

    def _queue_dep_fetches(self):
        """Requires lines, for the cards on show with their details open."""
        to_fetch = []
        for mod_id in self._visible_ids:
            if not self._card_widgets[mod_id]["expanded"]:
                continue
            r = self._rows[mod_id]
            key = (mod_id, r["latest"])
            if key in _DEPS_CACHE:
                self._card_widgets[mod_id]["requires_var"].set(_DEPS_CACHE[key])
            elif key not in self._deps_pending:
                self._deps_pending.add(key)
                to_fetch.append((mod_id, key, r["summary"]))
        if not to_fetch:
            return
        repos = self._repos
        def fetch():
            for mod_id, key, summary in to_fetch:
                try:
                    deps = resolve_mod_by_id(repos, mod_id, prefer_repo=summary.source_repo).dependencies
                    text = ("Requires: " + ", ".join(f"{d}>={v}" for d, v in sorted(deps.items()))
                            if deps else "No dependencies.")
                except Exception:
                    text = "Couldn't load dependency info."
                _DEPS_CACHE[key] = text
                post(self, self._deps_fetched, key, mod_id, text)
        run_bg(self, fetch)

    def _deps_fetched(self, key, mod_id, text):
        self._deps_pending.discard(key)
        w = self._card_widgets.get(mod_id)
        if w:
            w["requires_var"].set(text)

    def _on_clear_cache(self):
        if self._busy:
            return
        if not messagebox.askyesno("Clear mod cache",
                "Delete every cached mod and library version on this machine?\n\n"
                "Nothing currently installed in Mods/ is touched - this only clears "
                "the local copies kept so switching servers doesn't re-download. "
                "The next install or server join will fetch fresh from source.",
                parent=self):
            return
        self._set_busy(True, "Clearing mod cache...")
        run_bg(self, clear_mod_cache,
               on_ok=lambda _: self._set_busy(False, "Mod cache cleared."),
               on_err=lambda e: self._set_busy(False, f"Clear cache failed: {e}"))

    def _open_sources(self):
        if self._busy:
            return
        if self._sources_win and self._sources_win.winfo_exists():
            self._sources_win.lift(); return
        self._sources_win = ModSourcesWindow(self, on_change=lambda: self._load(force=True))


class ModSourcesWindow(_Dialog):
    def __init__(self, parent, on_change):
        self._on_change = on_change
        super().__init__(parent, "Mod Sources", "520x360")

    def _build(self):
        _window_header(self, "Mod Sources")

        tk.Label(self,
            text="Repositories the launcher fetches mods from. The "
                 "Modding Tavern source is always present. You can add your own "
                 "sources, but they are not checked by Modding Tavern; you are "
                 "responsible for what you install from them.",
            bg=BG, fg=MUTED, font=("Segoe UI",9), wraplength=470, justify="left"
        ).pack(anchor="w", padx=20, pady=(10,6))

        lb_frame = tk.Frame(self, bg=BORDER, highlightbackground=BORDER, highlightthickness=1)
        lb_frame.pack(fill="both", expand=True, padx=20, pady=(0,8))
        self._listbox = tk.Listbox(lb_frame, bg=SURF, fg=PARCH, bd=0,
                                   highlightthickness=0, selectbackground=AMBERDIM,
                                   font=("Consolas",9), activestyle="none")
        self._listbox.pack(fill="both", expand=True, padx=1, pady=1)

        bar = tk.Frame(self, bg=BG)
        bar.pack(fill="x", padx=20, pady=(0,12))
        _btn(bar, "+ Add source", self._on_add, style="primary",
             font=("Segoe UI",9), pady=5, padx=12).pack(side="left")
        _btn(bar, "- Remove selected", self._on_remove, style="danger",
             font=("Segoe UI",9), pady=5, padx=12).pack(side="left", padx=8)

        self._status = tk.StringVar(value="")
        tk.Label(self, textvariable=self._status, bg=BG, fg=CYAN,
                 font=("Segoe UI",8), wraplength=470, justify="left"
        ).pack(anchor="w", padx=20, pady=(0,8))
        self._reload()

    def _reload(self):
        self._repos = list_repos(load_cfg())
        self._listbox.delete(0, tk.END)
        for url in self._repos:
            tag = "  (Modding Tavern, always on)" if _is_official(url) else ""
            self._listbox.insert(tk.END, _source_display(url) + tag)

    def _on_add(self):
        url = simpledialog.askstring("Add mod source",
            "Raw-content base URL of the repository\n"
            "(e.g. https://raw.githubusercontent.com/user/repo/main):",
            parent=self)
        if not url:
            return
        if not messagebox.askokcancel("Unverified source",
                "This source has NOT been checked by Modding Tavern.\n\n"
                "Mods you install from it run with full access to your game and "
                "PC. You are responsible for vetting what you install.\n\n"
                "Add this source anyway?", parent=self):
            return
        self._status.set("Checking source...")
        run_bg(self, lambda: add_repo(load_cfg(), url),
               on_ok=lambda _: self._changed("Source added."),
               on_err=lambda e: self._status.set(f"Couldn't add source: {e}"))

    def _changed(self, msg):
        self._status.set(msg)
        self._reload()
        self._on_change()

    def _on_remove(self):
        sel = self._listbox.curselection()
        if not sel:
            return
        url = self._repos[sel[0]]
        if _is_official(url):
            messagebox.showinfo("Can't remove",
                "The Modding Tavern's own sources can't be removed.", parent=self)
            return
        if not messagebox.askyesno("Remove source",
                f"Remove this source?\n\n{url}", parent=self):
            return
        try:
            remove_repo(load_cfg(), url)
        except Exception as e:
            self._status.set(f"Couldn't remove: {e}")
            return
        self._changed("Source removed.")


class ModManagerWindow(ModListWindow):
    """Everything in Mods/, managed and untracked, and the actions on it.
    Untracked rows can be toggled or deleted, but not version-changed: there's
    no source to re-download a file this manager didn't place."""

    _COLS   = ("status", "author", "mod", "installed", "latest", "managed", "source")
    _WIDTHS = (86,       96,       188,   66,          62,       86,        106)
    _STATE_WORD = {
        "missing":  "Missing",
        "damaged":  "Damaged",
        "current":  "Up to date",
        "outdated": "Update ready",
        "unknown":  "Installed",
        "needs":    "Needs mods",
        "replaced": "Replaced",
        "withdrawn": "Withdrawn",
        "clash":    "Conflict",
    }

    def __init__(self, parent, game_dir, target="client_windows", on_change=None,
                 is_game_running=None, server_scene=None, open_setup=None):
        self._community_win = None
        self._pinned_ids = set()    # client only: pins are a join-time concept
        self._row_photos = {}
        super().__init__(parent, "Mod Manager", "800x480", (680, 380), game_dir,
                         target, on_change, is_game_running, server_scene, open_setup)

    def _build(self):
        h = _window_header(self, "Mod Manager")
        _btn(h, "🧩 Get Mods", self._open_community, style="badge",
             font=("Segoe UI",9,"bold"), pady=4, padx=10).pack(side="right", padx=12)
        for text, cmd in (("Import Modlist", self._on_import_modlist),
                          ("Export Modlist", self._on_export_modlist)):
            _btn(h, text, cmd, style="dim", font=("Segoe UI",9), pady=4, padx=10
                 ).pack(side="right", padx=(12,0))

        desc = ("Every mod in your game folder, including ones copied in by hand "
                "(marked \"Untracked\"). Select one to disable or uninstall it; "
                "right-click for more, such as changing its version.")
        tk.Label(self, text=desc, bg=BG, fg=MUTED, font=("Segoe UI",9),
                 wraplength=760, justify="left"
        ).pack(anchor="w", padx=16, pady=(10,6))

        table_wrap = tk.Frame(self, bg=BG)
        table_wrap.pack(fill="both", expand=True, padx=16)
        self._tree = _mk_tree(table_wrap, self._COLS, self._WIDTHS, height=10, icon_width=58)
        for tag, color in (("missing", PARCH), ("damaged", RED), ("current", GREEN),
                           ("outdated", AMBER), ("unknown", MUTED), ("needs", AMBER),
                           ("replaced", AMBER), ("withdrawn", RED), ("clash", AMBER),
                           ("untracked", PARCH), ("disabled", MUTED)):
            self._tree.tag_configure(tag, foreground=color)
        self._tree.bind("<<TreeviewSelect>>", lambda e: self._on_select())
        self._tree.bind("<Button-3>", self._on_right_click)

        bar = tk.Frame(self, bg=BG)
        bar.pack(fill="x", padx=16, pady=(8,4))
        self._uninstall_btn = _btn(bar, "Uninstall", self._on_uninstall, style="danger",
                                   font=("Segoe UI",9), pady=5, padx=14)
        self._uninstall_btn.pack(side="left")
        self._toggle_btn = _btn(bar, "Disable", self._on_toggle, style="normal",
                                font=("Segoe UI",9), pady=5, padx=14)
        self._toggle_btn.pack(side="left", padx=8)
        self._fix_btn = _btn(bar, "Install Dependencies", self._on_fix, style="normal",
                             font=("Segoe UI",9), pady=5, padx=14)
        self._fix_btn.pack(side="left")
        self._refresh_btn = _btn(bar, "Refresh", lambda: self._load(force=True),
                                 style="dim", font=("Segoe UI",9), pady=5, padx=12)
        self._refresh_btn.pack(side="right")

        self._status = tk.StringVar(value="Loading installed mods...")
        tk.Label(self, textvariable=self._status, bg=BG, fg=CYAN,
                 font=("Segoe UI",9), wraplength=760, justify="left"
        ).pack(anchor="w", padx=16, pady=(10,10))
        self._sync_buttons()

    def _load(self, force=False):
        self._set_busy(True, "Loading installed mods...")
        if force:
            # Refresh is the user saying "look again", so re-hash everything.
            _verify_memo.clear()
        prev_index = self._index
        def load():
            on_disk = self._read_installed()
            # The index only adds context, so a failed fetch keeps the old one.
            try:
                index = fetch_indexes(list_repos(load_cfg()), force=force)
            except Exception:
                index = prev_index
            return index, on_disk
        run_bg(self, load, on_ok=lambda r: self._render(*r),
               on_err=lambda e: self._set_busy(False, f"Couldn't read installed mods: {e}"))

    def _render(self, index, on_disk):
        self._index = index
        if self._target == "client_windows":
            self._pinned_ids = {_parse_pin_entry(p)[0] for p in list_pinned(load_cfg())}
        self._apply_installed(on_disk)
        self._set_busy(False, "")
        self._refresh_states()

    def _read_installed(self):
        return list_installed_mods(self._game_dir), list_untracked_mods(self._game_dir)

    def _state_ids(self):
        return [r["key"] for r in self._rows.values() if r["kind"] == "managed"]

    def _busy_changed(self):
        self._sync_buttons()

    def _apply_installed(self, on_disk):
        installed, untracked = on_disk
        self._installed_recs = installed
        summaries = _highest_by_id(self._index)
        clashing = enabled_clashes(installed, self._index, self._target)
        rows = {}
        for meta in installed:
            mod_id = meta.get("id")
            if not mod_id or not record_matches_target(meta, self._target):
                continue
            s = summaries.get(mod_id)
            # A mod no source lists any more (a replaced one) is named from its record.
            source = s.source_repo if s else meta.get("source_repo")
            own = bool(source) and is_own_mod(mod_id, source)
            rows[f"m:{mod_id}"] = {
                "kind": "managed", "key": mod_id,
                "name": s.name if s else meta.get("name") or mod_id,
                "author": s.author if s else meta.get("author") or "",
                "installed": meta.get("version", "?"),
                "latest": s.highest() if s else "-",
                "managed": "Managed",
                "source": source_label(source) if source else "-",
                "own": own, "summary": s, "state": "unknown",
                "enabled": meta.get("enabled", True),
                "targets": installed_targets(meta),
                "missing": self._missing_for(mod_id),
                "replaced": replaced_by(self._index, meta),
                "withdrawn": withdrawn_from(self._index, meta),
                "clashes": clashing.get(mod_id, []),
            }
        for u in untracked:
            rows[f"u:{u['kind']}:{u['name']}"] = {
                "kind": f"untracked_{u['kind']}", "key": u["name"],
                "name": u["name"], "author": "", "installed": "-", "latest": "-",
                "managed": "Untracked", "source": "-",
                "summary": None, "state": None, "enabled": u["enabled"],
            }
        self._rows = rows

        keep = self._selected_id()
        self._tree.delete(*self._tree.get_children())
        # As in Get Mods: a source's own mods first, then by name; untracked files last.
        order = lambda i: (self._rows[i]["kind"] != "managed", not self._rows[i].get("own"),
                           self._rows[i]["name"].lower())
        for row_id in sorted(self._rows, key=order):
            self._tree.insert("", "end", iid=row_id, image=self._row_image(row_id) or "",
                              values=self._row_values(row_id),
                              tags=(self._row_tag(self._rows[row_id]),))
        if keep and self._tree.exists(keep):
            self._tree.selection_set(keep)
        self._sync_buttons()
        self._load_icons({i: icon_url(r["summary"].icons, 20) for i, r in self._rows.items() if r["summary"]},
                         20, self._show_row_icon)

    def _show_row_icon(self, row_id, _photo):
        r = self._rows.get(row_id)
        if r and r["summary"] and self._tree.exists(row_id):
            icon = self._icon_images.get(icon_url(r["summary"].icons, 20))
            self._tree.item(row_id, image=self._row_image(row_id, icon) or "")

    # The first column holds two slots, the star and then the icon, drawn as one image so neither moves
    # when the other is missing. A source's own mods are starred, as in Get Mods and on the TavernMods site.
    _STAR_SLOT, _ICON_SLOT = 18, 20

    def _row_image(self, row_id, icon=None):
        own = self._rows[row_id].get("own")
        if _PILImage is None or not (own or icon):
            return None
        img = _PILImage.new("RGBA", (self._STAR_SLOT + self._ICON_SLOT, self._ICON_SLOT))
        if own:
            _draw_star(img, (8, 10), 7, AMBER)
        if icon is not None:
            img.alpha_composite(icon, (self._STAR_SLOT, 0))
        photo = _PILImageTk.PhotoImage(img, master=self)
        self._row_photos[row_id] = photo     # kept so Tk doesn't drop it
        return photo

    def _row_tag(self, r):
        if r.get("enabled") is False:
            return "disabled"
        if r["kind"] != "managed":
            return "untracked"
        if r["state"] != "damaged":
            if r["withdrawn"]:
                return "withdrawn"
            if r["replaced"]:
                return "replaced"
            if r["clashes"]:
                return "clash"
            if r["missing"]:
                return "needs"
        return r["state"] or "current"

    def _row_values(self, row_id):
        r = self._rows[row_id]
        if r["kind"] != "managed":
            status = "Enabled" if r["enabled"] else "Disabled"
        elif r.get("enabled") is False:
            status = "Disabled"
        else:
            status = self._STATE_WORD.get(self._row_tag(r), "")
        # 📌: kept enabled (right-click > Keep Enabled).
        managed = r["managed"] + (" 📌" if r["kind"] == "managed" and r["key"] in self._pinned_ids else "")
        return (status, r["author"], r["name"],
                r["installed"], r["latest"], managed, r["source"])

    def _apply_states(self, states):
        for row_id, r in self._rows.items():
            if r["kind"] == "managed" and r["key"] in states:
                r["state"] = states[r["key"]]
                if self._tree.exists(row_id):
                    self._tree.item(row_id, values=self._row_values(row_id),
                                    tags=(self._row_tag(r),))
        self._sync_buttons()

    def _selected_id(self):
        sel = self._tree.selection()
        return sel[0] if sel else None

    def _selected_row(self):
        sel = self._selected_id()
        return self._rows.get(sel) if sel else None

    def _fix_label(self, r):
        """What the fix button does for row r, or None: the first of an update
        away from a withdrawn version, a switch to a replacement, disabling a mod
        it clashes with, installing its dependencies."""
        if not r or r.get("enabled") is False:
            return None
        if r.get("withdrawn"):
            better = self._unwithdrawn(r)
            return f"Update to {better.highest()}" if better else None
        if r.get("replaced"):
            return f"Switch to {self._name_by(r['replaced'].by)}"
        if r.get("clashes"):
            return f"Disable {self._mod_name(r['clashes'][0][1])}"
        return "Install Dependencies" if r.get("missing") else None

    def _unwithdrawn(self, r):
        """The summary to update a withdrawn install to: its major's, else the
        highest. Withdrawn versions are never listed, so either will do."""
        same = [s for s in self._index if s.id == r["key"] and str(s.major) == r["installed"].split(".")[0]]
        return same[0] if same else _highest_by_id(self._index).get(r["key"])

    def _sync_buttons(self):
        r = self._selected_row()
        fix = self._fix_label(r)
        self._fix_btn.config(text=fix or "Install Dependencies")
        if self._busy or r is None:
            self._uninstall_btn.config(state="disabled")
            self._toggle_btn.config(state="disabled")
            self._fix_btn.config(state="disabled")
            return
        removable = r["kind"] == "managed" or r["kind"].startswith("untracked_")
        self._uninstall_btn.config(state="normal" if removable else "disabled")
        self._toggle_btn.config(text="Enable" if not r["enabled"] else "Disable", state="normal")
        self._fix_btn.config(state="normal" if fix else "disabled")

    def _on_right_click(self, event):
        row = self._tree.identify_row(event.y)
        if not row:
            return
        self._tree.selection_set(row)
        self._sync_buttons()
        r = self._rows.get(row)
        if not r:
            return
        # selectcolor: the check mark, otherwise dark on dark until hovered.
        menu = tk.Menu(self, tearoff=0, bg=SURF, fg=PARCH, selectcolor=AMBER,
                       activebackground=AMBERDIM, activeforeground=PARCH)
        managed = r["kind"] == "managed"
        removable = managed or r["kind"].startswith("untracked_")
        menu.add_command(label="Uninstall", command=self._on_uninstall,
                         state="normal" if removable else "disabled")
        menu.add_command(label="Enable" if not r["enabled"] else "Disable",
                         command=self._on_toggle)
        if fix := self._fix_label(r):
            menu.add_command(label=fix, command=self._on_fix)
        if managed and self._target == "client_windows":
            menu.add_separator()
            # Kept on self: a BooleanVar with no Python reference can be
            # collected while the menu is still open.
            self._pin_var = tk.BooleanVar(value=r["key"] in self._pinned_ids)
            menu.add_checkbutton(label="Keep Enabled", variable=self._pin_var,
                                 command=lambda: self._toggle_pin(r["key"]))
        if managed and r["summary"] is not None:
            versions = sorted({v for s in self._index if s.id == r["key"] for v in s.versions},
                              key=_parse_version, reverse=True)
            if versions:
                menu.add_separator()
                menu.add_command(label="Change Version", command=lambda: ModVersionWindow(
                    self, r["summary"], versions, r["installed"], list_repos(load_cfg()),
                    on_install=lambda v: self._install(r["summary"], v)))
        if managed and mod_repo_url(r["key"]):
            menu.add_separator()
            menu.add_command(label="Open Source Repo", command=lambda: webbrowser.open(mod_repo_url(r["key"])))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _on_uninstall(self):
        if self._busy:
            return
        r = self._selected_row()
        if not r:
            return
        if r["kind"].startswith("untracked_"):
            self._uninstall_untracked(r)
            return
        if r["kind"] != "managed":
            return
        others = [t for t in r["targets"] if t != self._target]
        also = (f" It's also installed for {target_label(others).replace(' only', '')} "
                f"in this game folder, which goes too." if others else "")
        if not messagebox.askyesno("Remove mod",
                f"Remove {r['name']} from your game?\n\nThis deletes its folder from "
                f"Mods/.{also} Libraries shared with other installed mods are left "
                f"in place.", parent=self):
            return
        # After the confirm, which only blocks this window: the game may have
        # been launched while it sat open.
        if not confirm_while_game_running(self, self._is_game_running,
                                          f"Removing {r['name']}"):
            return
        self._set_busy(True, f"Removing {r['name']}...")
        game_dir, name, mod_id = self._game_dir, r["name"], r["key"]
        run_bg(self, lambda: uninstall_mod(game_dir, mod_id),
               on_ok=lambda removed: self._finish(
                   f"{name} removed." if removed else f"{name} was not installed."),
               on_err=lambda e: self._finish(f"Remove failed: {e}"))

    def _uninstall_untracked(self, r):
        """Deletes a loose file/folder this manager didn't install. Permanent,
        like the managed uninstall, but spelled out: there's no source to get
        it back from."""
        name, what = r["name"], ("folder" if r["kind"] == "untracked_folder" else "file")
        if not messagebox.askyesno("Delete untracked mod",
                f"Delete {name} from Mods/?\n\nThis is a {what} copied in by hand, not "
                f"installed by the Modding Tavern, so there's nothing to re-download it "
                f"from. It's deleted from disk for good.", parent=self):
            return
        # The confirm only blocks this window; the game may have been launched
        # while it sat open.
        if not confirm_while_game_running(self, self._is_game_running, f"Deleting {name}"):
            return
        self._set_busy(True, f"Deleting {name}...")
        game_dir, key, kind = self._game_dir, r["key"], r["kind"].split("_", 1)[1]
        run_bg(self, lambda: uninstall_untracked(game_dir, key, kind),
               on_ok=lambda removed: self._finish(
                   f"{name} deleted." if removed else f"{name} was already gone."),
               on_err=lambda e: self._finish(f"Delete failed: {e}"))

    def _on_select(self):
        self._sync_buttons()
        r = self._selected_row()
        if not r or self._busy:
            return
        if r.get("withdrawn"):
            better = self._unwithdrawn(r)
            self._status.set(f"{r['name']} {r['installed']} has been withdrawn: {r['withdrawn'].reason}"
                             + (f" Update to {better.highest()}." if better
                                else " There's no other version, so disable or uninstall it."))
        elif r.get("replaced"):
            rep = r["replaced"]
            self._status.set(f"{self._name_by(r['key'])} has been replaced by "
                             f"{self._name_by(rep.by)}."
                             + (f" {rep.note}" if rep.note else ""))
        elif r.get("clashes"):
            self._status.set(" ".join(f"{r['name']} doesn't work with {self._mod_name(other)}: {inc.note}"
                                      for inc, other in r["clashes"]))
        elif r.get("missing"):
            self._status.set(f"{r['name']} needs {self._missing_text(r['missing'])}.")
        elif r.get("state") == "outdated" and r["summary"] and r["summary"].changelog:
            self._status.set(f"What's new in {r['summary'].highest()}: {r['summary'].changelog}")

    def _on_fix(self):
        r = self._selected_row()
        if not r or self._busy or not self._fix_label(r):
            return
        if r.get("withdrawn"):
            self._install(self._unwithdrawn(r))
        elif r.get("replaced"):
            self._switch(r)
        elif r.get("clashes"):
            other = self._rows.get(f"m:{r['clashes'][0][1]}")
            if other:
                self._tree.selection_set(f"m:{other['key']}")
                self._on_toggle()
        elif r.get("missing"):
            self._install_deps(r["key"], r["name"])

    def _switch(self, r):
        """Installs the replacement, through the usual install and its
        dependency prompt; the install then removes the old mod."""
        rep = r["replaced"]
        new = _highest_by_id(self._index).get(rep.by)
        if new is None:
            self._status.set(f"{rep.by} isn't available from your sources right now. "
                             f"Try Refresh.")
            return
        note = f"\n\n{rep.note}" if rep.note else ""
        old_label, new_label = self._name_by(r["key"]), self._name_by(rep.by)
        if not messagebox.askokcancel(f"Switch to {new.name}",
                f"{old_label} has been replaced by {new_label} in "
                f"{source_label(rep.source_repo)}.{note}\n\n"
                f"Switching installs {new_label}, then removes {old_label}.", parent=self):
            return
        self._install(new)

    def _on_toggle(self):
        if self._busy:
            return
        r = self._selected_row()
        if not r:
            return
        disabling = r["enabled"] is True
        off = []
        if not disabling and r["kind"] == "managed":
            recs = [{**rec, "enabled": True} if rec.get("id") == r["key"] else rec
                    for rec in self._installed_recs]
            clash = enabled_clashes(recs, self._index, self._target).get(r["key"], [])
            off = sorted({other for _inc, other in clash})
            if clash and not messagebox.askyesno("Doesn't work with an enabled mod",
                    "\n".join(f"{r['name']} doesn't work with {self._mod_name(other)}: {inc.note}"
                              for inc, other in clash)
                    + f"\n\nEnable it and disable {', '.join(self._mod_name(o) for o in off)}?",
                    parent=self):
                return
        # A disable is a rename that survives a running game; an enable may
        # write libraries back into UserLibs/.
        if not disabling and not confirm_while_game_running(
                self, self._is_game_running, f"Enabling {r['name']}"):
            return
        self._set_busy(True, f"{'Disabling' if disabling else 'Enabling'} {r['name']}...")
        game_dir, name, kind, key = self._game_dir, r["name"], r["kind"], r["key"]
        progress = lambda m: post(self, self._status.set, m)
        def toggle():
            if kind in ("managed", "untracked_folder"):
                ok = disable_mod(game_dir, key) if disabling else enable_mod(game_dir, key)
                if ok and not disabling and kind == "managed":
                    # The join prunes libraries no enabled mod pins.
                    restored = ensure_mod_libraries(game_dir, key, progress)
                    if restored:
                        progress(f"Restored {', '.join(restored)} for {name}.")
            else:
                ok = (disable_untracked_dll(game_dir, key) if disabling
                      else enable_untracked_dll(game_dir, key))
            for other in off if ok else ():
                disable_mod(game_dir, other)
            verb = "disabled" if disabling else "enabled"
            return (f"{name} {verb}." + "".join(f" Disabled {o}." for o in off)) if ok \
                else f"Couldn't {verb[:-1]} {name}."
        run_bg(self, toggle, on_ok=self._finish,
               on_err=lambda e: self._finish(f"Toggle failed: {e}"))

    def _toggle_pin(self, mod_id):
        cfg = load_cfg()
        try:
            if mod_id in self._pinned_ids:
                remove_pin(cfg, mod_id)
            else:
                add_pin(cfg, mod_id)
        except ModManagerError as e:
            self._status.set(str(e))
            return
        self._pinned_ids = {_parse_pin_entry(p)[0] for p in list_pinned(cfg)}
        if self._tree.exists(f"m:{mod_id}"):
            self._tree.item(f"m:{mod_id}", values=self._row_values(f"m:{mod_id}"))

    def _open_community(self):
        if self._community_win and self._community_win.winfo_exists():
            self._community_win.lift(); return
        self._community_win = CommunityModsWindow(
            self, self._game_dir, self._target, self._community_changed,
            self._is_game_running, self._server_scene, self._open_setup)

    def _community_changed(self):
        # Its installs dropped their own verify memo, so no forced reload.
        self._load(force=False)
        if self._on_change:
            self._on_change()

    def _on_export_modlist(self):
        if self._busy:
            return
        path = filedialog.asksaveasfilename(
            parent=self, title="Export Modlist", defaultextension=".json",
            filetypes=[("Modlist JSON", "*.json")])
        if not path:
            return
        pin = messagebox.askyesno("Pin exact versions?",
            "Pin every mod to its exact currently-installed version?\n\n"
            "Yes: a reproducible snapshot of this exact setup.\n"
            "No: each mod tracks whatever's latest when this file is later "
            "imported (a living modpack reference).", parent=self)
        try:
            modlist = export_modlist(self._game_dir, load_cfg(), self._target,
                                     pin_versions=pin)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(modlist, f, indent=2)
            note = (f" {len(modlist['untracked'])} untracked mod(s) are listed for "
                    f"reference but won't be installed by an import."
                    if modlist["untracked"] else "")
            self._status.set(
                f"Exported {len(modlist['mods'])} mod(s) to {os.path.basename(path)}.{note}")
        except Exception as e:
            messagebox.showerror("Export failed", str(e), parent=self)

    def _on_import_modlist(self):
        if self._busy:
            return
        if not self._loader_ready("this modlist"):
            return
        path = filedialog.askopenfilename(parent=self, title="Import Modlist",
            filetypes=[("Modlist JSON", "*.json")])
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                modlist = json.load(f)
        except Exception as e:
            messagebox.showerror("Import failed", f"Couldn't read that file: {e}", parent=self)
            return

        self._set_busy(True, "Resolving modlist...")
        index, game_dir, target = self._index, self._game_dir, self._target
        def resolve():
            plan = import_modlist(modlist, index, list_repos(load_cfg()), target, game_dir)
            return plan, modlist_import_disables(game_dir, plan)
        run_bg(self, resolve, on_ok=lambda r: self._confirm_import(*r),
               on_err=lambda e: self._set_busy(False, f"Import failed: {e}"))

    def _confirm_import(self, plan, to_disable):
        self._set_busy(False)
        all_mods = plan.roots + plan.dependencies
        lines = []
        if all_mods:
            lines.append("Will install:")
            lines += [f"  • {m.id} {m.version}" for m in all_mods]
        if plan.replaced:
            lines.append("Replaced since this modlist was made, so the new mod is used:")
            lines += [f"  • {old_id} → {new_id}" for old_id, new_id in plan.replaced]
        if plan.withdrawn:
            lines.append("Withdrawn since this modlist was made, so the latest of its major (or of the mod) is used:")
            lines += [f"  • {mid} {v}: {why}" for mid, v, why in plan.withdrawn]
        if plan.clashes:
            lines.append("Don't work together, but are both in this modlist:")
            lines += [f"  • {' and '.join(sorted(inc.below))}: {inc.note}" for inc in plan.clashes]
        if to_disable:
            lines.append("Will disable (not in this modlist):")
            lines += [f"  • {mid}" for mid in to_disable]
        if plan.unresolved:
            lines.append("Could not resolve (add the right source, then re-import):")
            lines += [f"  • {mid}" + (f" {v}" if v else "") for mid, v in plan.unresolved]
            if plan.hinted_repos:
                lines.append("This modlist expects sources: " + ", ".join(plan.hinted_repos))
        if plan.no_build:
            lines.append(f"Left out - no {target_label([plan.target]).replace(' only', '')} "
                         f"build, so they can't run here:")
            lines += [f"  • {mid} {v}" for mid, v in plan.no_build]
        if plan.untracked:
            lines.append("Not included - the machine this came from also ran these, "
                         "installed by hand. Copy them across yourself if you need them:")
            lines += [f"  • {u['name']}" for u in plan.untracked]
        if plan.blocking:
            messagebox.showerror("Modlist has unresolved mods", "\n".join(lines), parent=self)
            return
        if not all_mods and not to_disable:
            messagebox.showinfo("Nothing to import",
                "\n".join(lines + ["", "There's nothing new to install or disable."])
                if plan.untracked or plan.no_build else
                "This modlist has nothing new to install or disable.", parent=self)
            return
        if not messagebox.askyesno("Import modlist",
                "\n".join(lines) + "\n\nInstall these now?", parent=self):
            return
        if not confirm_while_game_running(self, self._is_game_running,
                                          "Importing a modlist"):
            return

        self._set_busy(True, "Installing...")
        game_dir = self._game_dir
        msg = f"Imported {len(plan.roots)} mod(s)."
        if to_disable:
            msg += f" Disabled {len(to_disable)}."
        run_bg(self, lambda: apply_import(game_dir, plan,
                                          lambda m: post(self, self._status.set, m)),
               on_ok=lambda _: self._finish(msg),
               on_err=lambda e: self._finish(f"Import failed: {e}"))


class ModVersionWindow(_Dialog):
    """Every published version of one mod, with each one's requirements
    fetched lazily (the index doesn't carry them)."""
    _COLS   = ("version", "installed", "requires")
    _WIDTHS = (100,       80,          360)

    def __init__(self, parent, mod, versions, installed_version, repo_bases, on_install):
        self._mod = mod
        self._versions = versions
        self._installed_version = installed_version
        self._repo_bases = repo_bases
        self._on_install = on_install
        self._closed = False
        super().__init__(parent, f"{mod.name} - Change Version", "580x380", (480, 260))
        self._load_requires()

    def _build(self):
        _window_header(self, f"{self._mod.name} — Versions")

        tk.Label(self,
            text="Every release this mod has published, newest first. Mod authors "
                 "don't provide a release date, so none is shown here.",
            bg=BG, fg=MUTED, font=("Segoe UI",9), wraplength=540, justify="left"
        ).pack(anchor="w", padx=16, pady=(10,6))

        table_wrap = tk.Frame(self, bg=BG)
        table_wrap.pack(fill="both", expand=True, padx=16)
        self._tree = _mk_tree(table_wrap, self._COLS, self._WIDTHS, height=10)
        self._tree.tag_configure("installed", foreground=GREEN)
        self._tree.bind("<Double-1>", lambda e: self._on_install_click())
        for v in self._versions:
            mine = v == self._installed_version
            self._tree.insert("", "end", iid=v, values=(v, "Yes" if mine else "", "..."),
                              tags=("installed",) if mine else ())
        if self._versions:
            self._tree.selection_set(self._versions[0])

        bar = tk.Frame(self, bg=BG)
        bar.pack(fill="x", padx=16, pady=(8,4))
        _btn(bar, "Install Selected", self._on_install_click, style="primary",
             font=("Segoe UI",9), pady=5, padx=14).pack(side="left")

        self._status = tk.StringVar(value="Loading version details...")
        tk.Label(self, textvariable=self._status, bg=BG, fg=CYAN,
                 font=("Segoe UI",9), wraplength=540, justify="left"
        ).pack(anchor="w", padx=16, pady=(0,10))

    def _load_requires(self):
        mod, repo_bases, versions = self._mod, self._repo_bases, self._versions
        def fetch():
            for v in versions:
                if self._closed:
                    return
                try:
                    deps = _fetch_manifest(repo_bases, mod.id, v, prefer_repo=mod.source_repo).dependencies
                    text = ", ".join(f"{dep_id}>={min_v}" for dep_id, min_v in sorted(deps.items())) or "-"
                except Exception:
                    text = "?"
                post(self, self._apply_requires, v, text)
        run_bg(self, fetch, on_ok=lambda _: self._status.set(""))

    def _apply_requires(self, version, text):
        if self._tree.exists(version):
            values = list(self._tree.item(version, "values"))
            values[2] = text
            self._tree.item(version, values=values)

    def _on_install_click(self):
        sel = self._tree.selection()
        if not sel:
            return
        self.destroy()
        self._on_install(sel[0])

    def destroy(self):
        self._closed = True   # stops the manifest fetches early
        super().destroy()
