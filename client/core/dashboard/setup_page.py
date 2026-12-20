"""Setup: installs the patch, MelonLoader and TavernLib."""

import tkinter as tk

from tavern_shared.mods_window import SetupSteps

from .tool_page import ToolPage, wrap
from .widgets import BORDER, SECONDARY, SURF, button, card, frame, label, styles


class SetupPage(SetupSteps, ToolPage):
    """SetupSteps as a page."""

    def __init__(self, parent, launcher, exe, install_melonloader=False):
        super().__init__(parent)
        self._launcher = launcher
        self._start_steps(exe, launcher._refresh_setup_alert, launcher._on_setup_installed,
                          launcher._game_is_running, install_melonloader)
        self._rows = []
        self._row_mode = None
        self._build()
        self._track_viewport(self._reflow)
        self._refresh_states()

    def _build(self):
        self._hint = label(self, "Install these in order, or let Automatic setup do all three. If a download keeps "
                                 "failing, the launcher shows how to install it by hand.",
                           color=SECONDARY, wraplength=230, justify="left")
        self._hint.pack(fill="x", pady=(0, 10))
        self._auto_btn = button(self, "Automatic setup", self._on_automatic_setup, primary=True, compact=True)
        self._auto_btn.pack(anchor="w", pady=(0, 12))
        self._status = tk.StringVar(self)
        self._banner = frame(self, SURF, border=True)
        self._progress = label(self._banner, textvariable=self._status, weight="bold", size=9,
                               justify="left", wraplength=225)
        self._progress.pack(fill="x", padx=12, pady=8)

        self._panel, steps = card(self, "In this order")
        self._panel.pack(fill="x")
        self._patch_btn = self._mod_row(steps, "Patch", "Lets the game host and join custom servers.",
                                        self._on_patch_click)
        self._ml_btn = self._mod_row(steps, "MelonLoader", "Loads game mods.", self._on_melonloader_click,
                                     divider=True)
        self._tl_btn = self._mod_row(steps, "TavernLib", "Adds support for The Modding Tavern servers.",
                                     self._on_tavernlib_click, divider=True)
        self._manual_bar = frame(self)
        self._manual_btn = button(self._manual_bar, "Manual install…", self._open_manual, compact=True)
        self._manual_btn.pack(side="left", pady=(12, 0))
        self._status.trace_add("write", self._show_progress)

    def _mod_row(self, parent, title, description, on_click, *, divider=False):
        if divider:
            frame(parent, BORDER, height=1).pack(fill="x", pady=(10, 0))
        row = frame(parent)
        row.pack(fill="x", pady=(10, 0))
        row.columnconfigure(0, weight=1)
        details = frame(row)
        details.grid(row=0, column=0, sticky="ew")
        label(details, title, weight="bold").pack(fill="x")
        copy = label(details, description, size=9, color=SECONDARY, wraplength=225, justify="left")
        copy.pack(fill="x", pady=(3, 0))
        note_text = tk.StringVar(self)
        note = label(details, size=9, color=SECONDARY, wraplength=225, justify="left", textvariable=note_text)
        note.pack(fill="x", pady=(3, 0))

        controls = frame(row)
        state = label(controls, "Checking…", size=8, color=SECONDARY)
        action = button(controls, "…", on_click, compact=True)
        action.configure(width=11)
        action._notevar = note_text
        action._notelabel, action._state_label = note, state
        self._rows.append((copy, note, controls, state, action))
        return action

    _STATE_LABEL = {
        "missing":    ("Not installed", SECONDARY),
        "outdated":   ("Update available", "STATUS_WARNING"),
        "damaged":    ("Needs repair", "STATUS_ERROR"),
        "unrecorded": ("Installed", "STATUS_WARNING"),
        "unknown":    ("Installed", SECONDARY),
        "current":    ("Up to date", "STATUS_OK"),
    }

    def _set_note(self, action, note, state):
        text, tone = self._STATE_LABEL[state]
        action._state_label.configure(text=text)
        action._notevar.set(note)
        styles(self).bind(action._state_label, fg=tone)
        styles(self).bind(action._notelabel, fg=SECONDARY if state == "current" else tone)

    def _show_manual_bar(self, show):
        if show:
            self._manual_bar.pack(fill="x")
        else:
            self._manual_bar.pack_forget()

    def _show_progress(self, *_):
        if self._status.get():
            if not self._banner.winfo_manager():
                self._banner.pack(fill="x", before=self._panel, pady=(0, 12))
        else:
            self._banner.pack_forget()

    def _reflow(self, _event=None):
        width = self._page_width()
        action_width = max(action.winfo_reqwidth() for *_, action in self._rows)
        stacked = width - 36 - action_width < 210
        if self._row_mode != stacked:
            self._row_mode = stacked
            for _, _, controls, state, action in self._rows:
                controls.grid(row=int(stacked), column=int(not stacked), sticky="ew" if stacked else "e",
                              padx=(0 if stacked else 12, 0), pady=(7 if stacked else 0, 0))
                controls.columnconfigure(0, weight=int(stacked))
                state.grid(row=0, column=0, sticky="w" if stacked else "e", padx=(0, 6 if stacked else 0))
                action.grid(row=int(not stacked), column=int(stacked), sticky="e",
                            pady=(0 if stacked else 4, 0))
        wrap(self._hint, width)
        wrap(self._progress, max(190, width - 28))
        for copy, note, _, state, _ in self._rows:
            rail = 0 if stacked else max(action_width, state.winfo_reqwidth()) + 12
            available = max(140, width - 36 - rail)
            wrap(copy, available)
            wrap(note, available)

    @property
    def busy(self):
        return self._busy

    def close(self):
        if self._launcher._setup_win is self:
            self._launcher._setup_win = None
            # Leaving during a check drops its result, so ask for a fresh one.
            self._launcher._refresh_setup_alert()
