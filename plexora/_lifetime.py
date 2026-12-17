"""How a Plexora process ends when nobody is typing Ctrl+C at it.

Three launchers need this and none of them has a terminal: the desktop shell,
which holds the server's stdin and closes it to say "quit"; a data node
started over ssh, which is told the same thing the same way; and File > Quit in
the page, which arrives as a request on a worker thread.

The one clean stop Waitress has is a KeyboardInterrupt on the main thread:
`BaseWSGIServer.run()` catches it, closes the dispatcher and returns, and then
`atexit` runs -- which is where ssh tunnels are closed, the remote-store index
is flushed and `nodes.json` is tidied. `os._exit` from a worker thread skips
every one of those. So `request_shutdown` raises that same interrupt in the main
thread, exactly as Ctrl+C would, and keeps `os._exit` only as the backstop for
a teardown that wedges.

Leaf module, stdlib only: `cli.py` and the node app import it before anything
heavy, and it must never be the reason a process fails to start.
"""

from __future__ import annotations

import _thread
import io
import os
import signal
import sys
import threading

#: Seconds between asking the main thread to stop and giving up on it. Long
#: enough for an ssh session to say goodbye; short enough that a Quit which
#: hangs is still visibly a Quit.
DEFAULT_GRACE = 10.0

_shutdown_lock = threading.Lock()
_shutdown_requested = False

#: Set by Help > Check for Updates once pip has installed a new version: the
#: server stops exactly as Quit stops it -- atexit and all -- and the launcher
#: that called `serve()` sees this on the way out and starts itself again on
#: the same port, now importing the new code. A flag rather than an exec from
#: the request thread, because exec from there would skip that teardown.
_restart_requested = False
_backstop = None


def ensure_std_streams():
    """Give a process started without a console somewhere to write.

    A GUI-launched child on Windows can come up with `sys.stdout` or
    `sys.stderr` set to None, and the first `print()` anywhere -- a startup
    notice, a warning from a dependency -- raises AttributeError from deep
    inside something unrelated. Pointing them at devnull costs nothing and
    turns that into silence. The streams that do exist are made UTF-8, because
    a path with a non-ASCII character is ordinary on a lab share and the
    console code page on Windows is not.
    """
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name, None)
        if stream is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
            continue
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, io.UnsupportedOperation):
                pass
    if sys.stdin is None:
        sys.stdin = open(os.devnull, "r", encoding="utf-8")


def flush_std():
    """Flush stdout and stderr, whatever state they are in.

    Called on the way out, which is exactly when the far end of a pipe may
    already have gone: a closed stream or a None one is not worth a traceback
    in a process that is ending anyway.
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            if stream is not None and not stream.closed:
                stream.flush()
        except Exception:
            pass


def watch_stdin(on_eof, *, stream=None, name="plexora-stdin-watch"):
    """Call `on_eof()` once stdin reaches end-of-file. Returns the thread.

    The parent holding the other end of the pipe is the lifetime: when it
    closes it deliberately, or dies and the OS closes it, `readline()` returns
    the empty string and this fires. Lines that do arrive are ignored -- the
    channel is a lifeline, not a command stream. Returns None when there is no
    stdin to watch.
    """
    own_stdin = stream is None
    stream = sys.stdin if stream is None else stream
    if stream is None:
        return None

    def watch():
        try:
            while stream.readline():
                pass
        except Exception:
            pass
        on_eof()

    thread = threading.Thread(target=watch, name=name, daemon=True)
    thread.start()
    if own_stdin:
        hand_children_nul_stdin()
    return thread


def hand_children_nul_stdin():
    """Make children started without a `stdin=` get NUL, not the lifeline. Windows only.

    `subprocess` gives a child whose stdin is not set the handle
    `GetStdHandle(STD_INPUT_HANDLE)`: here, the lifeline pipe, with
    `watch_stdin`'s thread in a blocking read on it. Windows serialises
    synchronous I/O on a pipe handle, so the child's first query of its stdin
    (Python's startup does an lseek) waits behind that read for ever: the
    segmentation setup's pip, Jupyter, any library's helper, all hung at start
    in the desktop app and nowhere else. Pointing the standard input handle at
    NUL changes only what children inherit; `sys.stdin` reads through the C
    runtime's own copy of the pipe handle, so the lifeline keeps working.
    Returns whether it changed anything.
    """
    if os.name != "nt":
        return False
    try:
        import ctypes
        import msvcrt

        global _nul_stdin_fd
        if _nul_stdin_fd is None:
            _nul_stdin_fd = os.open(os.devnull, os.O_RDONLY)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.SetStdHandle.argtypes = (ctypes.c_uint32, ctypes.c_void_p)
        return bool(kernel32.SetStdHandle(ctypes.c_uint32(-10 & 0xFFFFFFFF),
                                          ctypes.c_void_p(msvcrt.get_osfhandle(_nul_stdin_fd))))
    except Exception:
        return False


#: The NUL descriptor `hand_children_nul_stdin` installed, kept open for the
#: process's life: the standard handle points at it.
_nul_stdin_fd = None


def request_shutdown(reason="", *, grace=DEFAULT_GRACE,
                     interrupt=_thread.interrupt_main, exit_fn=os._exit,
                     log=None):
    """Stop this process the way Ctrl+C would, from any thread. Idempotent.

    Raises KeyboardInterrupt in the main thread, which Waitress's `run()`
    treats as its clean stop: the accept loop is on a select with a one-second
    timeout, so the interrupt lands within a second, `run()` returns, the
    caller's `finally` blocks run and so does `atexit`. A daemon timer
    hard-exits after `grace` seconds in case something in that teardown hangs,
    so Quit always means quit.

    Returns True for the call that started the shutdown and False for every
    later one.
    """
    global _shutdown_requested
    with _shutdown_lock:
        if _shutdown_requested:
            return False
        _shutdown_requested = True

    if log is not None and reason:
        try:
            log(f"Stopping: {reason}.")
        except Exception:
            pass

    def backstop():
        flush_std()
        exit_fn(0)

    global _backstop
    timer = threading.Timer(grace, backstop)
    timer.daemon = True
    _backstop = timer
    timer.start()
    interrupt()
    return True


def cancel_backstop():
    """Stop the hard-exit timer once teardown has finished by itself.

    Only a restart needs this. On Windows the relaunch is a child the old
    process waits on, and the backstop firing ten seconds later would end that
    parent under a server that is running fine.
    """
    timer = _backstop
    if timer is not None:
        timer.cancel()


def shutdown_requested():
    return _shutdown_requested


def request_restart(reason="", **kwargs):
    """`request_shutdown`, marked so the launcher starts again afterwards."""
    global _restart_requested
    _restart_requested = True
    return request_shutdown(reason, **kwargs)


def restart_requested():
    return _restart_requested


def _reset_for_tests():
    global _shutdown_requested, _restart_requested
    with _shutdown_lock:
        _shutdown_requested = False
        _restart_requested = False


def install_signal_handlers(signals=None):
    """Make the polite stop signals behave like Ctrl+C.

    SIGTERM is what a process manager, `kill`, or the desktop shell's second
    attempt sends; Python's default for it is to die without running `atexit`.
    SIGHUP (POSIX) is a closed terminal and SIGBREAK (Windows) is Ctrl+Break or
    a console closing. All of them become the KeyboardInterrupt that Waitress
    already stops cleanly on. Only callable from the main thread, which is the
    only place the launchers call it; elsewhere it quietly does nothing.

    A signal the process was started ignoring stays ignored: `nohup plexora`
    asked to outlive its terminal, and catching its SIGHUP would undo that.
    """
    if threading.current_thread() is not threading.main_thread():
        return []
    if signals is None:
        signals = [signal.SIGTERM]
        for name in ("SIGHUP", "SIGBREAK"):
            if hasattr(signal, name):
                signals.append(getattr(signal, name))

    def handler(signum, frame):
        raise KeyboardInterrupt(f"signal {signum}")

    installed = []
    for signum in signals:
        try:
            if signal.getsignal(signum) is signal.SIG_IGN:
                continue
            signal.signal(signum, handler)
            installed.append(signum)
        except (OSError, ValueError):
            pass
    return installed


def make_interruptible():
    """Let `request_shutdown` reach a main thread that was started deaf to it.

    `_thread.interrupt_main` simulates SIGINT, and does nothing at all when
    SIGINT is ignored -- which is how a process started in the background of
    a non-interactive shell (`plexora &`, a launcher script, some hub
    spawners) inherits it. There, Quit and the restart after an update both
    fell through to the backstop's `os._exit` ten seconds later: no atexit,
    no teardown, and no restart. Restoring Python's own handler costs nothing
    such a process was relying on, since nothing can type Ctrl+C at it.
    Main thread only, like signal handlers everywhere; returns whether it
    changed anything.
    """
    if threading.current_thread() is not threading.main_thread():
        return False
    try:
        if signal.getsignal(signal.SIGINT) is signal.SIG_IGN:
            signal.signal(signal.SIGINT, signal.default_int_handler)
            return True
    except (OSError, ValueError):
        pass
    return False


def exit_when_stdin_closes(log=print):
    """End this process when whoever launched it closes the channel.

    The lifetime tie for a data node with no terminal. Normally `ssh -t` gives
    the far side a pty, and a connection dropping -- a closed lid, a lost
    network, Ctrl+C -- lands as a SIGHUP that ends the node with it. A Windows
    node cannot be given one: asking Windows sshd for a pty gets a ConPTY,
    which wraps the startup line the node prints and breaks the registration it
    exists to carry. So the channel is watched directly instead: when ssh goes,
    stdin reaches EOF, and this ends the process the same way the signal would
    have.

    `os._exit` rather than `request_shutdown`: a node holds no database and
    writes its manifest as it goes, so there is nothing to unwind for, and the
    far end is gone -- nobody is waiting to see a clean exit.
    """
    def on_eof():
        try:
            log("The connection that started this node closed; stopping.")
        except Exception:
            pass
        flush_std()
        os._exit(0)

    return watch_stdin(on_eof)
