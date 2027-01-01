"""A wait made with h5py's lock held (plexora/server/utils/held_wait.py): the
collector does not start meanwhile, and the wait has a limit. The read it is
for is pinned in test_remote_ims.py."""

import gc
import threading

from plexora.server.utils import held_wait


def test_the_collector_is_off_inside_and_back_on_after():
    assert gc.isenabled() and held_wait.limit() is None
    with held_wait.held():
        with held_wait.held():
            assert not gc.isenabled()
            assert held_wait.limit() == held_wait.LIMIT_S
        assert not gc.isenabled() and held_wait.waiting() == 1
    assert gc.isenabled() and held_wait.limit() is None and not held_wait.waiting()


def test_it_stays_off_until_the_last_thread_is_out():
    inside, leave = threading.Event(), threading.Event()
    limits = []

    def other():
        with held_wait.held():
            inside.set()
            leave.wait(30)

    thread = threading.Thread(target=other)
    thread.start()
    try:
        assert inside.wait(30)
        with held_wait.held():
            pass
        # The other thread is still waiting: not this thread's limit, and no
        # collection yet.
        limits.append(held_wait.limit())
        assert not gc.isenabled()
    finally:
        leave.set()
        thread.join(30)
    assert limits == [None] and gc.isenabled()


def test_a_collector_somebody_turned_off_is_left_off():
    gc.disable()
    try:
        with held_wait.held():
            pass
        assert not gc.isenabled()
    finally:
        gc.enable()
