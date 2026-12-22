"""Home-network listener (ADR-042): HTTPS on port 18424 so phones and other people's apps can reach this PC.

Off until the user turns it on (or pairs a phone). It serves the same app as 127.0.0.1:18421, but `guard.py`
lets callers from the network in only with a key. Phone browsers allow the microphone on HTTPS only, so PIP makes
its own small certificate authority, limited by name constraints to private addresses and `.local` names (a leaked
CA can't vouch for any web site), and a server certificate for this PC's current addresses. The phone trusts the
CA once (`/phone/pip-ca.crt`)."""
from __future__ import annotations

import datetime as dt
import ipaddress
import logging
import socket
import threading
from pathlib import Path
from typing import Any

log = logging.getLogger("pip.lan")
LAN_PORT = 18424
PRIVATE_NETS = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "169.254.0.0/16"]


def lan_addresses() -> list[str]:
    """This PC's IPv4 addresses on private networks (Wi-Fi, Ethernet, Tailscale), primary first."""
    found: list[str] = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))  # no packet is sent: this only picks the outgoing interface
            found.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        found += socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        pass
    nets = [ipaddress.ip_network(n) for n in PRIVATE_NETS]
    out: list[str] = []
    for a in found:
        ip = ipaddress.ip_address(a)
        if any(ip in n for n in nets) and a not in out:
            out.append(a)
    return out


def hostname() -> str:
    return socket.gethostname().lower()


class LocalCA:
    def __init__(self, folder: Path) -> None:
        self.dir = folder
        self.ca_crt, self.ca_key = folder / "pip-ca.crt", folder / "pip-ca.key"
        self.crt, self.key = folder / "pip-lan.crt", folder / "pip-lan.key"

    def ensure(self, addrs: list[str]) -> tuple[Path, Path]:
        """The CA (made once, 10 years) and a server certificate covering `addrs` (re-made when they change)."""
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

        self.dir.mkdir(parents=True, exist_ok=True)
        now = dt.datetime.now(dt.UTC)
        pem = serialization.Encoding.PEM
        if self.ca_crt.exists() and self.ca_key.exists():
            ca_key: Any = serialization.load_pem_private_key(self.ca_key.read_bytes(), None)
            ca = x509.load_pem_x509_certificate(self.ca_crt.read_bytes())
        else:
            ca_key = ec.generate_private_key(ec.SECP256R1())
            name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"Pipsphere on {hostname()[:30]} (this computer only)")])
            permitted: list[x509.GeneralName] = [x509.IPAddress(ipaddress.ip_network(n)) for n in PRIVATE_NETS]
            permitted += [x509.DNSName("local"), x509.DNSName(hostname())]
            ca = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(ca_key.public_key())
                  .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(days=1))
                  .not_valid_after(now + dt.timedelta(days=3650))
                  .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
                  .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True,
                                               content_commitment=False, key_encipherment=False, data_encipherment=False,
                                               key_agreement=False, encipher_only=False, decipher_only=False), critical=True)
                  .add_extension(x509.NameConstraints(permitted_subtrees=permitted, excluded_subtrees=None), critical=True)
                  .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
                  .sign(ca_key, hashes.SHA256()))
            self.ca_key.write_bytes(ca_key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
            self.ca_crt.write_bytes(ca.public_bytes(pem))
        names = [hostname(), f"{hostname()}.local"]
        if self.crt.exists() and self.key.exists():
            cur = x509.load_pem_x509_certificate(self.crt.read_bytes())
            san = cur.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            have = {str(i) for i in san.get_values_for_type(x509.IPAddress)}
            if set(addrs) <= have and cur.not_valid_after_utc > now + dt.timedelta(days=30):
                return self.crt, self.key
        key = ec.generate_private_key(ec.SECP256R1())
        alt: list[x509.GeneralName] = [x509.DNSName(n) for n in names]
        alt += [x509.IPAddress(ipaddress.ip_address(a)) for a in addrs]
        crt = (x509.CertificateBuilder()
               .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, names[1][:64])]))  # a label; the SANs count
               .issuer_name(ca.subject).public_key(key.public_key()).serial_number(x509.random_serial_number())
               .not_valid_before(now - dt.timedelta(days=1)).not_valid_after(now + dt.timedelta(days=397))
               .add_extension(x509.SubjectAlternativeName(alt), critical=False)
               .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
               .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
               .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
               .sign(ca_key, hashes.SHA256()))
        self.key.write_bytes(key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        self.crt.write_bytes(crt.public_bytes(pem) + ca.public_bytes(pem))  # full chain
        return self.crt, self.key


class LanServer:
    """The second uvicorn server, started and stopped from Settings at run time."""

    def __init__(self, data_dir: Path, port: int = LAN_PORT) -> None:
        self.ca = LocalCA(data_dir / "certs")
        self.port = port
        self.app: Any = None
        self._server: Any = None
        self._thread: threading.Thread | None = None
        self.error = ""

    @property
    def running(self) -> bool:
        return bool(self._server and self._server.started and self._thread and self._thread.is_alive())

    def start(self) -> bool:
        if self.running or self.app is None:
            return self.running
        import uvicorn

        addrs = lan_addresses()
        crt, key = self.ca.ensure(addrs)
        cfg = uvicorn.Config(self.app, host="0.0.0.0", port=self.port, log_config=None, ssl_certfile=str(crt),
                             ssl_keyfile=str(key), proxy_headers=False, lifespan="off", ws_max_size=1 << 20)
        self._server = uvicorn.Server(cfg)
        self.error = ""

        def run() -> None:
            try:
                self._server.run()
            except (OSError, SystemExit) as e:
                self.error = f"Port {self.port} is busy" if isinstance(e, SystemExit) else str(e)
                log.warning("home-network listener stopped: %s", self.error)

        self._thread = threading.Thread(target=run, name="pip-lan", daemon=True)
        self._thread.start()
        log.info("home-network listener on https://%s:%d", addrs[0] if addrs else "0.0.0.0", self.port)
        return True

    def stop(self) -> None:
        if self._server:
            self._server.should_exit = True
        if self._thread:
            self._thread.join(timeout=5)
        self._server = self._thread = None

    def status(self) -> dict[str, Any]:
        addrs = lan_addresses()
        return {"enabled": self.running, "port": self.port, "addresses": addrs, "hostname": f"{hostname()}.local",
                "urls": [f"https://{a}:{self.port}" for a in addrs], "error": self.error}
