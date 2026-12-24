"""Recover's web app: serves the pages and passes orders on to the restore service.

It holds nothing worth stealing. Who is asking is in the ticket that mailcow's sign-in signed; this program cannot read
the key, so it cannot make a ticket, only pass one on."""
import json
import os
import re
import socket
import socketserver
import sys
import threading
from http.server import BaseHTTPRequestHandler

HERE = os.path.dirname(os.path.abspath(__file__))
SOCKET = os.environ.get("RECOVER_SOCKET", "/run/web/web.sock")
SERVICE = os.environ.get("RECOVER_SERVICE", "/run/service/api.sock")
BODY_MAX = 64 * 1024
TYPES = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".woff2": "font/woff2", ".html": "text/html; charset=utf-8"}
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; connect-src 'self'; "
       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'; require-trusted-types-for 'script'")


def order(name, ticket, args):
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(170)
        s.connect(SERVICE)
        s.sendall(json.dumps({"order": name, "ticket": ticket, "args": args}).encode() + b"\n")
        with s.makefile("rb") as f:
            line = f.readline()
    if not line.endswith(b"\n"):
        raise OSError("no answer")
    return line


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version, protocol_version, timeout = "recover", "", "HTTP/1.1", 30

    def address_string(self):
        return "-"

    def log_message(self, fmt, *args):
        # Only the kind of request, never what is in it.
        sys.stderr.write(f"{self.command} {re.sub(r'[^a-z0-9/._-]', '?', self.path.split('?')[0][:80])} {args[1] if len(args) > 1 else ''}\n")

    def answer(self, status, body, kind="application/json", cache="no-store"):
        self.send_response(status)
        for k, v in (("Content-Type", kind), ("Content-Length", str(len(body))), ("Cache-Control", cache), ("X-Content-Type-Options", "nosniff"),
                     ("X-Frame-Options", "DENY"), ("Referrer-Policy", "no-referrer"), ("Content-Security-Policy", CSP),
                     ("Cross-Origin-Opener-Policy", "same-origin"), ("Cross-Origin-Resource-Policy", "same-origin")):
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def error(self, status, code):
        self.close_connection = True
        self.answer(status, json.dumps({"error": code}).encode())

    def page(self, name, status=200):
        # Looked up among the files that exist, so a name from the address never becomes a path.
        path = {x: f"{HERE}/static/{x}" for x in os.listdir(f"{HERE}/static")}.get(name)
        if not path:
            return self.error(404, "unknown")
        with open(path, "rb") as f:
            body = f.read()
        ext = os.path.splitext(name)[1]
        if ext == ".html":
            # The files' own time in their address, so an update is not hidden behind the cache.
            body = re.sub(rb'"/recover/static/([a-z0-9-]+\.(?:js|css))"', lambda m: b'"/recover/static/%s?v=%d"' % (
                m[1], os.path.getmtime(f"{HERE}/static/{m[1].decode()}")), body)
        self.answer(status, body, TYPES[ext], "no-store" if ext == ".html" else "public, max-age=3600")

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/recover/":
            return self.page("index.html")
        if path == "/recover/signin":
            return self.page("signin.html", 401)
        if path.startswith("/recover/static/") and path.endswith((".js", ".css", ".svg", ".woff2")):
            return self.page(path[len("/recover/static/"):])
        self.error(404, "unknown")

    do_HEAD = do_GET

    def do_POST(self):
        m = re.fullmatch(r"/recover/api/([a-z]{2,20})", self.path)
        if not m:
            return self.error(404, "unknown")
        # Another site can neither send this header nor claim to be this one.
        if self.headers.get("X-Recover") != "1" or self.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin":
            return self.error(403, "refused")
        size = self.headers.get("Content-Length", "")
        if not re.fullmatch(r"[0-9]{1,6}", size) or int(size) > BODY_MAX or self.headers.get("Transfer-Encoding"):
            return self.error(413, "invalid")
        try:
            args = json.loads(self.rfile.read(int(size)) or b"{}")
        except (ValueError, RecursionError):
            return self.error(400, "invalid")
        try:
            self.answer(200, order(m[1], self.headers.get("X-Recover-Ticket", ""), args))
        except OSError as e:
            sys.stderr.write(f"service: {type(e).__name__}\n")
            self.error(503, "down")


# Alpine gives a thread so little stack that deeply nested JSON would end the whole program instead of being refused.
threading.stack_size(8 * 1024 * 1024)


class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    request_queue_size = 64

    def get_request(self):
        s, _ = super().get_request()
        return s, ("-", 0)

    def handle_error(self, request, client_address):
        sys.stderr.write(f"request: {sys.exc_info()[0].__name__}\n")


if __name__ == "__main__":
    if os.path.exists(SOCKET):
        os.unlink(SOCKET)
    os.umask(0o117)
    Server(SOCKET, Handler).serve_forever()
