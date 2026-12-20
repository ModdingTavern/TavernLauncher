"""What the Remote console, Server tickets and Setup pages have in common."""

import threading
import tkinter as tk

from .viewport import viewport
from .widgets import BG, styles


def wrap(widget, width):
    if int(widget.cget("wraplength")) != width:
        widget.configure(wraplength=width)


class ToolPage(tk.Frame):
    """A page whose workers report back with after(). _track_viewport calls
    reflow(event) whenever the width there is to fill changes."""

    def __init__(self, parent):
        super().__init__(parent)
        styles(self).bind(self, bg=BG)
        self._owner = self.winfo_toplevel()
        self._ui_thread = threading.get_ident()
        self._closed = False
        self._viewport_bind = None

    def _track_viewport(self, reflow):
        self._viewport = viewport(self)
        self._viewport_bind = self._viewport.bind("<Configure>", reflow, add="+")
        reflow()

    def _page_width(self):
        width = self._viewport.winfo_width()
        return max(275, width - 36) if width > 1 else 300

    def after(self, delay, callback=None, *args):
        if callback is None or threading.get_ident() == self._ui_thread:
            return super().after(delay, callback, *args)
        if self._closed:
            return None

        def deliver():
            if not self._closed:
                callback(*args)

        # The owner outlives the panel. Scheduling on the panel would leave
        # a timer pointing at a deleted Tcl command after Back.
        try:
            return self._owner.after(delay, deliver)
        except (RuntimeError, tk.TclError):
            return None

    def destroy(self):
        self._closed = True
        if self._viewport_bind is not None:
            self._viewport.unbind("<Configure>", self._viewport_bind)
        super().destroy()
