"""Manage add-ons: the client's version of tavern_shared.addon_manager_window."""

import tkinter as tk

from client.core import addon_loader
from tavern_shared.addon_manifest import is_dependency_installed, load_addon_manifest

from .tool_page import ToolPage, wrap
from .widgets import (
    BORDER, FIELD, FOCUS, PARCH, SECONDARY, SURF, UI, button, card, frame, label, styles,
)

_STATE_TONES = {"loaded": "STATUS_OK", "failed": "STATUS_ERROR", "built_in": "STATUS_WARNING"}


class AddonsPage(ToolPage):
    def __init__(self, parent, launcher, *, action_parent):
        super().__init__(parent)
        self._enabled = {}      # folder name -> BooleanVar
        self._wrapped = []      # (label, how much narrower than the page it is)
        game_dir = launcher._current_game_dir()

        self._text(self, "Add-ons are optional features from the addons folder next to this launcher. Be careful "
                         "with any that don't come from the official TavernLauncher download.", 0).pack(fill="x")
        if game_dir is None:
            self._text(self, "Choose your game in Setup & Tools to see which required mods are installed.",
                       0).pack(fill="x", pady=(8, 0))
        panel, body = card(self, "Available add-ons")
        panel.pack(fill="x", pady=(12, 0))
        names = addon_loader.discover_addons()
        if not names:
            self._text(body, "No add-ons found in the addons folder next to this program.", 36).pack(
                fill="x", pady=(8, 0))
        enabled = addon_loader.load_enabled_addon_names()
        for index, name in enumerate(names):
            if index:
                frame(body, BORDER, height=1).pack(fill="x", pady=(10, 0))
            self._add_row(body, name, name in enabled, game_dir)

        self.action_bar = frame(action_parent, SURF, border=True)
        self.action_bar.pack(fill="x")
        self._status = tk.StringVar(self, "Changes apply after a restart.")
        button(self.action_bar, "Save", self._save, primary=True, compact=True).pack(side="right", padx=12, pady=6)
        label(self.action_bar, textvariable=self._status, size=9, color=SECONDARY, width=1).pack(
            side="left", fill="x", expand=True, padx=(12, 0))
        self._track_viewport(self._reflow)

    def _text(self, parent, text, inset, color=SECONDARY):
        widget = label(parent, text, size=9, color=color, justify="left", wraplength=240)
        self._wrapped.append((widget, inset))
        return widget

    def _add_row(self, body, name, enabled, game_dir):
        info = load_addon_manifest(addon_loader.addons_dir(), name)
        row = frame(body)
        row.pack(fill="x", pady=(10, 0))
        chosen = self._enabled[name] = tk.BooleanVar(self, enabled)
        toggle = tk.Checkbutton(row, text=f"{info['name']}  v{info['version']}", variable=chosen,
                                font=(UI, 10, "bold"), bd=0, padx=0, highlightthickness=1, anchor="w",
                                justify="left", takefocus=True, wraplength=220)
        styles(self).bind(toggle, bg=SURF, fg=PARCH, activebackground=SURF, activeforeground="PANEL_ACCENT",
                          selectcolor=FIELD, highlightbackground=SURF, highlightcolor=FOCUS)
        toggle.pack(fill="x")
        details = frame(row)
        details.pack(fill="x", padx=(22, 0))
        self._text(details, f"by {info['author']}", 58).pack(fill="x")
        for folder, required in (("Mods", info["required_mods"]), ("Plugins", info["required_plugins"])):
            for entry in required:
                found = is_dependency_installed(game_dir, entry["filename"], folder)
                self._text(details, f"●  Needs {entry['title']}" + ("" if found else " (not installed)"), 58,
                           "STATUS_OK" if found else "STATUS_ERROR").pack(fill="x", pady=(2, 0))
        self._add_result(details, addon_loader.LOAD_RESULTS.get(name), enabled)

    def _add_result(self, parent, result, enabled):
        """What happened to this add-on when the launcher started."""
        if result is None:
            if enabled:
                self._text(parent, "Enabled since this start: restart to load it.", 58).pack(fill="x", pady=(2, 0))
            return
        self._text(parent, result["message"], 58, _STATE_TONES.get(result["state"], SECONDARY)).pack(
            fill="x", pady=(2, 0))
        if not result.get("detail"):
            return
        box = tk.Text(parent, font=("Consolas", 8), relief="flat", height=8, width=1, wrap="word", bd=4)
        styles(self).bind(box, bg=FIELD, fg="FIELD_TEXT")
        box.insert("1.0", result["detail"])
        box.configure(state="disabled")

        def toggle():
            if box.winfo_manager():
                box.pack_forget()
                show.configure(text="Show error")
            else:
                box.pack(fill="x", pady=(4, 0))
                show.configure(text="Hide error")

        show = button(parent, "Show error", toggle, compact=True)
        show.pack(anchor="w", pady=(4, 0))

    def _reflow(self, _event=None):
        width = self._page_width()
        for widget, inset in self._wrapped:
            wrap(widget, max(160, width - inset))

    def _save(self):
        addon_loader.save_enabled_addon_names({name for name, var in self._enabled.items() if var.get()})
        self._status.set("Saved. Restart the launcher to apply.")
