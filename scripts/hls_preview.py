#!/usr/bin/env python3
"""모의 CCTV 스트림 브라우저 미리보기 (HLS 프런트 서버).

MediaMTX의 HLS 서버(로컬 8888) 앞단에서 8554 포트를 열고,
루트(/)는 플레이어 페이지(/<스트림>/)로 안내하며 나머지 요청은 그대로 전달한다.
MediaMTX는 루트 경로에 페이지를 제공하지 않기 때문에 이 프런트가 필요하다.

사용:
    python scripts/hls_preview.py --port 8554 --upstream http://127.0.0.1:8888 --stream cam1

표준 라이브러리만 사용한다 (별도 의존성 없음).
"""

from __future__ import annotations

import argparse
import sys
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

#: 전달하지 않는 헤더 (연결 제어·길이·서버 정보는 프런트가 다시 만든다)
HOP_BY_HOP = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
    "content-length",
    "server",
    "date",
}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """리다이렉트를 따라가지 않는다 (쿠키 확인용 302를 브라우저에 그대로 전달하기 위함)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001, D102
        return None


def make_handler(upstream: str, stream: str) -> type[BaseHTTPRequestHandler]:
    upstream = upstream.rstrip("/")
    player_path = f"/{stream}/"
    opener = urllib.request.build_opener(_NoRedirect)

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "hls-preview"

        def do_GET(self) -> None:  # noqa: N802
            self._handle(send_body=True)

        def do_HEAD(self) -> None:  # noqa: N802
            self._handle(send_body=False)

        def _handle(self, send_body: bool) -> None:
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html", f"/{stream}"):
                self._redirect(player_path)
                return
            self._proxy(send_body)

        def _redirect(self, location: str) -> None:
            self.send_response(302)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _proxy(self, send_body: bool) -> None:
            request = urllib.request.Request(
                upstream + self.path,
                headers={
                    "Cookie": self.headers.get("Cookie", ""),
                    "User-Agent": self.headers.get("User-Agent", "hls-preview"),
                },
            )
            try:
                response = opener.open(request, timeout=10)
            except urllib.error.HTTPError as exc:
                response = exc  # 3xx·4xx·5xx 응답도 그대로 전달한다
            except urllib.error.URLError as exc:
                self.send_error(502, f"HLS upstream unavailable: {exc.reason}")
                return

            with response:
                body = response.read()
            self.send_response(getattr(response, "status", response.getcode()))
            for key, value in response.headers.items():
                if key.lower() in HOP_BY_HOP:
                    continue
                if key.lower() == "location" and value.startswith(upstream):
                    value = value[len(upstream) :]
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if send_body:
                self.wfile.write(body)

        def log_message(self, fmt: str, *args) -> None:  # noqa: ANN002
            sys.stderr.write(f"[hls-preview] {self.address_string()} {fmt % args}\n")

    return Handler


def main() -> int:
    parser = argparse.ArgumentParser(description="HLS 미리보기 프런트 서버")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8554)
    parser.add_argument("--upstream", default="http://127.0.0.1:8888", help="MediaMTX HLS 주소")
    parser.add_argument("--stream", default="cam1", help="스트림 경로 이름")
    args = parser.parse_args()

    server = ThreadingHTTPServer((args.host, args.port), make_handler(args.upstream, args.stream))
    server.daemon_threads = True
    print(f"[hls-preview] http://{args.host}:{args.port}/ → {args.upstream}/{args.stream}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
