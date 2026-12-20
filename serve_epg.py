"""Private LAN-only source; run on a trusted network, never expose to Internet."""
import argparse
import functools
import http.server
import threading
import time
from pathlib import Path
from build_epg import run

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", default="127.0.0.1", help="Use the local LAN IP for access from TV")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--output", type=Path, default=Path(__file__).parent / "output")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)

    def update():
        while True:
            try:
                run(args.output)
            except Exception as error:
                print(f"No se pudo actualizar; se conserva la guía anterior: {error}", flush=True)
            time.sleep(900)

    worker = threading.Thread(target=update, daemon=True)
    worker.start()

    class FeedHandler(http.server.SimpleHTTPRequestHandler):
        def do_GET(self):
            if self.path not in ("/epg.xml", "/epg.xml.gz", "/status.json"):
                self.send_error(404)
                return
            super().do_GET()

        def do_HEAD(self):
            if self.path not in ("/epg.xml", "/epg.xml.gz", "/status.json"):
                self.send_error(404)
                return
            super().do_HEAD()

    handler = functools.partial(FeedHandler, directory=str(args.output))
    with http.server.ThreadingHTTPServer((args.bind, args.port), handler) as server:
        print(f"Fuente privada: http://{args.bind}:{args.port}/epg.xml.gz", flush=True)
        server.serve_forever()

if __name__ == "__main__":
    main()
