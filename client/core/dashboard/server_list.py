"""The server rows and their toolbar, shared by Saved & recent and Community servers."""

import tkinter as tk

from client.core.auth import split_host_port
from client.core.launch_history import DEFAULT_PORT, saved_target

from .viewport import viewport
from .widgets import BORDER, FOCUS, SECONDARY, SURF, SURF2, UI, button, frame, label, styles


def split_address(address):
    """(host, port), both text, from a listing or whatever was typed."""
    host, port = split_host_port(address)
    return host, str(port or DEFAULT_PORT)


def server_address(host, port=DEFAULT_PORT):
    if str(port) == DEFAULT_PORT:
        return host
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"{host}:{port}"


def favorite_key(record):
    """Identify a favorite by address and connection type."""
    target = saved_target(record)
    if target is not None:
        return target.key
    if isinstance(record, dict):
        return record.get("ip"), str(record.get("port") or DEFAULT_PORT), record.get("kind") or "official"
    return None


class _ServerRow(tk.Frame):
    def __init__(self, parent, server, name, address, metadata, players, ping):
        super().__init__(parent, takefocus=False, cursor="hand2", highlightthickness=1)
        self.server = server
        self.identity = frame(self, SURF)
        self.identity.grid(row=0, column=0, sticky="nsew", padx=12, pady=8)
        self.columnconfigure(0, weight=1)
        self.name = label(self.identity, name, size=10, weight="bold", width=1,
                          wraplength=185, justify="left")
        self.address = label(self.identity, address, size=9, color=SECONDARY, width=1,
                             wraplength=185, justify="left")
        self.names = [self.name, self.address]
        self.meta = None
        if metadata:
            self.meta = label(self.identity, metadata, size=9, color=SECONDARY, width=1,
                              wraplength=185, justify="left")
            self.names.append(self.meta)
        for widget in self.names:
            widget.pack(fill="x")
        self.identity.bind("<Configure>", self._wrap, add="+")
        self.ping = None
        self.metrics = None
        self.players = None
        self.compact = None
        if players:
            self.metrics = frame(self, SURF)
            self.players = label(self.metrics, players, size=9, weight="bold")
            self.ping = label(self.metrics, size=9)
            self._layout_metrics(True)
            self.bind("<Configure>", lambda event: self._layout_metrics(event.width < 420), add="+")
        self.ping_role = SECONDARY
        self.set_ping(*ping)
        self.paint(False)

    def _wrap(self, event):
        width = max(35, event.width)
        for widget in self.names:
            if int(widget.cget("wraplength")) != width:
                widget.configure(wraplength=width)

    def _layout_metrics(self, compact):
        if compact == self.compact:
            return
        self.compact = compact
        self.players.pack_forget()
        self.ping.pack_forget()
        if compact:
            self.identity.grid_configure(pady=(8, 3))
            self.metrics.grid(row=1, column=0, sticky="w", padx=12, pady=(0, 8))
            self.players.pack(side="left", padx=(0, 10))
            self.ping.pack(side="left")
        else:
            self.identity.grid_configure(pady=8)
            self.metrics.grid(row=0, column=1, sticky="e", padx=(0, 12), pady=8)
            self.players.pack(anchor="e")
            self.ping.pack(anchor="e")

    def set_ping(self, text, role):
        self.ping_role = role
        if self.ping is not None:
            self.ping.configure(text=text)
            styles(self.ping).bind(self.ping, fg=role)

    def paint(self, selected):
        surface = SURF2 if selected else SURF
        ink = "SURF2_TEXT" if selected else "PARCH"
        styles(self).bind(self, bg=surface, highlightbackground="FOCUS" if selected else surface,
                          highlightcolor=FOCUS)
        styles(self.identity).bind(self.identity, bg=surface)
        for widget in self.names:
            styles(widget).bind(widget, bg=surface, fg=ink if selected or widget is self.name else SECONDARY)
        if self.metrics is not None:
            styles(self.metrics).bind(self.metrics, bg=surface)
            styles(self.players).bind(self.players, bg=surface, fg=ink)
            styles(self.ping).bind(self.ping, bg=surface, fg=self.ping_role)


class ServerList(tk.Frame):
    """A keyboard-selectable list that shares the dashboard's scrollbar."""

    def __init__(self, parent, describe, on_selection, on_connect):
        super().__init__(parent, highlightthickness=1)
        styles(self).bind(self, bg=BORDER, highlightbackground=BORDER)
        self._describe = describe
        self._on_selection = on_selection
        self._on_connect = on_connect
        self.rows = []
        self._rows = {}
        self._selected = None
        self._focus_row = None
        empty_surface = self._empty_surface = frame(self, SURF)
        self._empty = label(empty_surface, color=SECONDARY, width=1, wraplength=220, justify="left")
        self._empty.pack(fill="x", padx=14, pady=14)
        empty_surface.bind("<Configure>", self._wrap_empty, add="+")

    @property
    def selected(self):
        return self._selected.server if self._selected is not None else None

    def _wrap_empty(self, event):
        self._empty.configure(wraplength=max(35, event.width - 28))

    def set_servers(self, servers, empty):
        selection = self.selected
        old_rows = self._rows
        self._rows = {}
        self.rows = []
        self._selected = None
        self._empty_surface.pack_forget()
        for row in old_rows.values():
            row.pack_forget()
        for server in servers:
            row = old_rows.pop(id(server), None)
            if row is None:
                row = _ServerRow(self, server, *self._describe(server))
                self._bind_row(row)
            self.rows.append(row)
            self._rows[id(server)] = row
            row.pack(fill="x", pady=(0, 1))
        for row in old_rows.values():
            if row is self._focus_row:
                self._focus_row = None
            row.destroy()
        if self.rows:
            self.rows[-1].pack_configure(pady=0)
        else:
            self._empty.configure(text=empty)
            self._empty_surface.pack(fill="x")
        self.select(selection)

    def select(self, server):
        row = self._rows.get(id(server))
        if self._selected is not None and row is not self._selected:
            self._selected.paint(False)
        self._selected = row
        focus_row = row or (self.rows[0] if self.rows else None)
        if focus_row is not self._focus_row:
            if self._focus_row is not None:
                self._focus_row.configure(takefocus=False)
            if focus_row is not None:
                focus_row.configure(takefocus=True)
            self._focus_row = focus_row
        if row is not None:
            row.paint(True)
        self._on_selection()

    def set_ping(self, server, text, role):
        row = self._rows.get(id(server))
        if row is not None:
            row.set_ping(text, role)

    def _bind_row(self, row):
        controls = [row]
        for widget in controls:
            controls.extend(widget.winfo_children())
            widget.bind("<Button-1>", lambda _event: self._activate(row))
            widget.bind("<Double-Button-1>", lambda _event: self._open(row))
        row.bind("<FocusIn>", lambda _event: self.select(row.server))
        row.bind("<Return>", lambda _event: self._open(row))
        row.bind("<space>", lambda _event: self._activate(row))
        row.bind("<Up>", lambda _event: self._move(row, -1))
        row.bind("<Down>", lambda _event: self._move(row, 1))

    def _activate(self, row):
        row.focus_set()
        self.select(row.server)
        return "break"

    def _open(self, row):
        self.select(row.server)
        self._on_connect()
        return "break"

    def _move(self, row, step):
        index = min(len(self.rows) - 1, max(0, self.rows.index(row) + step))
        return self._activate(self.rows[index])


class ServerActions(tk.Frame):
    """Keep the pin and connect controls together when the toolbar wraps."""

    def __init__(self, parent, is_pinned, on_pin, *, action_parent=None):
        self._docked = action_parent is not None
        super().__init__(action_parent if self._docked else parent, padx=12 if self._docked else 0,
                         pady=6 if self._docked else 0, highlightthickness=int(self._docked))
        styles(self).bind(self, bg=SURF, highlightbackground=BORDER)
        self.pack(fill="x", pady=0 if self._docked else (0, 8))
        self._is_pinned = is_pinned
        self._on_pin = on_pin
        self._target = None
        self._secondary = self._connect = None
        self.pin_button = None
        self._stacked = None
        self.columnconfigure(1, weight=1)
        self._viewport = action_parent if self._docked else viewport(self)
        self._resize_id = self._viewport.bind("<Configure>", self._reflow, add="+")

    def add_pin_button(self):
        if self._is_pinned is not None and self._on_pin is not None:
            self.pin_button = button(self, "Pin", self._toggle_pin, compact=True)
            self.pin_button.configure(font=(UI, 9, "bold"), width=5, padx=7, state="disabled")
            self.pin_button.bind("<Return>", self._keyboard_pin)
        return self.pin_button

    def show_controls(self, secondary, connect):
        if self._secondary is not None:
            self._secondary.grid_remove()
        self._secondary, self._connect = secondary, connect
        self._stacked = None
        self._reflow()

    def _reflow(self, event=None):
        if self._secondary is None or (event is not None and event.widget is not self._viewport):
            return
        width = self._viewport.winfo_width()
        needed = self._secondary.winfo_reqwidth() + self._connect.winfo_reqwidth() + 6
        if self.pin_button is not None:
            needed += self.pin_button.winfo_reqwidth() + 6
        # The footer's parent is already inside the dashboard's page gutter.
        padding = 26 if self._docked else 62
        stacked = self.pin_button is not None and needed > width - padding
        if stacked == self._stacked:
            return
        self._stacked = stacked
        self._secondary.grid(row=0, column=0, columnspan=4 if stacked else 1,
                             sticky="w", pady=(0, 6) if stacked else 0)
        if self.pin_button is not None:
            self.pin_button.grid(row=int(stacked), column=2, sticky="e")
        self._connect.grid(row=int(stacked), column=3, sticky="e", padx=(6, 0))

    def update_pin(self, target):
        self._target = target
        if self.pin_button is not None:
            pinned = target is not None and self._is_pinned(target)
            self.pin_button.configure(text="Unpin" if pinned else "Pin", state="normal" if target else "disabled")
            styles(self.pin_button).bind(self.pin_button, bg="ACTIVE_TAB" if pinned else SURF2,
                                         fg="ACTIVE_TEXT" if pinned else "SURF2_TEXT")
        self._reflow()

    def _toggle_pin(self):
        if self._target is not None:
            self._on_pin(self._target)
            if self.winfo_exists():
                self.update_pin(self._target)

    def _keyboard_pin(self, _event):
        self.pin_button.invoke()
        return "break"

    def close_dock(self):
        if self._docked and self.winfo_exists():
            self.destroy()

    def destroy(self):
        self._viewport.unbind("<Configure>", self._resize_id)
        super().destroy()
