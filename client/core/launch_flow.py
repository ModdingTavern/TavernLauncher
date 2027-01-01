"""
Where a launch is up to, for the dock at the bottom of Play.

ClientLauncher reports each step here as it takes it; nothing in this file
starts a game or talks to a server. One launch runs at a time: the first
step() takes the slot, and started(), stop() or fail() gives it back. A join
also spends time in the background, archiving the log and matching mods; it
calls wait() first, and the slot stays taken until its next step().
"""
from contextlib import contextmanager
from dataclasses import dataclass


@dataclass(frozen=True)
class LaunchStatus:
    """What the dock shows. tone is a palette role. remedy says which button
    would help: "setup", "player", "retry" or none. error is the full text
    behind Copy error."""
    title: str
    detail: str = ""
    tone: str = "SECONDARY"
    remedy: str = ""
    error: str = ""


class LaunchFlow:
    def __init__(self, changed):
        self._changed = changed
        self.mode = None          # "join" or "menu", the launch last begun
        self.status = None        # a LaunchStatus, or None with nothing to report
        self.busy = False
        self.syncing = False      # mods are being matched, with or without a join
        self._waiting = False
        self._steps = 0

    def _set(self, *args, **kwargs):
        self.status = LaunchStatus(*args, **kwargs)
        self._changed()

    @contextmanager
    def step(self, mode):
        """Wraps each stretch of launch code on the Tk thread; gives False
        when something else is running and the caller should leave. An
        exception, or a return that reported no outcome, ends the launch, so
        Join can't stay greyed out. Nested steps count as one."""
        if self.mode != mode if self.busy else self.syncing:
            yield False
            return
        self.mode, self.busy, self._waiting = mode, True, False
        self._steps += 1
        try:
            yield True
        except Exception as e:
            self.fail(str(e) or type(e).__name__)
            raise
        finally:
            self._steps -= 1
            if not self._steps and self.busy and not self._waiting:
                self.stop("The game did not start.")

    def stage(self, title, detail=""):
        if self.busy:
            self._set(title, detail, "PANEL_ACCENT")

    def wait(self, title, detail=""):
        """The launch goes on in the background until its next step() or outcome."""
        self._waiting = True
        self.stage(title, detail)

    def stop(self, detail):
        """Ended without starting the game, for a reason that isn't an error."""
        self.busy = False
        self._set("Launch stopped", detail, "STATUS_WARNING", "retry")

    def fail(self, error, remedy="retry", title="Couldn’t start the game"):
        self.busy = False
        # The dock has two lines for this; Copy error gives the rest.
        line = next((line.strip() for line in error.splitlines() if line.strip()), title)
        self._set(title, line[:190] + ("…" if len(line) > 190 else ""), "STATUS_ERROR", remedy, error)

    def started(self, note=""):
        self.busy = False
        self._set("Game started", note, "STATUS_OK")

    def set_syncing(self, syncing):
        self.syncing = syncing
        self._changed()

    def clear(self):
        """Drops the last outcome once the fields it was about have changed."""
        if not self.busy and self.status is not None:
            self.status = None
            self._changed()
