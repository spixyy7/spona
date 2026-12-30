import hashlib
import io
import ipaddress
import json
import secrets
import socket
import socketserver
import ssl
import threading
import time
from datetime import datetime, timedelta, timezone
from queue import SimpleQueue

import psutil
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from PIL import Image

PORT = 47616
NETWORKS = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10")))
LIMIT = 32 * 1024 * 1024


def addresses():
    found = []
    for name, items in psutil.net_if_addrs().items():
        for item in items:
            if item.family == socket.AF_INET and any(ipaddress.ip_address(item.address) in n for n in NETWORKS):
                found.append((name, item.address))
    return sorted(found, key=lambda pair: ("tailscale" not in pair[0].lower(), "wi-fi" not in pair[0].lower()))


def digest(data):
    return hashlib.sha256(data).digest()


class Receiver:
    def __init__(self, home, folder):
        home.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.folder = folder
        self.arrivals = SimpleQueue()
        self.lock = threading.Lock()
        self.slots = threading.BoundedSemaphore(4)
        self.devices = home / "paired.json"
        try:
            stored = json.loads(self.devices.read_text()) if self.devices.exists() else {}
            self.tokens = {k: v for k, v in stored.items() if len(k) == 64 and type(v) is bool}
        except (OSError, ValueError, AttributeError):
            self.tokens = {}
        self.expires = 0
        self.status = ""
        self.text = None
        pem = home / "identity.pem"
        if not pem.exists():
            key = ec.generate_private_key(ec.SECP256R1())
            name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Spona")])
            now = datetime.now(timezone.utc)
            cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
                    .public_key(key.public_key()).serial_number(x509.random_serial_number())
                    .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=3650))
                    .sign(key, hashes.SHA256()))
            with pem.open("xb") as file:
                file.write(cert.public_bytes(serialization.Encoding.PEM))
                file.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                             serialization.NoEncryption()))
        self.pin = digest(x509.load_pem_x509_certificate(pem.read_bytes()).public_bytes(serialization.Encoding.DER))
        self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.tls.minimum_version = ssl.TLSVersion.TLSv1_2
        self.tls.load_cert_chain(pem)

    def invite(self, hosts):
        with self.lock:
            self.code = secrets.token_bytes(32)
            self.expires = time.monotonic() + 300
            return "spona1|" + ",".join(hosts) + "|" + self.pin.hex() + "|" + self.code.hex()

    def persist(self, tokens):
        tmp = self.devices.with_suffix(".tmp")
        tmp.write_text(json.dumps(tokens))
        tmp.replace(self.devices)
        self.tokens = tokens

    def revoke(self):
        with self.lock:
            self.expires = 0
            self.persist({})
            self.text = None
            self.status = "All phones disconnected"

    def select(self, key, selected):
        with self.lock:
            if key in self.tokens:
                self.persist({**self.tokens, key: selected})
                if not selected:
                    self.text = None

    def forget(self, key):
        with self.lock:
            self.persist({k: v for k, v in self.tokens.items() if k != key})
            self.text = None
            self.status = "Phone disconnected"

    def handle(self, stream, send):
        header = stream.read(33)
        if len(header) != 33:
            return
        action, secret = header[0], header[1:]
        with self.lock:
            if action == 1:
                if time.monotonic() >= self.expires or not secrets.compare_digest(self.code, secret):
                    send(b"N")
                    return
                token = secrets.token_bytes(32)
                self.persist({**self.tokens, digest(token).hex(): False})
                self.expires = 0
                self.status = "Check the matching phone ID below"
                send(b"Y" + token)
                return
            auth = digest(secret).hex()
            if action not in (2, 3, 4) or not self.tokens.get(auth):
                send(b"N")
                return
        send(b"Y")
        length = int.from_bytes(stream.read(4), "big")
        if not 0 < length <= (65536 if action == 3 else LIMIT):
            send(b"B")
            return
        payload = stream.read(length)
        if len(payload) != length:
            return
        if action == 3:
            try:
                if length > 65536 or b"\0" in payload:
                    raise ValueError()
                text = payload.decode("utf-8")
            except ValueError:
                send(b"B")
                return
            with self.lock:
                if not self.tokens.get(auth):
                    send(b"N")
                    return
                self.text = text
                self.arrivals.put(None)
                self.status = time.strftime("%H:%M:%S") + "   Text from phone " + auth[:8]
            send(b"Y")
            return
        try:
            with Image.open(io.BytesIO(payload), formats=("PNG", "JPEG", "WEBP")) as image:
                if image.width * image.height > 50000000:
                    raise ValueError()
                ext = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}[image.format]
                image.load()
        except (ValueError, SyntaxError, OSError, Image.DecompressionBombError):
            send(b"B")
            return
        with self.lock:
            if not self.tokens.get(auth):
                send(b"N")
                return
            folder = self.folder()
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / ("Spona_" + digest(payload).hex()[:24] + "." + ext)
            if not path.exists():
                tmp = folder / (secrets.token_hex(16) + ".part")
                try:
                    tmp.write_bytes(payload)
                    tmp.replace(path)
                finally:
                    tmp.unlink(missing_ok=True)
            elif path.is_symlink() or path.read_bytes() != payload:
                send(b"B")
                return
            self.status = time.strftime("%H:%M:%S") + "   " + path.name
            self.arrivals.put(path)
        send(b"Y")


class Connection(socketserver.BaseRequestHandler):
    def handle(self):
        receiver = self.server.receiver
        self.request.settimeout(20)
        try:
            with receiver.tls.wrap_socket(self.request, server_side=True) as sock:
                with sock.makefile("rb") as stream:
                    receiver.handle(stream, sock.sendall)
        except OSError:
            pass


class Server(socketserver.ThreadingTCPServer):
    daemon_threads = True

    def __init__(self, host, receiver):
        self.receiver = receiver
        super().__init__((host, PORT), Connection)

    def process_request(self, request, client_address):
        if self.receiver.slots.acquire(False):
            super().process_request(request, client_address)
        else:
            request.close()

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.receiver.slots.release()

    def start(self):
        threading.Thread(target=self.serve_forever, daemon=True).start()
