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
from zeroconf import IPVersion, ServiceInfo, Zeroconf

PORT = 47616
NETWORKS = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10")))
LIMIT = 32 * 1024 * 1024


def addresses():
    active = psutil.net_if_stats()
    found = {}
    for name, items in psutil.net_if_addrs().items():
        if not active.get(name) or not active[name].isup:
            continue
        label = name.lower().replace("-", "").replace(" ", "")
        for item in items:
            if item.family != socket.AF_INET:
                continue
            ip = ipaddress.ip_address(item.address)
            if label.startswith("tailscale") and ip in NETWORKS[-1]:
                found[item.address] = "Tailscale"
            elif label.startswith(("wifi", "wlan", "wireless", "ethernet", "en0", "eth0", "wlp")) and any(
                ip in n for n in NETWORKS[:3]
            ):
                found[item.address] = "Ethernet" if label.startswith("eth") else "Wi-Fi"
    return dict(sorted(found.items(), key=lambda pair: pair[1] == "Tailscale")[:12])


class NetworkMonitor:
    def __init__(self, receiver):
        self.receiver = receiver
        self.servers = {}
        self.active = {}
        self.failed = ()
        self.advertiser = None
        self.advertised = ()
        self.stopped = threading.Event()

    def start(self):
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        try:
            while not self.stopped.is_set():
                try:
                    self.update(addresses())
                except (OSError, psutil.Error):
                    self.update({})
                self.stopped.wait(3)
        finally:
            self.update({})

    def update(self, routes):
        for host in set(self.servers) - routes.keys():
            server = self.servers.pop(host)
            server.shutdown()
            server.server_close()
        for host in routes:
            if host not in self.servers:
                try:
                    server = Server(host, self.receiver)
                    server.start()
                    self.servers[host] = server
                except OSError:
                    continue
        active = {ip: name for ip, name in routes.items() if ip in self.servers}
        self.failed = tuple(routes[ip] for ip in routes if ip not in active)
        self.receiver.routes = active
        for ip, name in active.items():
            if name == "Tailscale" and self.receiver.tail != ip:
                self.receiver.tail = ip
                try:
                    self.receiver.tail_file.write_text(ip)
                except OSError:
                    pass
        self.active = active
        local = tuple(ip for ip, name in active.items() if name != "Tailscale")
        if local != self.advertised:
            self.advertise(local)

    def advertise(self, local):
        if self.advertiser:
            self.advertiser.close()
            self.advertiser = None
        self.advertised = ()
        if not local:
            return
        name = "spona-" + self.receiver.pin.hex()[:16]
        service = "_spona._tcp.local."
        try:
            self.advertiser = Zeroconf(interfaces=list(local), ip_version=IPVersion.V4Only)
            info = ServiceInfo(service, name + "." + service, port=PORT, server=name + ".local.",
                               parsed_addresses=list(local))
            self.advertiser.register_service(info, strict=False)
            self.advertised = local
        except Exception:
            if self.advertiser:
                self.advertiser.close()
                self.advertiser = None


def digest(data):
    return hashlib.sha256(data).digest()


class Receiver:
    def __init__(self, home, folder, on_paired=None):
        self.on_paired = on_paired
        home.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.folder = folder
        self.arrivals = SimpleQueue()
        self.routes = {}
        self.tail_file = home / "last-tailnet.txt"
        self.tail = None
        try:
            saved = ipaddress.ip_address(self.tail_file.read_text().strip())
            if saved in NETWORKS[-1]:
                self.tail = str(saved)
        except (OSError, ValueError):
            pass
        self.last_route = ""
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

    def candidates(self):
        hosts = list(self.routes)
        if self.tail and self.tail not in hosts:
            hosts.append(self.tail)
        return hosts[:12]

    def confirmation(self):
        hosts = self.candidates()
        if not hosts:
            return b"Y"
        return b"Y" + bytes([len(hosts)]) + b"".join(socket.inet_aton(ip) for ip in hosts)

    def handle(self, stream, send, host=None):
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
                key = digest(token).hex()
                previous = self.tokens
                self.persist({**previous, key: False})
                self.expires = 0
                self.code = b""
                try:
                    send(b"Y" + token)
                except OSError:
                    self.persist(previous)
                    self.status = "Pairing interrupted. Show a new QR code to retry."
                    raise
                self.status = ""
                if self.on_paired is not None:
                    self.on_paired(key)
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
                if not self.tokens.get(auth) or (host and host not in self.routes):
                    send(b"N")
                    return
                self.text = text
                self.arrivals.put(None)
                self.status = time.strftime("%H:%M:%S") + "   Text from phone " + auth[:8]
            self.last_route = self.routes.get(host, "")
            send(self.confirmation())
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
            if not self.tokens.get(auth) or (host and host not in self.routes):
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
        self.last_route = self.routes.get(host, "")
        send(self.confirmation())


class Connection(socketserver.BaseRequestHandler):
    def handle(self):
        receiver = self.server.receiver
        self.request.settimeout(20)
        try:
            with receiver.tls.wrap_socket(self.request, server_side=True) as sock:
                with sock.makefile("rb") as stream:
                    receiver.handle(stream, sock.sendall, self.server.server_address[0])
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
        threading.Thread(target=self.serve_forever, args=(0.1,), daemon=True).start()
