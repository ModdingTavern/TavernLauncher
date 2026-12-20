"""Server tickets: the player's side of a server's support tickets."""

import threading
import time
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from client.core.auth import _resolve_ip_for_game, split_host_port, ticket_request
from client.core.config import (
    _get_last_ticket_state, _get_or_create_token, _mark_tickets_seen, _remember_ticket_state,
)

from .tool_page import ToolPage, wrap
from .widgets import FIELD, SECONDARY, button, card, frame, label, scrollbar, styles, text_field


class TicketsPage(ToolPage):
    """Player-facing support tickets — create one, see the server owner's
    replies, respond, or close it yourself. Tied to whichever server +
    username the player is actually using, since a ticket only means
    anything in the context of one specific server's own ticket database.

    pick_server(chosen) opens Saved & recent; chosen(target) gets the pick."""

    def __init__(self, parent, launcher, pick_server):
        super().__init__(parent)
        self._pick_server = pick_server
        self._composer = None
        self._ticket_view = []
        self._tickets = []
        self._selected_ticket = None
        self._read_id = 0
        self._sending = False
        self._wide = None
        self._list_note = tk.StringVar(self)
        host, username, self._recent_hosts = _get_last_ticket_state()
        self._build(host or launcher.v_ip.get().strip(), username or launcher.v_username.get().strip())
        self._track_viewport(self._reflow)
        for var in (self.v_host, self.v_username):
            var.trace_add("write", self._reset_account)
        self._reset_account()
        self._refresh(silent=True)

    def _build(self, host, username):
        account, content = card(self, "Ticket account")
        account.pack(fill="x", pady=(0, 12))
        self.v_host = tk.StringVar(self, host)
        self.v_username = tk.StringVar(self, username)
        self._account_fields = frame(content)
        self._account_fields.pack(fill="x", pady=(10, 0))
        self._server_field = frame(self._account_fields)
        self._server_field.columnconfigure(0, weight=1)
        label(self._server_field, "Server address", size=9, weight="bold", color=SECONDARY).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 5))
        self._host_input = ttk.Combobox(self._server_field, textvariable=self.v_host, values=self._recent_hosts,
                                        font=("Segoe UI", 10), style="Dashboard.TCombobox", width=5)
        self._host_input.grid(row=1, column=0, sticky="nsew")
        self._pick_button = button(self._server_field, "Pick saved", self._pick_saved_server, compact=True)
        self._pick_button.grid(row=1, column=1, sticky="nsew", padx=(6, 0))
        self._name_field, self._username_input = text_field(self._account_fields, "Username", self.v_username, size=10)
        self._account_actions = frame(self._account_fields)
        button(self._account_actions, "New ticket", self._new_ticket, primary=True, compact=True).pack(side="right")
        button(self._account_actions, "Refresh", self._refresh, compact=True).pack(side="right", padx=(0, 6))
        for action in self._account_actions.pack_slaves():
            action.configure(padx=8)
        for entry in (self._host_input, self._username_input):
            entry.bind("<Return>", lambda event: self._refresh())

        self._body = frame(self)
        self._body.pack(fill="x")
        self._list_card, list_content = card(self._body, "Your tickets")
        self._list_state = label(list_content, textvariable=self._list_note, color=SECONDARY,
                                 justify="left", wraplength=225)
        self._list_state.pack(fill="x", pady=(8, 2))
        self._tree_box = frame(list_content, FIELD, border=True)
        self.tree = ttk.Treeview(self._tree_box, columns=("title", "status", "updated"), show="headings",
                                 selectmode="browse", height=1, style="Dashboard.Treeview")
        for column, caption, width in (("title", "Subject", 104), ("status", "Status", 52), ("updated", "Updated", 104)):
            self.tree.heading(column, text=caption)
            self.tree.column(column, width=width, minwidth=width, stretch=column == "title")
        tree_scroll = scrollbar(self._tree_box, self.tree.yview)
        tree_scroll.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=tree_scroll.set)
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        self.tree.bind("<Escape>", self._clear_selection)

        self._detail_card, detail = card(self._body, "Conversation")
        self._detail_empty = label(detail, "Select a ticket to read updates and reply.", color=SECONDARY,
                                   justify="left", wraplength=225)
        self._detail_empty.pack(fill="x", pady=(8, 2))
        self._detail_body = frame(detail)
        subject_row = frame(self._detail_body)
        subject_row.pack(fill="x", pady=(0, 8))
        self.v_detail_title = tk.StringVar(self)
        self._clear_button = button(subject_row, "Clear selection", self._clear_selection, compact=True)
        self._clear_button.pack(side="right", padx=(6, 0))
        self._subject = label(subject_row, textvariable=self.v_detail_title, weight="bold", justify="left", wraplength=144)
        self._subject.pack(side="left", fill="x", expand=True)
        thread = frame(self._detail_body, FIELD, border=True)
        thread.pack(fill="both", expand=True)
        self.thread_text = tk.Text(thread, width=16, height=5, state="disabled", wrap="word", relief="flat", bd=0,
                                   font=("Segoe UI", 10), padx=8, pady=6)
        styles(self.thread_text).bind(self.thread_text, bg=FIELD, fg="FIELD_TEXT", insertbackground="FIELD_TEXT",
                                      selectbackground="ACTIVE_TAB", selectforeground="ACTIVE_TEXT")
        for tag in ("owner", "player"):
            self.thread_text.tag_config(tag, font=("Segoe UI", 10, "bold"))
        thread_scroll = scrollbar(thread, self.thread_text.yview)
        thread_scroll.pack(side="right", fill="y")
        self.thread_text.configure(yscrollcommand=thread_scroll.set)
        self.thread_text.pack(fill="both", expand=True)

        self._reply_box = frame(self._detail_body)
        self.v_reply = tk.StringVar(self)
        reply_field, reply = text_field(self._reply_box, "Reply", self.v_reply, size=9)
        reply_field.pack(fill="x", pady=(0, 8))
        reply.bind("<Return>", lambda event: self._respond())
        actions = frame(self._reply_box)
        actions.pack(fill="x")
        button(actions, "Reply", self._respond, primary=True, compact=True).pack(side="right")
        button(actions, "Close ticket", self._close_ticket, compact=True).pack(side="left")

    def _reflow(self, _event=None):
        width = self._page_width()
        wide = width >= 740
        actions = self._account_actions.pack_slaves()
        field_height = max(widget.winfo_reqheight() for widget in
                           (self._pick_button, self._host_input, self._username_input, *actions))
        self._server_field.rowconfigure(1, minsize=field_height)
        for widget in (self._username_input, *actions):
            widget.pack_configure(ipady=(field_height - widget.winfo_reqheight()) // 2)
        if wide != self._wide:
            self._wide = wide
            self._host_input.configure(width=10 if wide else 5)
            self._clear_button.configure(text="Clear selection" if wide else "Clear")
            self._account_fields.columnconfigure(0, weight=3)
            self._account_fields.columnconfigure(1, weight=2 if wide else 0)
            self._server_field.grid(row=0, column=0, sticky="sew", padx=(0, 12 if wide else 0))
            self._name_field.grid(row=0 if wide else 1, column=1 if wide else 0, sticky="sew",
                                  padx=(0, 12 if wide else 0), pady=(0 if wide else 8, 0))
            self._account_actions.grid(row=0 if wide else 2, column=2 if wide else 0, sticky="se",
                                       pady=(0 if wide else 8, 0))
            self._body.columnconfigure(0, weight=4)
            self._body.columnconfigure(1, weight=5 if wide else 0)
            self._list_card.grid(row=0, column=0, sticky="nsew", padx=(0, 12 if wide else 0))
        list_width = int(width * .42) - 32 if wide else width - 32
        detail_width = int(width * .50) - 32 if wide else width - 32
        wrap(self._list_state, max(190, width - 40 if not self._tickets else list_width))
        wrap(self._detail_empty, max(190, detail_width))
        wrap(self._subject, max(95, detail_width - self._clear_button.winfo_reqwidth() - 10))
        line_height = int(self.tk.call("font", "metrics", self.thread_text.cget("font"), "-linespace"))
        height = max(5, min(11 if wide else 7, self._viewport.winfo_height() // (3 * line_height)))
        if int(self.thread_text.cget("height")) != height:
            self.thread_text.configure(height=height)
        self._layout_tickets()

    def _layout_tickets(self):
        if self._tickets:
            self._list_state.pack_forget()
            rows = min(len(self._tickets), 8 if self._wide else 5)
            if int(self.tree.cget("height")) != rows:
                self.tree.configure(height=rows)
            if not self._tree_box.winfo_manager():
                self._tree_box.pack(fill="both", expand=True, pady=(8, 0))
            self._list_card.grid_configure(columnspan=1, padx=(0, 12 if self._wide else 0))
            self._detail_card.grid(row=0 if self._wide else 1, column=1 if self._wide else 0,
                                   sticky="nsew", pady=(0 if self._wide else 12, 0))
        else:
            self._tree_box.pack_forget()
            if not self._list_state.winfo_manager():
                self._list_state.pack(fill="x", pady=(8, 2))
            self._list_card.grid_configure(columnspan=2 if self._wide else 1, padx=0)
            self._detail_card.grid_remove()

    def _current_host_username(self, silent=False):
        # Tickets go to the auth port: a game port typed with it is dropped.
        host = split_host_port(self.v_host.get())[0]
        username = self.v_username.get().strip()
        if not host or not username:
            if not silent:
                messagebox.showerror("Missing info",
                    "Enter both a server and a username.", parent=self)
            return None, None
        return host, username

    def _apply_tickets(self, tickets, host):
        self._tickets = tickets
        for r in self.tree.get_children(): self.tree.delete(r)
        for t in sorted(tickets, key=lambda t: t["updated_at"], reverse=True):
            ts = time.strftime("%Y-%m-%d %H:%M", time.localtime(t["updated_at"]))
            self.tree.insert("", "end", iid=t["ticket_id"], values=(t["title"], t["status"], ts))
        _mark_tickets_seen(host, tickets)

    def _reset_account(self, *_):
        self._read_id += 1
        self._tickets = []
        self.tree.delete(*self.tree.get_children())
        ready = all(self._current_host_username(silent=True))
        self._list_note.set("Refresh to see tickets for this account." if ready else
                            "Choose a server and enter your username to see your tickets.")
        self._clear_selection()
        self._layout_tickets()

    def _clear_selection(self, event=None):
        if self._clear_button.focus_get() == self._clear_button:
            self.tree.focus_set()
        selected = self.tree.selection()
        if selected:
            self.tree.selection_remove(*selected)
        self._selected_ticket = None
        self.v_detail_title.set("")
        self.v_reply.set("")
        self.thread_text.configure(state="normal")
        self.thread_text.delete("1.0", "end")
        self.thread_text.configure(state="disabled")
        self._detail_body.pack_forget()
        if not self._detail_empty.winfo_manager():
            self._detail_empty.pack(fill="x", pady=(8, 2))
        if event is not None:
            return "break"

    def _on_select(self, event=None):
        selection = self.tree.selection()
        ticket = next((t for t in self._tickets if selection and t["ticket_id"] == selection[0]), None)
        if ticket is None:
            return
        previous, self._selected_ticket = self._selected_ticket, ticket
        self._show_conversation(ticket)
        if previous is not self._selected_ticket:
            self.v_reply.set("")
        self._detail_empty.pack_forget()
        if not self._detail_body.winfo_manager():
            self._detail_body.pack(fill="both", expand=True, pady=(8, 0))
        if self._selected_ticket.get("status") == "open":
            if not self._reply_box.winfo_manager():
                self._reply_box.pack(fill="x", pady=(8, 0))
        else:
            self._reply_box.pack_forget()

    def _show_conversation(self, t):
        self.v_detail_title.set(f"{t['title']}  ({t['status']})")
        self.thread_text.config(state="normal")
        self.thread_text.delete("1.0", "end")
        self.thread_text.insert("end", t["description"] + "\n\n")
        for c in t.get("comments", []):
            who = "Server Owner" if c["from"] == "owner" else "You"
            tag = "owner" if c["from"] == "owner" else "player"
            ts = time.strftime("%Y-%m-%d %H:%M", time.localtime(c["at"]))
            self.thread_text.insert("end", f"[{ts}] {who}: ", tag)
            self.thread_text.insert("end", f"{c['message']}\n")
        self.thread_text.see("end")
        self.thread_text.config(state="disabled")

    def _pick_saved_server(self):
        def chosen(target):
            if not self._closed:
                self.v_host.set(target.host)
                self._refresh(silent=True)

        self._pick_server(chosen)

    def _request(self, context, action, success, error, **payload):
        host, username = context

        def resolve():
            try:
                resolved = _resolve_ip_for_game(host)
            except Exception as exc:
                self.after(0, error, str(exc))
                return
            self.after(0, authorize, resolved)

        def authorize(resolved):
            # Keep token file creation serialized with the launcher's other UI actions.
            try:
                token, _ = _get_or_create_token(resolved, username)
            except Exception as exc:
                error(str(exc))
                return
            threading.Thread(target=send, args=(resolved, token), daemon=True).start()

        def send(resolved, token):
            try:
                response = ticket_request(resolved, action, username, token, **payload)
                if response.get("status") != "ok":
                    self.after(0, error, response.get("message", "Unknown error"))
                    return
            except Exception as exc:
                self.after(0, error, str(exc))
                return
            self.after(0, success, resolved, response)

        threading.Thread(target=resolve, daemon=True).start()

    def _refresh(self, silent=False):
        context = self._current_host_username(silent=silent)
        if not context[0]:
            return
        _remember_ticket_state(*context)
        self._read_id += 1
        request_id = self._read_id
        self._list_note.set("Loading tickets…")

        def done(resolved, response):
            if request_id == self._read_id:
                self._clear_selection()
                self._apply_tickets(response.get("tickets", []), resolved)
                self._list_note.set("No tickets for this account yet. Use New ticket to ask the server for help.")
                self._layout_tickets()

        def error(message):
            if request_id == self._read_id:
                self._list_note.set("Couldn't load tickets. Check the server address and username, then refresh.")
                if not silent:
                    messagebox.showerror("Couldn't fetch tickets", message, parent=self)

        self._request(context, "list_mine", done, error)

    def _new_ticket(self):
        context = self._current_host_username()
        if not context[0] or self._composer is not None or self._sending:
            return
        self._ticket_view = [(child, child.pack_info()) for child in self.pack_slaves()]
        for child, _ in self._ticket_view:
            child.pack_forget()
        self._composer, content = card(self, "New ticket")
        self._composer.pack(fill="x")
        title = tk.StringVar(self)
        title_row, _entry = text_field(content, "Title", title)
        title_row.pack(fill="x", pady=(8, 7))
        label(content, "Description", size=9, weight="bold").pack(fill="x")
        description = tk.Text(content, width=18, height=6, wrap="word", relief="flat", padx=7, pady=6)
        styles(description).bind(description, bg=FIELD, fg="FIELD_TEXT", insertbackground="FIELD_TEXT")
        description.pack(fill="x", pady=(4, 8))
        status = tk.StringVar(self)
        label(content, textvariable=status, size=9, color="STATUS_ERROR",
              justify="left", wraplength=240).pack(fill="x")
        actions = frame(content)
        actions.pack(fill="x", pady=(6, 0))

        def submit():
            if self._sending:
                return
            subject = title.get().strip()
            body = description.get("1.0", "end").strip()
            if not subject or not body:
                status.set("Title and description are both required.")
                return
            save.configure(state="disabled")
            cancel.configure(state="disabled")
            status.set("")

            def done(_server, _response):
                self._sending = False
                self.go_back()
                self._refresh()

            def error(message):
                self._sending = False
                status.set(message)
                save.configure(state="normal")
                cancel.configure(state="normal")

            self._sending = True
            self._request(context, "create", done, error, title=subject, description=body, server=context[0])

        cancel = button(actions, "Cancel", self.go_back, compact=True)
        cancel.pack(side="left")
        save = button(actions, "Submit ticket", submit, primary=True, compact=True)
        save.pack(side="right")

    @property
    def busy(self):
        return self._sending

    def go_back(self):
        if self._sending:
            return True
        if self._composer is not None:
            self._composer.destroy()
            self._composer = None
            for child, options in self._ticket_view:
                if child.winfo_exists():
                    child.pack(**options)
            self._ticket_view = []
            return True
        return False

    def _selected_ticket_id(self):
        if not self._selected_ticket:
            messagebox.showinfo("No selection", "Select a ticket first.", parent=self)
            return None
        return self._selected_ticket["ticket_id"]

    def _change_ticket(self, action, **payload):
        context = self._current_host_username()
        if not context[0] or self._sending:
            return
        self._sending = True

        def done(_server, _response):
            self._sending = False
            self.v_reply.set("")
            self._refresh()

        def error(message):
            self._sending = False
            messagebox.showerror("Couldn't update the ticket", message, parent=self)

        self._request(context, action, done, error, **payload)

    def _respond(self):
        ticket_id = self._selected_ticket_id()
        message = self.v_reply.get().strip()
        if not ticket_id or not message:
            return
        if self._selected_ticket.get("status") != "open":
            messagebox.showinfo("Ticket closed", "This ticket is already closed.", parent=self)
            return
        self._change_ticket("respond", ticket_id=ticket_id, message=message)

    def _close_ticket(self):
        ticket_id = self._selected_ticket_id()
        if not ticket_id:
            return
        if self._selected_ticket.get("status") != "open":
            messagebox.showinfo("Already closed", "This ticket is already closed.", parent=self)
            return
        message = simpledialog.askstring("Close ticket", "Optional closing message", parent=self) or ""
        if messagebox.askyesno("Close ticket", "Close this ticket? It will be closed to replies.", parent=self):
            self._change_ticket("close", ticket_id=ticket_id, message=message)
