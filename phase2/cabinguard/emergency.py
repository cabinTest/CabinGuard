"""Secure emergency communication: eCall-style message from the car to a mock emergency centre (PSAP / SAMU 190).

* TLS 1.3 with mutual authentication: the PSAP only accepts cars holding a certificate from the vehicle CA,
  and the car only talks to a server holding the PSAP certificate (no fake emergency centre).
* Data minimisation: categorical triage only (cause, confidence band, pulse present/absent/unknown);
  the PSAP rejects any message containing raw biometrics, images or identity fields.
* Pseudonymous: the car certificate carries a rotating pseudonym, not the driver's name.
* Failure handling: if the link is down, the message is queued and retried with back-off;
  the CAN status (0x2A0) reports FAILED_RETRYING so the cluster and VMC know.
Certificates are created locally with OpenSSL: python -m cabinguard.emergency --make-certs
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import queue
import socket
import ssl
import subprocess
import threading
import time
from typing import Dict, Optional

from . import config as C

ALLOWED_TRIAGE = {"suspected_etiology", "confidence_band", "detection_path", "pulse_status", "responsive_to_prompts",
                  "seconds_since_first_alert", "suggested_resources", "vehicle_secured"}
FORBIDDEN_WORDS = ("video", "image", "face", "landmark", "ecg_waveform", "rppg", "radar_waveform", "hr_bpm",
                   "heart_rate", "resp_rate", "name", "medical_history", "driver_id")


def cert_paths() -> Dict[str, str]:
    j = lambda n: os.path.join(C.CERT_DIR, n)
    return {"ca": j("ca.crt"), "ca_key": j("ca.key"), "psap_crt": j("psap.crt"), "psap_key": j("psap.key"),
            "car_crt": j("car.crt"), "car_key": j("car.key")}


def make_certs() -> None:
    os.makedirs(C.CERT_DIR, exist_ok=True)
    import shutil
    if shutil.which("openssl") is None:          # e.g. a PC without Git for Windows: same certificates in Python
        return make_certs_python()
    p = cert_paths()
    # use our own minimal OpenSSL config (a system OPENSSL_CONF may point to a missing file)
    cnf = os.path.join(C.CERT_DIR, "openssl.cnf")
    with open(cnf, "w") as fh:
        fh.write("[req]\ndistinguished_name = dn\n[dn]\n")
    env = {**os.environ, "OPENSSL_CONF": cnf}
    run = lambda *a: subprocess.run(["openssl", *a], check=True, capture_output=True, env=env)
    run("ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", p["ca_key"])
    run("req", "-x509", "-new", "-key", p["ca_key"], "-sha256", "-days", "60", "-subj",
        "/CN=CabinGuard Demo Vehicle-PKI Root", "-addext", "basicConstraints=critical,CA:TRUE",
        "-addext", "keyUsage=critical,keyCertSign,cRLSign", "-out", p["ca"])
    ext = os.path.join(C.CERT_DIR, "san.ext")
    leaf = "basicConstraints=CA:FALSE\nkeyUsage=critical,digitalSignature\n"
    for name, cn, extra in (("psap", "psap.samu190.local", leaf + "subjectAltName=IP:127.0.0.1,DNS:localhost\nextendedKeyUsage=serverAuth"),
                            ("car", "veh-pseudonym-7f3a", leaf + "extendedKeyUsage=clientAuth")):
        with open(ext, "w") as fh:
            fh.write(extra + "\n")
        run("ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", p[f"{name}_key"])
        csr = os.path.join(C.CERT_DIR, f"{name}.csr")
        run("req", "-new", "-key", p[f"{name}_key"], "-subj", f"/CN={cn}", "-out", csr)
        run("x509", "-req", "-in", csr, "-CA", p["ca"], "-CAkey", p["ca_key"], "-CAcreateserial", "-days", "30",
            "-sha256", "-extfile", ext, "-out", p[f"{name}_crt"])
        os.remove(csr)
    os.remove(ext)
    print("certificates written to", C.CERT_DIR)


def make_certs_python() -> None:
    """Same PKI as make_certs (P-256 CA, PSAP server cert, pseudonymous car client cert) with the `cryptography`
    package, for computers that have no openssl program."""
    import datetime as _dt
    import ipaddress
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
    p = cert_paths()
    now = _dt.datetime.now(_dt.timezone.utc)

    def save_key(k, path):
        with open(path, "wb") as fh:
            fh.write(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                     serialization.NoEncryption()))

    def save_crt(c, path):
        with open(path, "wb") as fh:
            fh.write(c.public_bytes(serialization.Encoding.PEM))

    name = lambda cn: x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca = (x509.CertificateBuilder().subject_name(name("CabinGuard Demo Vehicle-PKI Root"))
          .issuer_name(name("CabinGuard Demo Vehicle-PKI Root")).public_key(ca_key.public_key())
          .serial_number(x509.random_serial_number()).not_valid_before(now - _dt.timedelta(minutes=5))
          .not_valid_after(now + _dt.timedelta(days=60))
          .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
          .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False, key_encipherment=False,
                                       data_encipherment=False, key_agreement=False, key_cert_sign=True, crl_sign=True,
                                       encipher_only=False, decipher_only=False), critical=True)
          .sign(ca_key, hashes.SHA256()))
    save_key(ca_key, p["ca_key"])
    save_crt(ca, p["ca"])
    for who, cn in (("psap", "psap.samu190.local"), ("car", "veh-pseudonym-7f3a")):
        k = ec.generate_private_key(ec.SECP256R1())
        b = (x509.CertificateBuilder().subject_name(name(cn)).issuer_name(ca.subject).public_key(k.public_key())
             .serial_number(x509.random_serial_number()).not_valid_before(now - _dt.timedelta(minutes=5))
             .not_valid_after(now + _dt.timedelta(days=30))
             .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=False)
             .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=False,
                                          data_encipherment=False, key_agreement=False, key_cert_sign=False,
                                          crl_sign=False, encipher_only=False, decipher_only=False), critical=True))
        if who == "psap":
            b = b.add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
                                                             x509.DNSName("localhost")]), critical=False)
            b = b.add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        else:
            b = b.add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
        save_key(k, p[f"{who}_key"])
        save_crt(b.sign(ca_key, hashes.SHA256()), p[f"{who}_crt"])
    print("certificates written to", C.CERT_DIR, "(Python cryptography)")


def build_msd(triage: Optional[Dict], message_id: int) -> Dict:
    return {
        "msd": {"message_id": message_id % 256, "automatic_activation": True,
                "timestamp_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "vehicle_position": {"lat_deg": 36.8065, "lon_deg": 10.1815, "position_trusted": True},
                "vehicle_direction_deg": 42, "vin": "VF1RFB00000000001", "number_of_occupants": None},
        "optional_triage": triage if triage else "UNAVAILABLE",
    }


def privacy_check(msg: Dict) -> Optional[str]:
    """Returns the reason a message must be refused, or None if it is acceptable."""
    if set(msg) != {"msd", "optional_triage"}:
        return f"unexpected top-level fields {sorted(set(msg) - {'msd', 'optional_triage'})}"
    tri = msg["optional_triage"]
    if isinstance(tri, dict):
        extra = set(tri) - ALLOWED_TRIAGE
        if extra:
            return f"triage contains non-minimal fields {sorted(extra)}"
    text = json.dumps(msg).lower()
    for w in FORBIDDEN_WORDS:
        if f'"{w}' in text:
            return f"forbidden field '{w}'"
    return None


# ------------------------------------------------------------------ PSAP (emergency centre) server
def psap_server(port: int = C.PSAP_PORT) -> None:
    from .can_bus import Telemetry
    p = cert_paths()
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.load_cert_chain(p["psap_crt"], p["psap_key"])
    ctx.load_verify_locations(p["ca"])
    ctx.verify_mode = ssl.CERT_REQUIRED               # mutual authentication
    tele = Telemetry("psap")
    log_path = os.path.join(C.RESULTS_DIR, "psap_received.jsonl")
    os.makedirs(C.RESULTS_DIR, exist_ok=True)
    srv = socket.create_server((C.HOST, port))
    print(f"PSAP (mock SAMU 190) listening on {C.HOST}:{port}, TLS 1.3, client certificates required")
    while True:
        raw_conn, addr = srv.accept()
        try:
            with ctx.wrap_socket(raw_conn, server_side=True) as conn:
                peer = conn.getpeercert()
                cn = dict(x[0] for x in peer["subject"]).get("commonName", "?")
                data = b""
                while not data.endswith(b"\n"):
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    data += chunk
                msg = json.loads(data)
                reason = privacy_check(msg)
                reply = {"ack": reason is None, "reason": reason, "dispatch": "ALS + AED" if reason is None else None}
                conn.sendall((json.dumps(reply) + "\n").encode())
                rec = {"received_utc": dt.datetime.now(dt.timezone.utc).isoformat(), "peer": cn,
                       "tls": conn.version(), "cipher": conn.cipher()[0], "accepted": reason is None,
                       "reason": reason, "message": msg}
                with open(log_path, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(rec) + "\n")
                tele.send("psap", rec)
        except (ssl.SSLError, OSError, ValueError) as e:
            tele.send("psap", {"accepted": False, "reason": f"connection refused: {type(e).__name__}: {e}"})


# ------------------------------------------------------------------ car side (telematics unit)
class EcallClient:
    """Queues emergency messages and delivers them with retries. state follows CAN 0x2A0 ECallState."""

    def __init__(self, on_event=None):
        p = cert_paths()
        self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.ctx.minimum_version = ssl.TLSVersion.TLSv1_3
        self.ctx.load_verify_locations(p["ca"])
        self.ctx.load_cert_chain(p["car_crt"], p["car_key"])
        self.ctx.check_hostname = True
        self.q: "queue.Queue[Dict]" = queue.Queue()
        self.state = 0              # 0 IDLE, 1 TRIGGERED, 2 CONNECTING, 3 MSD_SENT, 5 FAILED_RETRYING
        self.acked = False
        self.attempts = 0
        self.on_event = on_event or (lambda *a: None)
        threading.Thread(target=self._worker, daemon=True).start()

    def send(self, msg: Dict) -> None:
        self.state = 1
        self.q.put(msg)

    def _deliver(self, msg: Dict) -> Dict:
        with socket.create_connection((C.HOST, C.PSAP_PORT), timeout=3) as raw:
            with self.ctx.wrap_socket(raw, server_hostname="localhost") as tls:
                tls.sendall((json.dumps(msg) + "\n").encode())
                data = b""
                while not data.endswith(b"\n"):
                    chunk = tls.recv(4096)
                    if not chunk:
                        break
                    data += chunk
                return {**json.loads(data), "tls": tls.version(), "cipher": tls.cipher()[0]}

    def _worker(self) -> None:
        while True:
            msg = self.q.get()
            delay = 1.0
            while True:
                self.state, self.attempts = 2, self.attempts + 1
                try:
                    reply = self._deliver(msg)
                    self.state, self.acked = 3, bool(reply.get("ack"))
                    self.on_event("ECALL_DELIVERED", reply)
                    break
                except (OSError, ssl.SSLError, ValueError) as e:
                    self.state = 5
                    self.on_event("ECALL_RETRY", {"error": f"{type(e).__name__}: {e}", "next_try_s": delay,
                                                  "fallback": "SMS-MSD queued; hazards + horn continue"})
                    time.sleep(delay)
                    delay = min(8.0, delay * 2)


def main() -> None:
    ap = argparse.ArgumentParser(description="Mock emergency centre (PSAP) and certificate tool")
    ap.add_argument("--make-certs", action="store_true")
    a = ap.parse_args()
    if a.make_certs or not os.path.exists(cert_paths()["psap_crt"]):
        make_certs()
    if not a.make_certs:
        psap_server()


if __name__ == "__main__":
    main()
