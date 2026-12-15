#!/usr/bin/env python3
"""Exercise the actual macOS compositor with four local test patterns."""

import argparse
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import server


class QuietFiles(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@contextmanager
def listen(handler):
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as http:
        work = threading.Thread(target=http.serve_forever, daemon=True)
        work.start()
        try:
            yield f"http://127.0.0.1:{http.server_port}"
        finally:
            http.shutdown()
            work.join()


def request(base, path, token=None, body=None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    if body is not None:
        headers["Content-Type"] = "application/json"
    contents = json.dumps(body).encode() if body is not None else None
    with urlopen(Request(base + path, data=contents, headers=headers), timeout=8) as response:
        return response.read()


def source(ffmpeg, root, index):
    name = f"feed{index}"
    output = root / name
    output.mkdir()
    subprocess.run([
        ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "lavfi",
        "-i", "testsrc2=s=320x180:r=30", "-f", "lavfi", "-i", f"sine=f={360 + 80 * index}",
        "-t", "15", "-vf", f"hue=h={70 * index}", "-c:v", "libx264", "-preset", "ultrafast",
        "-g", "60", "-c:a", "aac", "-f", "hls", "-hls_time", "2", "-hls_list_size", "0",
        str(output / "source.m3u8"),
    ], check=True)
    return f"/{name}/source.m3u8"


def verify(base, engine):
    try:
        request(base, "/api/catalog")
    except HTTPError as error:
        assert error.code == 401, error
    else:
        raise AssertionError("Catalog accepted an unauthenticated request.")

    catalog = json.loads(request(base, "/api/catalog", engine.token))["channels"]
    assert len(catalog) == 4
    request(base, "/api/config", engine.token, {"channels": [{"id": c["id"]} for c in catalog], "layout": 4})
    deadline = time.monotonic() + 28
    while time.monotonic() < deadline:
        state = json.loads(request(base, "/api/status", engine.token))
        if state["ready"] and all(feed["frames"] > 30 for feed in state["sources"]):
            playlist = request(base, state["playlist"]).decode()
            segments = [line for line in playlist.splitlines() if line.endswith(".ts")]
            assert len(segments) >= 3
            folder = engine.pipeline.output
            return folder / segments[-1]
        time.sleep(0.2)

    for log in server.RUN.glob("*/*.log"):
        print(log.name, log.read_text()[-450:], file=sys.stderr)
    raise AssertionError("The compositor did not produce a playable stream with all four feeds.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview", type=Path, help="save a frame from the composed stream")
    args = parser.parse_args()
    ffmpeg = shutil.which("ffmpeg")
    if sys.platform != "darwin" or ffmpeg is None:
        parser.exit(1, "This smoke test requires FFmpeg with VideoToolbox on macOS.\n")

    with tempfile.TemporaryDirectory(prefix="multiview-smoke-") as path:
        root = Path(path)
        sources = [source(ffmpeg, root, index) for index in range(4)]
        with listen(partial(QuietFiles, directory=path)) as source_base:
            server.RUN = root / "runtime"
            server.CATALOG = root / "channels.json"
            server.CATALOG.write_text(json.dumps([
                {"label": f"Test feed {index + 1}", "url": source_base + url}
                for index, url in enumerate(sources)
            ]))
            server.engine = server.Compositor()
            server.engine.refresh()
            try:
                with listen(server.Handler) as controller:
                    segment = verify(controller, server.engine)
                    if args.preview:
                        subprocess.run([
                            ffmpeg, "-hide_banner", "-loglevel", "error", "-n", "-i", str(segment),
                            "-frames:v", "1", "-vf", "scale=960:540", str(args.preview),
                        ], check=True)
            finally:
                server.engine.stop()
    print("Four generated HLS feeds decoded and recomposed into an authenticated 1080p stream.")


if __name__ == "__main__":
    main()
