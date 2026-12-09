#!/usr/bin/env python3
import http.server
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path


def generate_dummy_video() -> bytes:
    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tf:
        clip_path = tf.name

    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        "testsrc=duration=0.5:size=320x240:rate=10",
        "-f",
        "lavfi",
        "-i",
        "sine=duration=0.5:frequency=440",
        "-c:v",
        "libx264",
        "-c:a",
        "aac",
        clip_path,
    ]
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
    with open(clip_path, "rb") as f:
        video_bytes = f.read()
    Path(clip_path).unlink(missing_ok=True)
    return video_bytes


FOUND_RECORDINGS = (
    "found=2\r\n"
    "items[0].Channel=0\r\n"
    "items[0].StartTime=2026-09-09 08:00:00\r\n"
    "items[0].EndTime=2026-09-09 08:15:00\r\n"
    "items[0].FilePath=/mnt/sd/2026-09-09/001.mp4\r\n"
    "items[0].Length=1048576\r\n"
    "items[1].Channel=0\r\n"
    "items[1].StartTime=2026-09-09 08:15:00\r\n"
    "items[1].EndTime=2026-09-09 08:30:00\r\n"
    "items[1].FilePath=/mnt/sd/2026-09-09/002.mp4\r\n"
    "items[1].Length=1048576\r\n"
)


class MockCameraHandler(http.server.BaseHTTPRequestHandler):
    video_data = b""
    find_count = 0

    def do_GET(self) -> None:
        url = urllib.parse.urlparse(self.path)
        if url.path.startswith("/cgi-bin/RPC_Loadfile/"):
            self._send_video()
            return
        routes = {
            "/cgi-bin/mediaFileFind.cgi": self._media_file_find,
            "/cgi-bin/global.cgi": self._current_time,
            "/shutdown": self._shutdown,
        }
        routes.get(url.path, self._not_found)(urllib.parse.parse_qs(url.query))

    def _media_file_find(self, query: dict[str, list[str]]) -> None:
        actions = {
            "factory.create": self._create_finder,
            "findFile": self._find_file,
            "findNextFile": self._find_next_file,
            "close": self._ok,
            "destroy": self._ok,
        }
        actions.get(query.get("action", [""])[0], self._not_found)(query)

    def _create_finder(self, query: dict[str, list[str]]) -> None:
        self._send_text("result=12345\r\n")

    def _find_file(self, query: dict[str, list[str]]) -> None:
        MockCameraHandler.find_count = 0
        self._ok(query)

    def _find_next_file(self, query: dict[str, list[str]]) -> None:
        first = MockCameraHandler.find_count == 0
        MockCameraHandler.find_count += 1
        self._send_text(FOUND_RECORDINGS if first else "found=0\r\n")

    def _current_time(self, query: dict[str, list[str]]) -> None:
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        self._send_text(f"result={now}\r\n")

    def _shutdown(self, query: dict[str, list[str]]) -> None:
        self._send_text("bye\r\n")
        threading.Thread(target=self.server.shutdown).start()

    def _ok(self, query: dict[str, list[str]]) -> None:
        self._send_text("OK\r\n")

    def _not_found(self, query: dict[str, list[str]]) -> None:
        self.send_response(404)
        self.end_headers()

    def _send_text(self, body: str) -> None:
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body.encode("utf-8"))

    def _send_video(self) -> None:
        time.sleep(0.3)
        self.send_response(200)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Content-Length", str(len(self.video_data)))
        self.end_headers()
        self.wfile.write(self.video_data)

    def log_message(self, *args: object) -> None:
        pass


def main() -> None:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    MockCameraHandler.video_data = generate_dummy_video()
    server = http.server.HTTPServer(("127.0.0.1", port), MockCameraHandler)
    # The bound port on stdout tells the caller the server is ready.
    print(server.server_port, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
