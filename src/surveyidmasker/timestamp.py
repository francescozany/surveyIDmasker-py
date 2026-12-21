"""Independent timestamps for reports (RFC 3161).

Only the SHA-256 fingerprint of the report is sent to a public timestamping
service, which returns a signed token saying when it saw that fingerprint. The
report holds the fingerprint of every masked file, so the token covers them
too. The token is added at the end of the report in the same text format the R
package uses, so reports are interchangeable.
"""
import base64
import binascii
import hashlib
import os
import re
import ssl
import urllib.request
import warnings
from functools import wraps
from datetime import datetime, timezone
from functools import lru_cache

# Services tried in order; both sign with certificates that lead to
# authorities in the standard list of trusted roots (certifi). DigiCert answers
# only over http, which is safe here: the reply is signed and checked before it
# is kept.
TSA_SERVICES = {
    "Sectigo": "https://timestamp.sectigo.com",
    "DigiCert": "http://timestamp.digicert.com",
}

# The timestamp is added at the end of the report, between these two lines.
# It covers everything above it.
TS_BEGIN = "----- Timestamp (do not edit) -----"
TS_END = "----- End of timestamp -----"

OID = {
    "sha1": bytes([0x2b, 0x0e, 0x03, 0x02, 0x1a]),
    "sha256": bytes([0x60, 0x86, 0x48, 0x01, 0x65, 0x03, 0x04, 0x02, 0x01]),
    "sha384": bytes([0x60, 0x86, 0x48, 0x01, 0x65, 0x03, 0x04, 0x02, 0x02]),
    "sha512": bytes([0x60, 0x86, 0x48, 0x01, 0x65, 0x03, 0x04, 0x02, 0x03]),
    "message_digest": bytes([0x2a, 0x86, 0x48, 0x86, 0xf7, 0x0d, 0x01, 0x09, 0x04]),
    "time_stamping": bytes([0x06, 0x08, 0x2b, 0x06, 0x01, 0x05, 0x05, 0x07, 0x03, 0x08]),
}


class DamagedTimestamp(ValueError):
    pass


def _quiet(f):
    """Some old root certificates have a serial number that cryptography
    warns about; that is no concern here."""
    @wraps(f)
    def inner(*a, **k):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return f(*a, **k)
    return inner


# --- asking a service ---------------------------------------------------------

def stamp_file(path, services=None):
    """Asks a service for a timestamp of the file at ``path`` and adds it at
    the end of the file. Returns the name of the service, or None when none
    answered."""
    services = TSA_SERVICES if services is None else services
    digest = file_hash(path)
    nonce = bytearray(os.urandom(8))
    nonce[0] = (nonce[0] & 0x7f) | 0x01
    nonce = bytes(nonce)
    for name, url in services.items():
        try:
            resp = request_timestamp(url, ts_request(digest, nonce))
        except Exception:  # noqa: BLE001
            resp = None
        if resp is None:
            continue
        # Kept only if it is a valid timestamp of this very file.
        try:
            check = read_timestamp(resp)
        except Exception:  # noqa: BLE001
            continue
        if check["imprint"] != digest or check["nonce"] != nonce:
            continue
        if not verify_token(check)["valid"]:
            continue
        append_timestamp(path, resp)
        return name
    return None


def request_timestamp(url, request):
    import certifi
    req = urllib.request.Request(url, data=request, method="POST",
                                 headers={"Content-Type": "application/timestamp-query"})
    ctx = ssl.create_default_context(cafile=certifi.where())
    with urllib.request.urlopen(req, timeout=20, context=ctx) as r:
        if r.status != 200:
            return None
        return r.read()


def file_hash(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).digest()


# --- the timestamp at the end of a report -----------------------------------------

def append_timestamp(path, token):
    """Adds the timestamp (base64 text, 64 characters per line) at the end of
    the file, with the same line endings as the file."""
    with open(path, "rb") as f:
        raw = f.read()
    nl = "\r\n" if b"\r\n" in raw else "\n"
    b64 = base64.b64encode(token).decode("ascii")
    lines = [TS_BEGIN] + [b64[i:i + 64] for i in range(0, len(b64), 64)] + [TS_END]
    with open(path, "ab") as f:
        f.write((nl.join(lines) + nl).encode("ascii"))


def split_timestamp(path):
    """Splits a report into the part that was timestamped and the timestamp at
    its end. ``token`` is None when there is no timestamp, ``damaged`` is True
    when the timestamp lines cannot be read, and ``added`` is True when there
    is text after the timestamp (which it does not cover)."""
    with open(path, "rb") as f:
        raw = f.read()
    begin = TS_BEGIN.encode()
    at = [m.start() for m in re.finditer(re.escape(begin), raw)]
    # The block starts a line.
    at = [i for i in at if i == 0 or raw[i - 1] == 0x0a]
    if not at:
        return {"content": raw, "token": None, "damaged": False, "added": False}
    at = at[-1]
    lines = re.split(r"\r?\n", raw[at:].decode("utf-8", "replace"))
    end = lines.index(TS_END) if TS_END in lines else None
    token = None
    if end is not None and end > 1:
        try:
            token = base64.b64decode("".join(lines[1:end]), validate=True)
        except (binascii.Error, ValueError):
            token = None
    added = end is not None and any(s.strip() for s in lines[end + 1:])
    return {"content": raw[:at], "token": token, "damaged": token is None, "added": added}


# --- The request: a small DER structure (RFC 3161, TimeStampReq) -----------------

def ts_request(digest, nonce):
    return der(0x30,
               der(0x02, b"\x01"),
               der(0x30, der(0x30, der(0x06, OID["sha256"]), b"\x05\x00"), der(0x04, digest)),
               der(0x02, nonce),
               der(0x01, b"\xff"))   # ask for the service's certificates


def der(tag, *parts):
    value = b"".join(parts)
    n = len(value)
    if n < 128:
        length = bytes([n])
    else:
        b = n.to_bytes(4, "big").lstrip(b"\x00")
        length = bytes([0x80 + len(b)]) + b
    return bytes([tag]) + length + value


# --- Reading DER -------------------------------------------------------------------

def der_read(x, i=0):
    """The element starting at position i of x: its tag, the whole element
    (tlv), its content (value) and where the next element starts."""
    if i + 1 >= len(x):
        raise DamagedTimestamp("damaged timestamp file")
    tag = x[i]
    n = x[i + 1]
    h = 2
    if n >= 128:
        k = n - 128
        if i + 1 + k >= len(x):
            raise DamagedTimestamp("damaged timestamp file")
        n = int.from_bytes(x[i + 2:i + 2 + k], "big")
        h = 2 + k
    end = i + h + n
    if end > len(x):
        raise DamagedTimestamp("damaged timestamp file")
    return {"tag": tag, "tlv": x[i:end], "value": x[i + h:end], "next_at": end}


def der_items(x):
    out, i = [], 0
    while i < len(x):
        e = der_read(x, i)
        out.append(e)
        i = e["next_at"]
    return out


def hash_of(oid):
    """The hash function named by an algorithm identifier (digest or signature
    algorithm). None when the identifier names no hash (e.g. rsaEncryption)."""
    from cryptography.hazmat.primitives import hashes
    return {
        "2b0e03021a": hashes.SHA1, "2a864886f70d010105": hashes.SHA1,
        "608648016503040201": hashes.SHA256, "2a864886f70d01010b": hashes.SHA256,
        "2a8648ce3d040302": hashes.SHA256,
        "608648016503040202": hashes.SHA384, "2a864886f70d01010c": hashes.SHA384,
        "2a8648ce3d040303": hashes.SHA384,
        "608648016503040203": hashes.SHA512, "2a864886f70d01010d": hashes.SHA512,
        "2a8648ce3d040304": hashes.SHA512,
    }.get(oid.hex())


def _digest(algorithm, data):
    from cryptography.hazmat.primitives import hashes
    h = hashes.Hash(algorithm())
    h.update(data)
    return h.finalize()


def read_timestamp(resp):
    """The parts of a timestamp file (TimeStampResp) needed to check it."""
    top = der_items(der_read(resp)["value"])
    status = int.from_bytes(der_items(top[0]["value"])[0]["value"], "big")
    if status not in (0, 1) or len(top) < 2:
        raise DamagedTimestamp("the service refused the timestamp")
    content_info = der_items(top[1]["value"])
    signed = der_items(der_read(content_info[1]["value"])["value"])
    encap = der_items(signed[2]["value"])
    tst_der = der_read(encap[1]["value"])["value"]   # the TSTInfo, as signed
    tst = der_items(der_read(tst_der)["value"])
    imprint = der_items(tst[2]["value"])
    gen_at = next(i for i, e in enumerate(tst) if e["tag"] == 0x18)
    nonce = [e for e in tst[gen_at + 1:] if e["tag"] == 0x02]
    certs = [e for e in signed if e["tag"] == 0xa0]
    certs = [c["tlv"] for c in der_items(certs[0]["value"])] if certs else []
    signer = der_items(der_items(signed[-1]["value"])[0]["value"])
    tags = [e["tag"] for e in signer]
    a = tags.index(0xa0)
    attrs = signer[a]
    return {
        "imprint": imprint[1]["value"],
        "time": der_time(tst[gen_at]["value"]),
        "nonce": nonce[0]["value"] if nonce else None,
        "tst": tst_der,
        "certs": certs,
        "digest_alg": der_items(signer[2]["value"])[0]["value"],
        "sig_alg": der_items(signer[a + 1]["value"])[0]["value"],
        "signature": signer[tags.index(0x04)]["value"],
        "attrs": b"\x31" + attrs["tlv"][1:],   # signed as a SET
        "message_digest": _attr_value(attrs["value"], OID["message_digest"]),
    }


def _attr_value(attrs, oid):
    for a in der_items(attrs):
        parts = der_items(a["value"])
        if parts[0]["value"] == oid:
            return der_read(parts[1]["value"])["value"]
    return None


def der_time(x):
    """UTCTime or GeneralizedTime as an aware datetime (UTC)."""
    s = x.decode("ascii")
    if len(re.sub(r"[.Z].*$", "", s)) == 12:
        s = ("20" if int(s[:2]) < 50 else "19") + s
    return datetime.strptime(s[:14], "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)


# --- Checking a timestamp ---------------------------------------------------------------

@_quiet
def _verify_signature(cert_der, signature, data, algorithm):
    from cryptography import x509
    from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
    try:
        key = x509.load_der_x509_certificate(cert_der).public_key()
        if isinstance(key, rsa.RSAPublicKey):
            key.verify(signature, data, padding.PKCS1v15(), algorithm())
        elif isinstance(key, ec.EllipticCurvePublicKey):
            key.verify(signature, data, ec.ECDSA(algorithm()))
        else:
            return False
        return True
    except Exception:  # noqa: BLE001
        return False


def verify_token(ts):
    """Whether the token is signed by a timestamping service whose certificate
    leads to a trusted authority, with every certificate valid at the time of
    the stamp."""
    def fail(why):
        return {"valid": False, "why": why, "service": None}

    algorithm = hash_of(ts["digest_alg"])
    if algorithm is None:
        return fail("unknown hash algorithm")
    if ts["message_digest"] != _digest(algorithm, ts["tst"]):
        return fail("the signed content does not match")
    sig_hash = hash_of(ts["sig_alg"]) or algorithm
    signer = None
    for cert in ts["certs"]:
        if _verify_signature(cert, ts["signature"], ts["attrs"], sig_hash):
            signer = cert
            break
    if signer is None:
        return fail("the signature is not valid")
    if OID["time_stamping"] not in signer:
        return fail("the certificate is not one for timestamps")
    chain = trust_chain(signer, ts["certs"], ts["time"])
    if chain is not True:
        return fail(chain)
    return {"valid": True, "why": None, "service": cert_name(signer)}


def cert_parts(der_bytes):
    """The parts of a certificate needed to follow the chain."""
    top = der_items(der_read(der_bytes)["value"])
    tbs = der_items(top[0]["value"])
    if tbs[0]["tag"] == 0xa0:
        tbs = tbs[1:]
    validity = der_items(tbs[3]["value"])
    return {"tbs": top[0]["tlv"],
            "sig_alg": der_items(top[1]["value"])[0]["value"],
            "signature": top[2]["value"][1:],
            "issuer": tbs[2]["tlv"],
            "subject": tbs[4]["tlv"],
            "from": der_time(validity[0]["value"]),
            "to": der_time(validity[1]["value"])}


@lru_cache(maxsize=1)
@_quiet
def _roots():
    """The trusted root certificates (DER), from the standard bundle."""
    import certifi
    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import Encoding
    with open(certifi.where(), "rb") as f:
        pem = f.read()
    out = []
    for block in re.findall(rb"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----", pem, re.S):
        try:
            out.append(x509.load_pem_x509_certificate(block).public_bytes(Encoding.DER))
        except ValueError:
            continue
    return out


@_quiet
def key_id(der_bytes):
    """A certificate's subject and public key, which identify an authority even
    when the same authority is certified by another one (cross-signing)."""
    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    spki = x509.load_der_x509_certificate(der_bytes).public_key().public_bytes(
        Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    return cert_parts(der_bytes)["subject"].hex() + hashlib.sha256(spki).hexdigest()


def trust_chain(signer, certs, at):
    """True, or why the chain from the signing certificate to a trusted
    authority fails. Certificates are checked at the time of the stamp, so a
    timestamp stays valid after the service's certificate expires."""
    roots = _roots()
    pool = list(certs) + roots
    root_keys = {key_id(r) for r in roots}
    cur = signer
    for _ in range(8):
        if key_id(cur) in root_keys:
            return True
        p = cert_parts(cur)
        if p["issuer"] == p["subject"]:
            return "the certificate does not lead to a trusted authority"
        if at < p["from"] or at > p["to"]:
            return "a certificate was not valid at the time of the stamp"
        algorithm = hash_of(p["sig_alg"])
        if algorithm is None:
            return "unknown signature algorithm"
        issuer = None
        for cand in pool:
            if cert_parts(cand)["subject"] != p["issuer"]:
                continue
            if _verify_signature(cand, p["signature"], p["tbs"], algorithm):
                issuer = cand
                break
        if issuer is None:
            return "the certificate does not lead to a trusted authority"
        cur = issuer
    return "the certificate chain is too long"


@_quiet
def cert_name(der_bytes):
    from cryptography import x509
    from cryptography.x509.oid import NameOID
    subject = x509.load_der_x509_certificate(der_bytes).subject
    cn = subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    return cn[0].value if cn else subject.rfc4514_string()


def report_timestamp(report):
    """The state of the timestamp of a report: "valid", "changed" (the report
    was edited after the stamp), "invalid", "missing" or "none"."""
    parts = split_timestamp(report)
    damaged = {"status": "invalid", "why": "the timestamp at the end of the report is damaged"}
    if parts["damaged"]:
        return damaged
    if parts["token"] is None:
        with open(report, encoding="utf-8", errors="replace") as f:
            requested = any(re.match(r"Timestamp: +at the end", ln) for ln in f.read().splitlines())
        return {"status": "missing" if requested else "none"}
    try:
        ts = read_timestamp(parts["token"])
    except Exception:  # noqa: BLE001
        return damaged
    try:
        v = verify_token(ts)
    except Exception:  # noqa: BLE001
        v = {"valid": False, "why": damaged["why"]}
    if not v["valid"]:
        return {"status": "invalid", "why": v["why"]}
    same = ts["imprint"] == hashlib.sha256(parts["content"]).digest() and not parts["added"]
    return {"status": "valid" if same else "changed", "time": ts["time"], "service": v["service"]}
