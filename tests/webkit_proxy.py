"""Loopback-only HTTPS fixture for OriginTests. Never forwards traffic."""

import socketserver
import ssl
import subprocess
from pathlib import Path

subprocess.run(["/usr/bin/openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                "-days", "1", "-keyout", "key", "-out", "cert", "-subj", "/CN=desk.test"],
               check=True, stderr=subprocess.DEVNULL)
tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
tls.load_cert_chain("cert", "key")


def read_header(sock):
    data = bytearray()
    while len(data) < 32768 and not data.endswith(b"\r\n\r\n"):
        ch = sock.recv(1)
        if not ch:
            raise EOFError
        data.extend(ch)
    return bytes(data)


class Fixture(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.settimeout(5)
        try:
            destination = read_header(self.request).split()[1]
            if destination != b"desk.test:443":
                Path("leak").touch()
                return
            self.request.sendall(b"HTTP/1.1 200 OK\r\n\r\n")
            with tls.wrap_socket(self.request, server_side=True) as sock:
                path = read_header(sock).split()[1]
                if path == b"/":
                    result = b"""200 OK\r
Set-Cookie: fixture=test; Secure; HttpOnly\r
Content-Type: text/html\r
\r
<img src="https://desk.test:8443/direct"><img src="/image">
<script>window.onload = () => { location.href = "/jump" }</script>"""
                else:
                    if path in [b"/jump", b"/image"]:
                        Path(path[1:].decode()).touch()
                    result = b"302 Found\r\nLocation: https://desk.test:8443/other\r\n\r\n"
                sock.sendall(b"HTTP/1.1 " + result)
        except (OSError, EOFError):
            return


with socketserver.ThreadingTCPServer(("127.0.0.1", 0), Fixture) as server:
    Path("port").write_text(str(server.server_address[1]))
    server.serve_forever()
