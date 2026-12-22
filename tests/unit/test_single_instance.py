"""One click on the PIP shortcut always opens PIP (BUG-022): a running PIP answers "shown"; one that is quitting
stays silent, so the new start waits for it to exit and runs in its place."""
from __future__ import annotations

import sys
import threading
import time
import uuid

import pytest
from service import desktop

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows named mutex/events")


@pytest.fixture
def names(monkeypatch):  # type: ignore[no-untyped-def]
    tag = uuid.uuid4().hex[:8]  # never the real PIP's names
    monkeypatch.setattr(desktop, "MUTEX_NAME", f"Local\\PIPTest.{tag}.Instance")
    monkeypatch.setattr(desktop, "SHOW_EVENT", f"Local\\PIPTest.{tag}.Show")
    monkeypatch.setattr(desktop, "SHOWN_EVENT", f"Local\\PIPTest.{tag}.Shown")
    monkeypatch.setattr(desktop, "ACK_WAIT_S", 1.5)  # much longer than the 0.4 s retry, as in real life


def test_a_running_pip_shows_its_window_and_answers(names) -> None:  # type: ignore[no-untyped-def]
    running = desktop.Instance()
    assert running.first
    shown: list[int] = []
    running.watch_show(lambda: shown.append(1) is None)
    second = desktop.Instance()
    assert not second.first and second.signal_show() is True and shown == [1]


def test_a_click_while_pip_quits_waits_and_starts_in_its_place(names) -> None:  # type: ignore[no-untyped-def]
    quitting = desktop.Instance()
    quitting.watch_show(lambda: False)  # DesktopApp.show() returns False once Quit was chosen
    click = desktop.Instance()
    assert not click.first and click.signal_show() is False

    def exit_later() -> None:  # the old PIP finishes quitting (~9 s in real life)
        time.sleep(0.6)
        quitting.release()

    threading.Thread(target=exit_later, daemon=True).start()
    t0 = time.monotonic()
    assert click.open_or_show(timeout_s=5) is True and click.first and time.monotonic() - t0 >= 0.5


def test_two_starts_while_pip_quits_end_with_exactly_one_pip(names) -> None:  # type: ignore[no-untyped-def]
    """The in-app restart's relaunch and a shortcut click both arrive while the old PIP quits: one becomes PIP,
    the other shows that one's window (they used to block each other until both gave up)."""
    quitting = desktop.Instance()
    quitting.watch_show(lambda: False)
    results: dict[str, bool] = {}

    def start(name: str) -> None:
        inst = desktop.Instance()
        ok = inst.open_or_show(timeout_s=12)
        results[name] = ok
        if ok:
            inst.watch_show(lambda: True)  # the new PIP answers from now on

    threads = [threading.Thread(target=start, args=(n,)) for n in ("restart", "click")]
    for t in threads:
        t.start()
    time.sleep(0.8)
    quitting.release()
    for t in threads:
        t.join(15)
    assert sorted(results.values()) == [False, True]


def test_quitting_app_does_not_answer_and_a_starting_one_will_show() -> None:
    app = desktop.DesktopApp(background=True, install_gpu=False)
    assert app.show() is True and app.background is False  # still starting: its window will be shown
    app.quitting = True
    assert app.show() is False


def test_a_second_start_is_answered_while_the_window_still_loads() -> None:
    """Showing a window whose page still loads could hang: the watcher then never answered another start."""
    import threading
    from types import SimpleNamespace

    from service.desktop import DesktopApp

    loaded, shown = threading.Event(), threading.Event()
    app = DesktopApp.__new__(DesktopApp)
    app.quitting, app.started, app.background = False, True, True
    app.window = SimpleNamespace(events=SimpleNamespace(loaded=loaded), show=shown.set, restore=lambda: None, on_top=False)
    assert app.show_soon() is True
    assert not shown.wait(0.2)  # not touched before the page is up
    loaded.set()
    assert shown.wait(3)
    app.quitting = True
    assert app.show_soon() is False
