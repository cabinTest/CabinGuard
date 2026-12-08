"""AES-128 and AES-CMAC (RFC 4493) in plain Python, used to sign the VMC chassis command (CAN 0x1A0).

Plain Python so the prototype needs no extra package; the ESP32 firmware uses mbedTLS for the same
algorithm. Checked against the RFC 4493 test vectors in tests/test_crypto.py.
"""
from __future__ import annotations


def _xtime(a: int) -> int:
    a <<= 1
    return (a ^ 0x11B) & 0xFF if a & 0x100 else a


def _mul(a: int, b: int) -> int:
    r = 0
    while b:
        if b & 1:
            r ^= a
        a = _xtime(a)
        b >>= 1
    return r


def _build_sbox():
    inv = [0] * 256
    for x in range(1, 256):
        for y in range(1, 256):
            if _mul(x, y) == 1:
                inv[x] = y
                break
    sbox = []
    for x in range(256):
        b = inv[x]
        s = b
        for i in range(1, 5):
            s ^= ((b << i) | (b >> (8 - i))) & 0xFF
        sbox.append(s ^ 0x63)
    return sbox


SBOX = _build_sbox()
RCON = [0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36]
MUL2 = [_mul(x, 2) for x in range(256)]
MUL3 = [_mul(x, 3) for x in range(256)]


class AES128:
    def __init__(self, key: bytes):
        if len(key) != 16:
            raise ValueError("AES-128 needs a 16-byte key")
        w = [list(key[i:i + 4]) for i in range(0, 16, 4)]
        for i in range(4, 44):
            t = list(w[i - 1])
            if i % 4 == 0:
                t = t[1:] + t[:1]
                t = [SBOX[b] for b in t]
                t[0] ^= RCON[i // 4 - 1]
            w.append([a ^ b for a, b in zip(w[i - 4], t)])
        self.round_keys = [sum(w[4 * r:4 * r + 4], []) for r in range(11)]

    def encrypt_block(self, block: bytes) -> bytes:
        s = [b ^ k for b, k in zip(block, self.round_keys[0])]
        for rnd in range(1, 11):
            s = [SBOX[b] for b in s]
            # state is column-major: index = 4*col + row
            s = [s[(4 * ((c + r) % 4)) + r] for c in range(4) for r in range(4)]
            if rnd != 10:
                out = []
                for c in range(4):
                    a0, a1, a2, a3 = s[4 * c:4 * c + 4]
                    out += [MUL2[a0] ^ MUL3[a1] ^ a2 ^ a3,
                            a0 ^ MUL2[a1] ^ MUL3[a2] ^ a3,
                            a0 ^ a1 ^ MUL2[a2] ^ MUL3[a3],
                            MUL3[a0] ^ a1 ^ a2 ^ MUL2[a3]]
                s = out
            s = [b ^ k for b, k in zip(s, self.round_keys[rnd])]
        return bytes(s)


def _shift_left(b: bytes) -> bytes:
    v = (int.from_bytes(b, "big") << 1) & ((1 << 128) - 1)
    return v.to_bytes(16, "big")


class CMAC:
    def __init__(self, key: bytes):
        self.aes = AES128(key)
        l_ = self.aes.encrypt_block(bytes(16))
        k1 = _shift_left(l_)
        if l_[0] & 0x80:
            k1 = k1[:-1] + bytes([k1[-1] ^ 0x87])
        k2 = _shift_left(k1)
        if k1[0] & 0x80:
            k2 = k2[:-1] + bytes([k2[-1] ^ 0x87])
        self.k1, self.k2 = k1, k2

    def tag(self, msg: bytes) -> bytes:
        n = max(1, (len(msg) + 15) // 16)
        complete = len(msg) > 0 and len(msg) % 16 == 0
        last = msg[16 * (n - 1):]
        if complete:
            last = bytes(a ^ b for a, b in zip(last, self.k1))
        else:
            padded = last + b"\x80" + bytes(15 - len(last))
            last = bytes(a ^ b for a, b in zip(padded, self.k2))
        x = bytes(16)
        for i in range(n - 1):
            blk = msg[16 * i:16 * i + 16]
            x = self.aes.encrypt_block(bytes(a ^ b for a, b in zip(x, blk)))
        return self.aes.encrypt_block(bytes(a ^ b for a, b in zip(x, last)))
