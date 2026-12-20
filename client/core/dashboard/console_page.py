"""Remote console: a server's console, reached with a console_token from its owner."""

import threading
import tkinter as tk

from client.core.auth import split_host_port
from tavern_shared.console_commands import CONSOLE_COMMANDS
from tavern_shared.theme import AMBER, CYAN, GREEN, MONO, RED
from tavern_shared.ws_console_client import WsConsoleClient

from .appearance import readable
from .tool_page import ToolPage
from .widgets import FIELD, SECONDARY, SURF, SURF2, button, card, frame, label, scrollbar, styles, text_field


class RemoteConsolePage(ToolPage):
    """Lets a player connect to a server owner's console *remotely*,
    authenticating with a console_token the owner shares with them
    directly — never anything read from a local file, unlike server.exe's
    own ConsoleWindow, since (unlike a server admin talking to their own
    locally-running game) there's no local console_token.txt for this
    launcher to trust in the first place."""

    def __init__(self, parent, launcher):
        super().__init__(parent)
        self._ws_client = None
        self._connected = False
        self._pending_lines = []
        self._early_disconnect = None
        self.v_host = tk.StringVar(self, launcher.v_ip.get().strip())
        self.v_token = tk.StringVar(self)
        self._connect_status = tk.StringVar(self)
        panel, content = card(self, "Server connection")
        panel.pack(fill="x")
        host, host_entry = text_field(content, "Server address", self.v_host)
        host.pack(fill="x", pady=(8, 6))
        token, token_entry = text_field(content, "Console token", self.v_token)
        token_entry.configure(show="●")
        token.pack(fill="x")
        label(content, "Ask the server owner for their console token.", size=9,
              color=SECONDARY, wraplength=240, justify="left").pack(fill="x", pady=(4, 8))
        label(content, textvariable=self._connect_status, size=9, color="STATUS_ERROR",
              wraplength=240, justify="left").pack(fill="x")
        self._connect_btn = button(content, "Connect", self._attempt_connect, primary=True)
        self._connect_btn.pack(fill="x", pady=(8, 0))
        host_entry.bind("<Return>", lambda event: token_entry.focus_set())
        token_entry.bind("<Return>", lambda event: self._attempt_connect())

    def _attempt_connect(self):
        if self._connect_btn.cget("state") == "disabled":
            return
        # The console has its own port: a game port typed with the host is dropped.
        host = split_host_port(self.v_host.get())[0] or "127.0.0.1"
        token = self.v_token.get().strip()
        if not token:
            self._connect_status.set("Enter the console token.")
            return
        self._connect_btn.configure(state="disabled", text="Connecting…")
        self._connect_status.set("")
        self._pending_lines.clear()
        self._early_disconnect = None
        client = self._ws_client = WsConsoleClient()

        def worker():
            try:
                ok, message = client.connect(
                    host, token, on_line=lambda line: self.after(0, self._receive, client, line),
                    on_disc=lambda reason: self.after(0, self._lost, client, reason))
            except Exception as error:
                ok, message = False, str(error)
            if self._closed:
                client.disconnect()
                return
            self.after(0, self._connection_result, client, host, ok, message)

        threading.Thread(target=worker, daemon=True).start()

    def _receive(self, client, line):
        if client is self._ws_client:
            if hasattr(self, "out"):
                self._append(line)
            elif len(self._pending_lines) < 250:
                self._pending_lines.append(line)

    def _lost(self, client, reason):
        if client is self._ws_client:
            if hasattr(self, "out"):
                self._on_disconnected(reason)
            else:
                self._early_disconnect = reason

    def _connection_result(self, client, host, ok, message):
        if client is not self._ws_client:
            return
        if not ok:
            self._ws_client = None
            self._connect_btn.configure(state="normal", text="Connect")
            self._connect_status.set(message)
            return
        self.v_token.set("")
        self._connected = True
        for child in self.winfo_children():
            child.destroy()
        self._build_console_ui(host)
        self._append("[Connected]\n", "ok")
        for line in self._pending_lines:
            self._append(line)
        self._pending_lines.clear()
        if self._early_disconnect is not None:
            self._on_disconnected(self._early_disconnect)

    def _build_console_ui(self, host):
        self._status_var = tk.StringVar(self, "Connected")
        context = frame(self, SURF, border=True)
        context.pack(fill="x", pady=(0, 8))
        label(context, host, size=9, wraplength=160, justify="left").pack(
            side="left", fill="x", expand=True, padx=9, pady=5)
        label(context, textvariable=self._status_var, size=8, color=SECONDARY).pack(
            side="right", padx=9, pady=5)

        cf = frame(self)
        cf.pack(side="bottom", fill="x", pady=(8, 0))
        lb = frame(self, FIELD, border=True)
        lb.pack(fill="both", expand=True)
        self.out = tk.Text(lb, font=MONO, width=21, height=14, relief="flat", bd=0,
                           state="disabled", wrap="word")
        styles(self).bind(self.out, bg=FIELD, fg="FIELD_TEXT",
                          selectbackground="ACTIVE_TAB", selectforeground="ACTIVE_TEXT")
        sb = scrollbar(lb, self.out.yview)
        sb.pack(side="right", fill="y")
        self.out.config(yscrollcommand=sb.set)
        self.out.pack(side="left", fill="both", expand=True, padx=8, pady=6)
        for tag, color in (("ok", GREEN), ("warn", AMBER), ("err", RED), ("cyan", CYAN)):
            self.out.tag_config(tag, foreground=readable(styles(self).colors[FIELD], color))

        self.v_cmd = tk.StringVar(self)
        command, entry = text_field(cf, "Command", self.v_cmd)
        entry.configure(font=("Consolas",10))
        command.pack(side="left", fill="x", expand=True)
        entry.focus_set()
        button(cf, "Send", self._send, primary=True, compact=True).pack(side="right", fill="y", padx=(8, 0),
                                                                        pady=(19, 0))

        # ── Command autocomplete ──────────────────────────────────────────────
        # A floating suggestion list under the entry, positioned via place(in_=)
        # so it overlays correctly regardless of the pack layout around it.
        # Wrapped in its own frame (rather than placing the Listbox directly)
        # so a real Scrollbar can sit alongside it — some command groups
        # (e.g. "player") have 30+ matches for one prefix, far more than
        # comfortably fit on screen at once, and without a scrollbar those
        # extra matches would be completely unreachable by mouse, not just
        # initially hidden.
        self._ac_frame = frame(self, SURF2, border=True)
        self._ac_listbox = tk.Listbox(self._ac_frame, relief="flat", bd=0, highlightthickness=0,
                                      font=("Consolas",10), activestyle="none")
        styles(self).bind(self._ac_listbox, bg=SURF2, fg="SURF2_TEXT",
                          selectbackground="ACTIVE_TAB", selectforeground="ACTIVE_TEXT")
        self._ac_scrollbar = scrollbar(self._ac_frame, self._ac_listbox.yview)
        self._ac_scrollbar.pack(side="right", fill="y")
        self._ac_listbox.config(yscrollcommand=self._ac_scrollbar.set)
        self._ac_listbox.pack(side="left", fill="both", expand=True)
        self._ac_visible = False
        self._ac_matches = []

        def _hide_autocomplete():
            if self._ac_visible:
                self._ac_frame.place_forget()
                self._ac_visible = False

        def _show_autocomplete(matches):
            self._ac_matches = matches
            self._ac_listbox.delete(0, "end")
            for m in matches:
                params = CONSOLE_COMMANDS.get(m, [])
                display = f"{m}  [{', '.join(params)}]" if params else m
                self._ac_listbox.insert("end", display)
            self._ac_listbox.selection_clear(0, "end")
            self._ac_listbox.selection_set(0)
            self._ac_listbox.config(height=min(8, len(matches)))
            self._ac_frame.place(in_=entry, x=0, rely=0.0, anchor="sw",
                                 width=entry.winfo_width())
            self._ac_frame.lift()
            self._ac_visible = True

        def _update_autocomplete(event=None):
            if event is not None and event.keysym in ("Down","Up","Tab","Return","Escape"):
                return
            text = self.v_cmd.get().strip().lower()
            if not text:
                _hide_autocomplete()
                return
            matches = [c for c in CONSOLE_COMMANDS if c.startswith(text)]
            if matches and matches != [text]:
                _show_autocomplete(matches)
            else:
                _hide_autocomplete()

        def _accept_selected(event=None):
            if not self._ac_visible:
                return None
            sel = self._ac_listbox.curselection()
            idx = sel[0] if sel else 0
            if 0 <= idx < len(self._ac_matches):
                self.v_cmd.set(self._ac_matches[idx] + " ")
                entry.icursor("end")
            _hide_autocomplete()
            return "break"

        def _move_selection(delta):
            if not self._ac_visible:
                return
            sel = self._ac_listbox.curselection()
            idx = sel[0] if sel else 0
            idx = max(0, min(len(self._ac_matches)-1, idx+delta))
            self._ac_listbox.selection_clear(0, "end")
            self._ac_listbox.selection_set(idx)
            self._ac_listbox.activate(idx)
            self._ac_listbox.see(idx)

        def _on_return(event=None):
            if self._ac_visible:
                return _accept_selected()
            self._send()
            return None

        def _on_listbox_click(event=None):
            _accept_selected()
            entry.focus_set()

        entry.bind("<KeyRelease>", _update_autocomplete)
        entry.bind("<Return>", _on_return)
        entry.bind("<Tab>", _accept_selected)
        entry.bind("<Down>", lambda e: (_move_selection(1), "break")[1])
        entry.bind("<Up>", lambda e: (_move_selection(-1), "break")[1])
        entry.bind("<Escape>", lambda e: _hide_autocomplete())
        self._ac_listbox.bind("<ButtonRelease-1>", _on_listbox_click)
        self._hide_autocomplete = _hide_autocomplete

    def _append(self, text, tag=""):
        self.out.config(state="normal")
        self.out.insert("end", text, tag)
        self.out.see("end")
        self.out.config(state="disabled")

    def _on_disconnected(self, msg):
        self._connected = False
        self._status_var.set("Disconnected")
        self._append(f"\n[{msg}]\n", "err")

    def _send(self):
        cmd = self.v_cmd.get().strip()
        if not cmd or not self._connected:
            return
        self.v_cmd.set("")
        self._append(f"> {cmd}\n", "cyan")
        if not self._ws_client.send(cmd):
            self._append("Not sent: not connected\n", "err")

    def destroy(self):
        client, self._ws_client = self._ws_client, None
        super().destroy()
        # Closing a websocket can wait for its peer. Keep Back responsive.
        if client is not None:
            threading.Thread(target=client.disconnect, daemon=True).start()
