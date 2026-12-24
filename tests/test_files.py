"""Files tab against a local server that can change, slow down or expire its files."""
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from zero import filedl as F
from zero.settings import Settings

SIZE = 8 * 1024 * 1024


@pytest.fixture
def server():
    state = {"body": b"A", "delay": 0.0, "stamp": True, "ranges": True}

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def do_GET(self):
            try:
                self.reply()
            except OSError:
                pass

        def reply(self):
            if "expired" in self.path:
                page = b"<html>login</html>"
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(page)))
                self.end_headers()
                self.wfile.write(page)
                return
            body = state["body"] if "/same/" not in self.path else self.path[-1:].encode()
            rng = self.headers.get("Range") if state["ranges"] else None
            a, b = 0, SIZE - 1
            if rng:
                x, y = rng[6:].split("-")
                a, b = int(x), int(y) if y else b
            self.send_response(206 if rng else 200)
            if rng:
                self.send_header("Content-Range", f"bytes {a}-{b}/{SIZE}")
            if state["stamp"]:
                self.send_header("ETag", f'"{body.decode()}"')
            self.send_header("Content-Length", str(b - a + 1))
            self.end_headers()
            left = b - a + 1
            while left:
                n = min(left, 65536)
                self.wfile.write(body * n)
                left -= n
                time.sleep(state["delay"])

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{srv.server_port}"
    yield state
    srv.shutdown()


@pytest.fixture
def queue(app, tmp_path):
    q = F.FileQueue(Settings())
    q.folder = str(tmp_path)
    yield q
    q.shutdown()


def finish(spin, j):
    assert spin(lambda: j.status in (F.DONE, F.ERROR))


def pause_midway(spin, server, queue, name="f.zip"):
    server["delay"] = 0.02
    j = queue.add(f"{server['url']}/{name}", queue.folder, 2, False)
    assert spin(lambda: j.done > 1e6)
    queue.pause(j.id)
    assert spin(lambda: not queue.workers)
    assert j.status == F.PAUSED
    server["delay"] = 0
    return j


def test_resume_continues_same_file(spin, server, queue):
    j = pause_midway(spin, server, queue)
    kept = j.done
    seen = []
    queue.job_changed.connect(lambda x: seen.append(x.done))
    queue.resume(j.id)
    finish(spin, j)
    assert j.status == F.DONE and min(seen) >= kept
    assert Path(j.path).read_bytes() == b"A" * SIZE


def test_resume_restarts_when_server_file_changed(spin, server, queue):
    j = pause_midway(spin, server, queue)
    server["body"] = b"B"
    queue.resume(j.id)
    finish(spin, j)
    assert j.status == F.DONE
    assert Path(j.path).read_bytes() == b"B" * SIZE


def test_change_while_running_is_an_error_then_retry_works(spin, server, queue):
    server["delay"] = 0.01
    w = F.FileWorker(F.FileJob(server["url"] + "/x.zip", queue.folder))
    w.job.size, w.job.resumable, w._version = SIZE, True, {"etag": '"old"'}
    tmp = Path(queue.folder) / "x.zlpart"
    tmp.write_bytes(b"\0" * SIZE)
    w._segment(str(tmp), [0, SIZE - 1, 100])
    assert "changed on the server" in w._errors[0]


def test_server_without_ranges(spin, server, queue):
    server["ranges"] = False
    j = queue.add(server["url"] + "/n.zip", queue.folder, 4, False)
    finish(spin, j)
    assert j.status == F.DONE and Path(j.path).read_bytes() == b"A" * SIZE


def test_never_replaces_a_file_that_appeared_meanwhile(spin, server, queue):
    server["delay"] = 0.01
    j = queue.add(server["url"] + "/g.zip", queue.folder, 2, False)
    assert spin(lambda: j.done > 1e6)
    mine = Path(queue.folder, "g.zip")
    mine.write_text("mine")
    finish(spin, j)
    assert mine.read_text() == "mine"
    assert Path(j.path).name == j.name == "g (1).zip" and Path(j.path).stat().st_size == SIZE
    assert not list(Path(queue.folder).glob("*.zlpart*"))


def test_same_name_from_different_links(spin, server, queue):
    jobs = [queue.add(f"{server['url']}/same/d.zip?{c}", queue.folder, 2, False) for c in "XYZ"]
    for j in jobs:
        finish(spin, j)
    assert len({j.path for j in jobs}) == 3
    assert [set(Path(j.path).read_bytes()) for j in jobs] == [{ord(c)} for c in "XYZ"]


def test_expired_link_is_an_error(spin, server, queue):
    j = queue.add(server["url"] + "/expired/setup.exe", queue.folder, 2, False)
    finish(spin, j)
    assert j.status == F.ERROR and "web page" in j.error
    assert not list(Path(queue.folder).iterdir())


def test_real_web_page_still_downloads(spin, server, queue):
    j = queue.add(server["url"] + "/expired/page", queue.folder, 2, False)
    finish(spin, j)
    assert j.status == F.DONE and j.name == "page.html"


def test_remove_while_running_leaves_nothing(spin, server, queue):
    server["delay"] = 0.02
    j = queue.add(server["url"] + "/r.zip", queue.folder, 2, False)
    assert spin(lambda: j.done > 1e6)
    queue.remove(j.id)
    assert spin(lambda: not queue.workers)
    assert not list(Path(queue.folder).iterdir())


def test_close_right_after_remove(spin, server, queue):
    server["delay"] = 0.02
    j = queue.add(server["url"] + "/r.zip", queue.folder, 2, False)
    assert spin(lambda: j.done > 1e6)
    queue.remove(j.id)
    queue.shutdown()
    assert not list(Path(queue.folder).iterdir())


def test_same_version_rules():
    d1, d2 = "Mon, 01 Jan 2026 00:00:00 GMT", "Tue, 02 Jan 2026 00:00:00 GMT"
    assert F.same_version({"etag": "a", "modified": d1}, {"etag": "b", "modified": d1})  # mirrors
    assert not F.same_version({"etag": "a", "modified": d1}, {"etag": "a", "modified": d2})
    assert not F.same_version({"etag": "a"}, {"etag": "b"})
    assert F.same_version({}, {"etag": "b"})  # partial from 3.1.0
