"""recover serve | index | watch | clean [--dry-run]"""
import argparse
import fcntl
import json
import os
import shutil
import signal
import socketserver
import sys
import threading

from . import clean, index, watch
from .backup import Backup, BackupError
from .config import WEB_GID, Config
from .mailcow import Mailcow, MailError
from .orders import Orders
from .store import Store
from .ticket import Refused

LINE = 200_000      # longest request: a ticket for many domains, and 2,000 ids


class Handler(socketserver.StreamRequestHandler):
    timeout = 20

    def handle(self):
        with self.server.slots:
            try:
                line = self.rfile.readline(LINE + 1)
                if len(line) > LINE or not line.endswith(b"\n"):
                    raise Refused("invalid")
                r = json.loads(line)
                if not isinstance(r, dict) or not isinstance(r.get("order"), str):
                    raise Refused("invalid")
                answer = {"ok": self.server.orders.handle(r["order"], r.get("ticket"), r.get("args", {}))}
            except Refused as e:
                answer = {"error": e.code}
            except (ValueError, RecursionError):
                answer = {"error": "invalid"}
            except (MailError, BackupError, OSError) as e:
                print(f"order: {e}", flush=True)
                answer = {"error": "failed"}
            except Exception as e:
                # No details to the web app: they may contain names or paths.
                print(f"order: {type(e).__name__}: {e}", flush=True)
                answer = {"error": "failed"}
            try:
                self.wfile.write(json.dumps(answer).encode() + b"\n")
            except (BrokenPipeError, TimeoutError):
                pass


class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = False
    request_queue_size = 32
    slots = threading.BoundedSemaphore(16)


def serve(config, store, mc, backup):
    with open(f"{config.base}/secrets/ticket_key", "rb") as f:
        key = f.read().strip()
    shutil.rmtree(f"{config.data}/work", ignore_errors=True)       # left over from a stop in the middle of a restore
    path = f"{config.run}/service/api.sock"
    if os.path.exists(path):
        os.unlink(path)
    old = os.umask(0o117)
    server = Server(path, Handler)
    os.umask(old)
    os.chown(path, 0, WEB_GID)
    server.orders = Orders(config, store, mc, backup, key)
    signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=server.shutdown).start())
    print("ready", flush=True)
    server.serve_forever()
    server.server_close()       # waits for restores that are still running


def main():
    ap = argparse.ArgumentParser(prog="recover", description=__doc__)
    sub = ap.add_subparsers(dest="what", required=True)
    sub.add_parser("serve")
    sub.add_parser("index")
    sub.add_parser("watch")
    sub.add_parser("clean").add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    os.umask(0o077)
    config = Config()
    store = Store(f"{config.data}/recover.db")
    mc = Mailcow(config)
    backup = Backup(config, store)
    if a.what == "serve":
        return serve(config, store, mc, backup)
    # One at a time; the lock goes away with the process.
    lock = open(f"{config.data}/{a.what}.lock", "w")
    fcntl.flock(lock, fcntl.LOCK_EX)
    try:
        if a.what == "watch":
            sys.exit(watch.run(config, store, mc, backup))
        sys.exit(index.run(config, store, mc, backup) if a.what == "index" else clean.run(config, store, mc, backup, a.dry_run))
    except (MailError, BackupError) as e:
        sys.exit(f"recover: {e}")


if __name__ == "__main__":
    main()
