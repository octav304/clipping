from app import winproc


def make_popen():
    class FakePopen:
        calls = []

        def __init__(self, *a, **kw):
            FakePopen.calls.append(kw)
    return FakePopen


def test_adds_no_window_flag_on_windows_and_keeps_other_flags():
    P = make_popen()
    assert winproc.install(P, is_windows=True) is True
    P(["ffmpeg"])
    P(["x"], creationflags=0x200)
    assert P.calls[0]["creationflags"] == winproc.CREATE_NO_WINDOW
    assert P.calls[1]["creationflags"] == 0x200 | winproc.CREATE_NO_WINDOW
    assert winproc.install(P, is_windows=True) is False        # idempotent: not wrapped twice
    P(["y"])
    assert P.calls[2]["creationflags"] == winproc.CREATE_NO_WINDOW


def test_untouched_elsewhere():
    P = make_popen()
    assert winproc.install(P, is_windows=False) is False
    P(["ls"])
    assert "creationflags" not in P.calls[0]


def test_real_popen_still_works_here():
    import subprocess, sys
    assert subprocess.run([sys.executable, "-c", "print(1)"], capture_output=True, text=True).stdout.strip() == "1"
