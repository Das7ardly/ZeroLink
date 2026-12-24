import json
import os

import pytest

from zero import estimate, jobs as J, presets, probe
from zero.binaries import Tools, expected_sha256
from zero.settings import Settings


@pytest.fixture
def tools(tmp_path):
    fake = tmp_path / "yt-dlp"
    fake.write_text("#!/bin/sh\nexec sleep 60\n")
    fake.chmod(0o755)
    return Tools(str(fake), "ffmpeg", "ffprobe", None)


@pytest.mark.skipif(os.name == "nt", reason="uses a shell script as yt-dlp")
def test_running_downloads_continue_after_restart(app, spin, tools, tmp_path):
    s = Settings(download_dir=str(tmp_path), max_concurrent=1)
    m = J.QueueManager(s, lambda: tools)
    a, b, c = (J.Job(url=f"http://x/{i}") for i in range(3))
    for j in (a, b, c):
        m.add(j)
    m.pause(c.id)
    assert a.status == J.RUNNING
    m.shutdown()
    spin(lambda: False, 1.2)  # late process events must not start or save anything
    assert not m.runners
    saved = {d["id"]: d["status"] for d in json.loads(m.queue_file.read_text())}
    assert saved == {a.id: J.QUEUED, b.id: J.QUEUED, c.id: J.PAUSED}
    m2 = J.QueueManager(s, lambda: tools)
    m2.restore()
    assert [m2.jobs[j.id].status for j in (a, b, c)] == [J.RUNNING, J.QUEUED, J.PAUSED]
    m2.shutdown()
    spin(lambda: not m2.runners)
    m2.queue_file.unlink()


def test_audio_and_video_have_separate_archives(tools):
    def archive(preset):
        cmd = presets.build_command(J.Job(url="u", preset=preset), Settings(), tools)
        return os.path.basename(cmd[cmd.index("--download-archive") + 1])
    assert archive("best") == archive("1080") == archive("fmt:137:0") == "archive.txt"
    assert archive("audio_mp3") == "archive-mp3.txt"
    assert len({archive(p) for p in ("best", "audio_mp3", "audio_m4a", "audio_best")}) == 4


def test_vertical_video_is_named_by_its_short_side():
    fmts = [{"format_id": str(w), "width": w, "height": h, "vcodec": "avc1", "acodec": "mp4a", "ext": "mp4", "tbr": w}
            for w, h in ((720, 1280), (1080, 1920))]
    info = {"title": "t", "duration": 10, "formats": fmts}
    res = probe.parse_info("u", info)
    assert res.max_height == 1080 and res.formats[0].label.startswith("1080p")
    e = estimate.estimate(info, "1080")
    assert e.height == 1080 and e.video["format_id"] == "1080"


def test_checksum_lists():
    h, other = "a" * 64, "b" * 64
    assert expected_sha256(f"{other}  yt-dlp\n{h}  yt-dlp.exe\n", "yt-dlp.exe") == h
    deno = f"\nAlgorithm : SHA256\nHash      : {h.upper()}\nPath      : C:\\a\\release\\deno-x.zip\n"
    assert expected_sha256(deno, "deno-x.zip") == h
    assert expected_sha256(f"{other}  yt-dlp\n", "yt-dlp.exe") == ""
    assert expected_sha256("<html>error</html>", "yt-dlp.exe") == ""


def test_installer_refuses_a_wrong_file(app, tmp_path, monkeypatch):
    import functools
    import hashlib
    import threading
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

    from zero import binaries as B

    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    srv = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(tmp_path)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}/tool.exe"
    (tmp_path / "tool.exe").write_bytes(b"good")
    monkeypatch.setitem(B.CHECKSUMS, url, url + ".sums")
    inst = B.ToolInstaller([])
    (tmp_path / "tool.exe.sums").write_text(hashlib.sha256(b"good").hexdigest() + "  tool.exe\n")
    inst._fetch(url, tmp_path / "out", "tool")
    (tmp_path / "tool.exe").write_bytes(b"evil")
    with pytest.raises(RuntimeError, match="doesn't match"):
        inst._fetch(url, tmp_path / "out", "tool")
    srv.shutdown()


def test_second_copy_raises_the_first(app, spin):
    import subprocess
    import sys

    from zero.single import SingleInstance
    first, raised = SingleInstance(), []
    first.raise_requested.connect(lambda: raised.append(1))
    assert first.acquire()
    code = ("from PySide6.QtCore import QCoreApplication as A; a=A([]); from zero.single import SingleInstance as S;"
            "s=S(); print(s.acquire()); s.release()")
    run = lambda: subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True,
                                   cwd=os.path.dirname(os.path.dirname(__file__)))
    p = run()
    assert spin(lambda: p.poll() is not None)
    assert p.stdout.read().strip() == "False" and spin(lambda: raised)
    first.release()
    p = run()
    p.wait(20)
    assert p.stdout.read().strip() == "True"
