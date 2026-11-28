#!/usr/bin/env python3
"""OpenAI 互換 API の前に立ち、届いた依頼の本文（JSON）をファイルに保存して、そのまま先へ流す（ストリームもそのまま返す）。

OpenCode などのクライアントが、実際にどんなサンプリングの値（temperature・top_p など）とシステムプロンプトを送っているかを見るために使う。
Python 3.10 以降・標準ライブラリだけ。127.0.0.1 だけで待つ。

使い方: python request_capture_proxy.py --listen 8239 --upstream http://127.0.0.1:8230 --dir captured
  クライアントの baseURL を http://127.0.0.1:8239/v1 にする。/v1/chat/completions の本文が captured/0001.json … になる。
"""
from __future__ import annotations

import argparse
import http.server
import itertools
import json
import socketserver
import urllib.request
from pathlib import Path

counter = itertools.count(1)


def make_handler(upstream: str, out: Path):
    class H(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _forward(self, body: bytes | None) -> None:
            headers = {k: v for k, v in self.headers.items() if k.lower() not in ("host", "content-length", "connection", "accept-encoding")}
            req = urllib.request.Request(upstream + self.path, data=body, headers=headers, method=self.command)
            try:
                resp = urllib.request.urlopen(req, timeout=7200)
            except urllib.error.HTTPError as e:
                resp = e
            self.send_response(resp.status)
            for k, v in resp.headers.items():
                if k.lower() not in ("transfer-encoding", "connection", "content-length"):
                    self.send_header(k, v)
            self.send_header("Transfer-Encoding", "chunked")
            self.send_header("Connection", "close")
            self.end_headers()
            while True:
                chunk = resp.read1(65536) if hasattr(resp, "read1") else resp.read(65536)
                if not chunk:
                    break
                self.wfile.write(f"{len(chunk):x}\r\n".encode() + chunk + b"\r\n")
                self.wfile.flush()
            self.wfile.write(b"0\r\n\r\n")
            self.close_connection = True

        def do_GET(self):  # noqa: N802
            self._forward(None)

        def do_POST(self):  # noqa: N802
            body = self.rfile.read(int(self.headers.get("Content-Length", "0") or 0))
            if self.path.endswith("/chat/completions"):
                n = next(counter)
                try:
                    (out / f"{n:04d}.json").write_text(json.dumps(json.loads(body), ensure_ascii=False, indent=1), encoding="utf-8")
                except ValueError:
                    (out / f"{n:04d}.bin").write_bytes(body)
            self._forward(body)

        def log_message(self, *args):
            pass
    return H


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--listen", type=int, default=8239)
    ap.add_argument("--upstream", default="http://127.0.0.1:8230")
    ap.add_argument("--dir", default="captured")
    a = ap.parse_args()
    out = Path(a.dir)
    out.mkdir(parents=True, exist_ok=True)

    class S(socketserver.ThreadingMixIn, http.server.HTTPServer):
        daemon_threads = True
    S(("127.0.0.1", a.listen), make_handler(a.upstream.rstrip("/"), out)).serve_forever()


if __name__ == "__main__":
    main()
