"""Convert tab: real ffmpeg runs on small generated clips."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from zero import transcode as T
from zero.convert import Converter
from zero.convert_queue import FINISHED, ConvertQueue
from zero.binaries import Tools

FF, FP = shutil.which("ffmpeg"), shutil.which("ffprobe")
pytestmark = pytest.mark.skipif(not (FF and FP), reason="ffmpeg not found")
FONT = Path(__file__).resolve().parent.parent / "assets/fonts/IBMPlexSans-Bold.ttf"


def ff(*a):
    subprocess.run([FF, "-v", "error", "-y", *map(str, a)], check=True)


def clip(path, size, secs=1, *extra):
    ff("-f", "lavfi", "-i", f"testsrc2=s={size}:r=30:d={secs}", "-f", "lavfi", "-i", f"sine=d={secs}",
       "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", *extra, path)
    return path


@pytest.fixture(scope="module")
def media(tmp_path_factory):
    d = tmp_path_factory.mktemp("media")
    clip(d / "land.mp4", "1920x1080")
    clip(d / "port.mp4", "1080x1920")
    clip(d / "long.mp4", "320x180", 12, "-g", "300")
    ff("-display_rotation", "90", "-i", d / "land.mp4", "-c", "copy", d / "phone.mp4")
    (d / "s.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nhi\n")
    (d / "l.srt").write_text("".join(f"{i + 1}\n00:00:{i:02},000 --> 00:00:{i:02},900\nline {i}\n\n" for i in range(12)))
    ff("-i", d / "long.mp4", "-i", d / "l.srt", "-map", "0", "-map", "1", "-c", "copy", d / "longsubs.mkv")
    ff("-i", d / "land.mp4", "-i", d / "s.srt", "-attach", FONT, "-metadata:s:t", "mimetype=font/ttf",
       "-map", "0", "-map", "1", "-c", "copy", "-c:s", "ass", d / "fonts.mkv")
    for name, trc in (("pq", "smpte2084"), ("hlg", "arib-std-b67")):
        ff("-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=1", "-c:v", "libx265", "-pix_fmt", "yuv420p10le",
           "-x265-params", f"log-level=error:colorprim=bt2020:transfer={trc}:colormatrix=bt2020nc", d / f"{name}.mp4")
    return d


@pytest.fixture
def convert(media, tmp_path):
    def run(name, **opts):
        info = T.probe(str(media / name), FP)
        plan = T.build_plan(info, T.Options(out_dir=str(tmp_path), **opts), str(tmp_path))
        for args in plan.passes:
            r = subprocess.run([FF, *args], capture_output=True, text=True)
            assert r.returncode == 0, r.stderr[-800:]
        out = subprocess.run([FP, "-v", "error", "-show_streams", "-show_format", "-of", "json", plan.temp_output],
                             capture_output=True, text=True, check=True).stdout
        data = json.loads(out)
        data["v"] = next(s for s in data["streams"] if s["codec_type"] == "video")
        data["plan"] = plan
        return data
    return run


@pytest.mark.parametrize("name,height,want", [
    ("port.mp4", 1080, (1080, 1920)), ("port.mp4", 720, (720, 1280)), ("phone.mp4", 720, (720, 1280)),
    ("phone.mp4", 1080, (1080, 1920)), ("land.mp4", 720, (1280, 720))])
def test_resolution_is_the_short_side(convert, name, height, want):
    v = convert(name, height=height, vcodec="h264")["v"]
    assert (v["width"], v["height"]) == want


def test_target_size_scales_vertical_video(convert):
    d = convert("port.mp4", size_mode="target", target_mb=0.12)
    assert d["v"]["width"] < d["v"]["height"] and d["v"]["width"] in (360, 480, 720)


@pytest.mark.parametrize("target,vcodec", [("mp4", "h264"), ("mp4", "h265"), ("webm", "vp9"), ("mp4", "av1")])
def test_fit_a_size(convert, target, vcodec):
    """Clip with audio: ffmpeg 8+ applied the two-pass option to the audio track and failed."""
    d = convert("long.mp4", target=target, vcodec=vcodec, size_mode="target", target_mb=0.5)
    assert 0.1 < int(d["format"]["size"]) / 1024 / 1024 <= 0.5


@pytest.mark.parametrize("target", ["mp3", "m4a", "opus", "ogg", "flac", "alac", "wav", "ac3"])
def test_audio_outputs(media, tmp_path, target):
    info = T.probe(str(media / "long.mp4"), FP)
    plan = T.build_plan(info, T.Options(target=target, trim_start=2.0, out_dir=str(tmp_path)), str(tmp_path))
    r = subprocess.run([FF, *plan.passes[0]], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-500:]
    assert T.probe(plan.temp_output, FP).duration == pytest.approx(10, abs=0.15)


@pytest.mark.parametrize("target", ["mkv", "ts", "avi", "webm", "mp4", "mov"])
def test_trim_length(convert, target):
    d = convert("long.mp4", target=target, trim_start=5.0, trim_end=8.0)
    assert float(d["format"]["duration"]) == pytest.approx(3, abs=0.15)


def test_trim_keeps_subtitles_in_sync(convert):
    d = convert("longsubs.mkv", target="mkv", trim_start=5.0, trim_end=8.0)
    assert float(d["format"]["duration"]) == pytest.approx(3, abs=0.15)
    out = subprocess.run([FF, "-v", "error", "-i", d["plan"].temp_output, "-f", "srt", "-"],
                         capture_output=True, text=True).stdout
    assert out.splitlines()[1].startswith("00:00:00,0") and "line 5" in out and "line 4" not in out, out


def test_trim_keeps_codec_and_notes_rough_cut(convert):
    assert convert("long.mp4", target="mkv", trim_start=5.0)["plan"].description.startswith("H.264")
    d = convert("long.mp4", target="mkv", vcodec="copy", trim_start=5.0, trim_end=8.0)
    assert "keyframe" in d["plan"].description
    assert convert("long.mp4", target="mkv", trim_end=3.0)["plan"].description.startswith("Remux")


@pytest.mark.parametrize("vcodec", ["copy", "h264"])
def test_mkv_keeps_fonts(convert, vcodec):
    kinds = [s["codec_type"] for s in convert("fonts.mkv", target="mkv", vcodec=vcodec)["streams"]]
    assert kinds.count("attachment") == 1 and kinds.count("subtitle") == 1


@pytest.mark.parametrize("name", ["pq.mp4", "hlg.mp4"])
def test_hdr(convert, name):
    d = convert(name, vcodec="h264")
    assert d["v"]["color_transfer"] == "bt709" and d["v"]["pix_fmt"] == "yuv420p"
    assert "HDR to SDR" in d["plan"].description
    d = convert(name, vcodec="h265", quality="smaller")
    assert d["v"]["color_transfer"] != "bt709" and "10" in d["v"]["pix_fmt"]
    convert(name, target="gif")


def test_convert_queue_end_to_end(app, spin, media, tmp_path):
    q = ConvertQueue(lambda: Tools(None, FF, FP, None))
    items = [q.add(str(media / n)) for n in ("port.mp4", "pq.mp4")]
    for it in items:
        q.set_info(it.id, T.probe(it.path, FP))
    q.start(T.Options(out_dir=str(tmp_path), vcodec="h264", height=720))
    assert spin(lambda: all(i.status in FINISHED for i in items), 60)
    assert [i.status for i in items] == ["done", "done"], [i.error for i in items]


@pytest.mark.parametrize("name", ["pq.mp4", "land.mp4"])
def test_converter_after_download(app, spin, media, tmp_path, name):
    src = tmp_path / name
    shutil.copy(media / name, src)
    if name == "land.mp4":
        ff("-i", src, "-c:v", "libx265", "-x265-params", "log-level=error", tmp_path / "x.mp4")
        src = tmp_path / "x.mp4"
    c, res = Converter(FF, FP, app), []
    c.done.connect(lambda ok, msg: res.append((ok, msg)))
    c.start(str(src), "h264")
    assert spin(lambda: res, 60) and res[0][0], res
    v = T.probe(str(src), FP).video
    assert v.codec == "h264" and not v.hdr
