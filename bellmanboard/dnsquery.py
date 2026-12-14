"""A small DNS client (UDP, falls back to TCP on truncation), standard
library only -- the Python library has no MX / TXT lookup, and the mail
page must show the domain's real records (owner, 13.12).

query(name, "MX") -> Answer(rcode, records) where records are plain
values: MX "10 mail.example.com", TXT the joined strings, A the address,
PTR / CNAME / NS the name.  rcode: "ok", "nxdomain", "error", "timeout".
"""
import random
import socket
import struct
from collections import namedtuple

TYPES = {"A": 1, "NS": 2, "CNAME": 5, "PTR": 12, "MX": 15, "TXT": 16,
         "AAAA": 28}
_NAMES = {v: k for k, v in TYPES.items()}
Answer = namedtuple("Answer", "rcode records")
DEFAULT_SERVERS = ("1.1.1.1", "8.8.8.8")


def system_servers():
    out = []
    try:
        with open("/etc/resolv.conf", encoding="utf-8") as fh:
            for line in fh:
                parts = line.split()
                if len(parts) >= 2 and parts[0] == "nameserver":
                    out.append(parts[1])
    except OSError:
        pass
    # the local stub (127.0.0.53) may hide a fresh change behind its
    # cache; the public resolvers come first, the system's as a fallback
    return list(DEFAULT_SERVERS) + [s for s in out if s not in
                                    DEFAULT_SERVERS]


def _encode_name(name):
    out = b""
    for label in name.rstrip(".").split("."):
        raw = label.encode("idna")
        if not 0 < len(raw) < 64:
            raise ValueError("bad name: %r" % name)
        out += bytes([len(raw)]) + raw
    return out + b"\x00"


def _read_name(msg, pos, depth=0):
    labels = []
    while True:
        if depth > 20 or pos >= len(msg):
            raise ValueError("bad DNS answer")
        n = msg[pos]
        if n & 0xC0 == 0xC0:
            ptr = struct.unpack("!H", msg[pos:pos + 2])[0] & 0x3FFF
            name, _p = _read_name(msg, ptr, depth + 1)
            labels.append(name)
            return ".".join(x for x in labels if x), pos + 2
        pos += 1
        if n == 0:
            return ".".join(labels), pos
        labels.append(msg[pos:pos + n].decode("ascii", "replace"))
        pos += n


def _parse(msg, qid, qtype):
    if len(msg) < 12:
        raise ValueError("short answer")
    rid, flags, qd, an, _ns, _ar = struct.unpack("!6H", msg[:12])
    if rid != qid:
        raise ValueError("answer for another question")
    rcode = flags & 0xF
    truncated = bool(flags & 0x0200)
    pos = 12
    for _ in range(qd):
        _n, pos = _read_name(msg, pos)
        pos += 4
    records = []
    for _ in range(an):
        _n, pos = _read_name(msg, pos)
        rtype, _cls, _ttl, rdlen = struct.unpack("!HHIH", msg[pos:pos + 10])
        pos += 10
        rdata = msg[pos:pos + rdlen]
        start = pos
        pos += rdlen
        if rtype != qtype:
            continue                      # e.g. the CNAME before an A
        if rtype == 1 and rdlen == 4:
            records.append(socket.inet_ntoa(rdata))
        elif rtype == 28 and rdlen == 16:
            records.append(socket.inet_ntop(socket.AF_INET6, rdata))
        elif rtype == 15:
            pref = struct.unpack("!H", rdata[:2])[0]
            host, _p = _read_name(msg, start + 2)
            records.append("%d %s" % (pref, host.lower()))
        elif rtype == 16:
            parts, i = [], 0
            while i < len(rdata):
                n = rdata[i]
                parts.append(rdata[i + 1:i + 1 + n].decode("utf-8",
                                                           "replace"))
                i += 1 + n
            records.append("".join(parts))
        elif rtype in (2, 5, 12):
            host, _p = _read_name(msg, start)
            records.append(host.lower())
    return rcode, truncated, records


def query(name, rtype="A", servers=None, timeout=3.0):
    qtype = TYPES[rtype]
    qid = random.randint(0, 0xFFFF)
    packet = struct.pack("!6H", qid, 0x0100, 1, 0, 0, 0) + \
        _encode_name(name) + struct.pack("!HH", qtype, 1)
    last = "timeout"
    for server in servers or system_servers():
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.settimeout(timeout)
                s.sendto(packet, (server, 53))
                msg = s.recv(4096)
            rcode, truncated, records = _parse(msg, qid, qtype)
            if truncated:
                with socket.create_connection((server, 53),
                                              timeout=timeout) as t:
                    t.sendall(struct.pack("!H", len(packet)) + packet)
                    size = struct.unpack("!H", _recv(t, 2))[0]
                    rcode, _t, records = _parse(_recv(t, size), qid, qtype)
        except (OSError, ValueError, struct.error) as exc:
            last = "timeout" if isinstance(exc, socket.timeout) else "error"
            continue
        if rcode == 0:
            return Answer("ok", records)
        if rcode == 3:
            return Answer("nxdomain", [])
        last = "error"
    return Answer(last, [])


def _recv(sock, n):
    data = b""
    while len(data) < n:
        chunk = sock.recv(n - len(data))
        if not chunk:
            raise OSError("closed")
        data += chunk
    return data


def ptr_name(ip):
    return ".".join(reversed(ip.split("."))) + ".in-addr.arpa"
