"""Saved & recent: the player's favorites and the servers they last joined."""

import tkinter as tk

from client.core.config import load_cfg, save_cfg
from client.core.launch_history import DEFAULT_PORT, saved_target

from .server_list import ServerActions, ServerList, favorite_key, server_address, split_address
from .widgets import BG, FOCUS, SECONDARY, SURF, SURF2, UI, button, frame, label, styles, text_field


class SavedServersPage(tk.Frame):
    """on_target(LaunchTarget) gets the server picked with Connect. The pin
    button shows only with is_pinned and on_pin."""

    def __init__(self, parent, on_target, *, is_pinned=None, on_pin=None, action_parent=None):
        super().__init__(parent)
        styles(self).bind(self, bg=BG)
        self._on_target = on_target
        self._source = "saved_servers"
        self._form = None
        self._form_source = None
        self._favorites = []
        self._recent = []

        tabs = frame(self)
        tabs.pack(fill="x", pady=(0, 10))
        self.favorite_tab = button(tabs, "Favorites", lambda: self._show("saved_servers"), compact=True)
        self.favorite_tab.pack(side="left")
        self.recent_tab = button(tabs, "Recent", lambda: self._show("recent_servers"), compact=True)
        self.recent_tab.pack(side="left", padx=(6, 0))

        panel = frame(self, SURF, border=True)
        panel.pack(fill="x")
        self._panel = frame(panel)
        self._panel.pack(fill="x", padx=12, pady=12)
        self._heading = frame(self._panel)
        self._heading.pack(fill="x", pady=(0, 8))
        self._count = label(self._heading, color=SECONDARY, size=9)
        self._count.pack(side="left")
        self.add_button = button(self._heading, "Add server", self._add_manual, compact=True)

        actions = self._actions = self.action_bar = ServerActions(self._panel, is_pinned, on_pin,
                                                                   action_parent=action_parent)
        self.remove_button = button(actions, "Remove", self._remove, compact=True)
        self.save_button = button(actions, "Save favorite", self._save_recent, compact=True)
        self.pin_button = actions.add_pin_button()
        self.connect_button = button(actions, "Connect", self._connect, primary=True, compact=True)
        for control in (self.remove_button, self.save_button, self.connect_button):
            control.configure(font=(UI, 9, "bold"), padx=7)
        self.server_list = ServerList(self._panel, self._describe, self._update_actions, self._connect)
        self.server_list.pack(fill="x")
        self._show("saved_servers")

    def destroy(self):
        self.action_bar.close_dock()
        super().destroy()

    @staticmethod
    def _entries(config, key):
        rows = config.get(key, [])
        return [row for row in rows if isinstance(row, dict) and isinstance(row.get("ip"), str) and
                row["ip"].strip()] if isinstance(rows, list) else []

    @staticmethod
    def _describe(server):
        host = server["ip"]
        metadata = "Headless" if server.get("kind") == "headless" else ""
        return (server.get("name") or host, server_address(host, server.get("port") or DEFAULT_PORT),
                metadata, "", ("", SECONDARY))

    def _show(self, source):
        self._source = source
        config = load_cfg()
        self._favorites = self._entries(config, "saved_servers")
        self._recent = self._entries(config, "recent_servers")
        favorites = source == "saved_servers"
        for tab, active in ((self.favorite_tab, favorites), (self.recent_tab, not favorites)):
            styles(tab).bind(tab, bg="ACTIVE_TAB" if active else SURF2,
                             fg="ACTIVE_TEXT" if active else "SURF2_TEXT",
                             highlightbackground=FOCUS if active else BG)
        self.add_button.pack_forget()
        if favorites:
            self.add_button.pack(side="right")
        self._actions.show_controls(self.remove_button if favorites else self.save_button, self.connect_button)
        if self._form is not None:
            if self._form_source == source:
                self._form.pack(fill="x", before=self.server_list, pady=(0, 8))
            else:
                self._form.pack_forget()
        servers = self._favorites if favorites else self._recent
        noun = "favorite" if favorites else "server"
        self._count.configure(text=f"{len(servers)} {noun if len(servers) == 1 else noun + 's'}")
        empty = ("Add a server by address or save one from the community list." if favorites
                 else "Servers you join will appear here.")
        self.server_list.set_servers(servers, empty)

    def _connect(self):
        target = saved_target(self.server_list.selected)
        if target is not None:
            self._on_target(target)

    def _is_saved(self, record):
        key = favorite_key(record)
        return any(favorite_key(server) == key for server in self._favorites)

    def _update_actions(self):
        server = self.server_list.selected
        target = saved_target(server)
        state = "normal" if server is not None else "disabled"
        self.connect_button.configure(state="normal" if target is not None else "disabled")
        self.remove_button.configure(state=state)
        saved = server is not None and self._is_saved(server)
        self.save_button.configure(text="Saved" if saved else "Save favorite", state="disabled" if saved else state)
        self._actions.update_pin(target)

    def _remove(self):
        server = self.server_list.selected
        if server is None:
            return
        config = load_cfg()
        entries = self._entries(config, "saved_servers")
        if server in entries:
            entries.remove(server)
            config["saved_servers"] = entries
            save_cfg(config)
        self._show(self._source)

    def _save_favorite(self, record):
        config = load_cfg()
        self._favorites = favorites = self._entries(config, "saved_servers")
        if not self._is_saved(record):
            favorites.append(record)
            config["saved_servers"] = favorites
            save_cfg(config)
        self._show(self._source)
        source = self._favorites if self._source == "saved_servers" else self._recent
        key = favorite_key(record)
        match = next((server for server in source if favorite_key(server) == key), None)
        self.server_list.select(match)

    def _add_manual(self):
        self._open_form()

    def _save_recent(self):
        server = self.server_list.selected
        if server is None:
            return
        host = server["ip"]
        if server.get("name") and server["name"] != host:
            self._save_favorite({**server, "port": server.get("port") or DEFAULT_PORT})
        else:
            self._open_form(server)

    def _close_form(self):
        if self._form is not None:
            self._form.destroy()
            self._form = None
            self._form_source = None

    def _open_form(self, server=None):
        self._close_form()
        self._form_source = self._source
        self._form = frame(self._panel, SURF2, border=True)
        self._form.pack(fill="x", before=self.server_list, pady=(0, 8))
        body = frame(self._form)
        body.pack(fill="x", padx=12, pady=12)
        server = server or {}
        address = tk.StringVar(body, server.get("ip", ""))
        port = tk.StringVar(body, server.get("port") or "")
        name = tk.StringVar(body, server.get("name") or "")
        error = tk.StringVar(body)
        fields = frame(body)
        fields.pack(fill="x")
        fields.columnconfigure(0, weight=1)
        host_field, host_entry = text_field(fields, "Server address", address, size=7)
        port_field, port_entry = text_field(fields, "Port", port, size=4)
        name_field, name_entry = text_field(fields, "Display name", name, size=7)
        host_field.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        port_field.grid(row=0, column=1, sticky="ew")
        name_field.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        validation = label(body, textvariable=error, color="STATUS_ERROR", size=9, width=1, justify="left")
        validation.pack(fill="x")
        validation.bind("<Configure>", lambda event: validation.configure(wraplength=event.width), add="+")

        def save(_event=None):
            host, typed_port = split_address(address.get())
            resolved_port = port.get().strip() or typed_port
            if not host or any(char.isspace() for char in host):
                error.set("Enter a server address.")
                host_entry.focus_set()
                return "break"
            if not resolved_port.isascii() or not resolved_port.isdecimal() or len(resolved_port) > 5 or not 0 < int(resolved_port) <= 65535:
                error.set("Enter a port from 1 to 65535.")
                port_entry.focus_set()
                return "break"
            self._close_form()
            self._save_favorite({**server, "ip": host, "port": str(int(resolved_port)), "name": name.get().strip() or host})
            return "break"

        actions = frame(body)
        actions.pack(fill="x", pady=(4, 0))
        cancel = button(actions, "Cancel", self._close_form, compact=True)
        submit = button(actions, "Save server", save, primary=True, compact=True)
        for control, side in ((cancel, "left"), (submit, "right")):
            control.configure(font=(UI, 9, "bold"), padx=7)
            control.pack(side=side)
        for entry in (host_entry, port_entry, name_entry):
            entry.bind("<Return>", save)
        (name_entry if server else host_entry).focus_set()
