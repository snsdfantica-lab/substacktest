"""Serve the dashboard folder over HTTP (only once IT approves).

    python -m pm_dashboard.serve            # this PC only: http://localhost:8050/dashboard.html
    python -m pm_dashboard.serve --lan      # visible to the office network (no login!)

There is no authentication: with --lan, anyone on the network who knows the address can
see positions. Use it only on a trusted network, and only with IT's agreement.
"""

from __future__ import annotations

import argparse
import functools
import socket
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from pm_dashboard.refresh import load_config

ALLOWED = {"/", "/dashboard.html"}


class Handler(SimpleHTTPRequestHandler):
    def do_GET(self):                       # never serve the history DB, cache or workbook
        if self.path.split("?")[0] not in ALLOWED:
            self.send_error(404)
            return
        if self.path.startswith("/?") or self.path == "/":
            self.path = "/dashboard.html"
        super().do_GET()

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--config", type=Path)
    p.add_argument("--lan", action="store_true", help="listen on the office network, not just this PC")
    a = p.parse_args(argv if argv is not None else sys.argv[1:])
    cfg = load_config(a.config)
    port = int(cfg.get("serve_port", 8050))
    host = "0.0.0.0" if a.lan else "127.0.0.1"
    handler = functools.partial(Handler, directory=str(Path(cfg["output_dir"])))
    url = f"http://{socket.gethostname() if a.lan else 'localhost'}:{port}/"
    print(f"Serving {cfg['output_dir']} at {url}  (Ctrl+C to stop)")
    if a.lan:
        print("WARNING: no login. Anyone on this network with the address can see the page.")
    ThreadingHTTPServer((host, port), handler).serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
