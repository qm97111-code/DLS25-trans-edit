"""p19 · Đọc debug.keystore (PKCS12: PBES2 + PBKDF2 + AES-CBC) và ký RSA, thuần Python.

    key = load_keystore(data, b'android')
    key.cert_der, key.spki_der, key.sign(msg)   # RSASSA-PKCS1-v1_5 / SHA-256
Chỉ dùng hashlib của thư viện chuẩn. Không cần Java/keytool/cryptography.
"""
import hashlib

OID_DATA = '1.2.840.113549.1.7.1'
OID_ENCRYPTED = '1.2.840.113549.1.7.6'
OID_KEY_BAG = '1.2.840.113549.1.12.10.1.1'
OID_SHROUDED = '1.2.840.113549.1.12.10.1.2'
OID_CERT_BAG = '1.2.840.113549.1.12.10.1.3'
OID_PBES2 = '1.2.840.113549.1.5.13'
OID_PBKDF2 = '1.2.840.113549.1.5.12'
OID_PRF = {'1.2.840.113549.2.7': 'sha1', '1.2.840.113549.2.9': 'sha256',
           '1.2.840.113549.2.10': 'sha384', '1.2.840.113549.2.11': 'sha512'}
OID_AES_CBC = {'2.16.840.1.101.3.4.1.2': 16, '2.16.840.1.101.3.4.1.22': 24, '2.16.840.1.101.3.4.1.42': 32}
SHA256_PREFIX = bytes.fromhex('3031300d060960864801650304020105000420')


# ---------------------------------------------------------------- DER
def der_read(buf, pos=0):
    """Trả (tag, nội dung, vị trí sau, vị trí bắt đầu TLV)."""
    start = pos
    if pos + 2 > len(buf):
        raise ValueError('DER bị cắt cụt.')
    tag, n = buf[pos], buf[pos + 1]
    pos += 2
    if n & 0x80:
        k = n & 0x7F
        if not 1 <= k <= 4 or pos + k > len(buf):
            raise ValueError('Độ dài DER không hợp lệ.')
        n = int.from_bytes(buf[pos:pos + k], 'big')
        pos += k
    if pos + n > len(buf):
        raise ValueError('DER bị cắt cụt.')
    return tag, bytes(buf[pos:pos + n]), pos + n, start


def der_items(buf):
    out, pos = [], 0
    while pos < len(buf):
        tag, body, pos, start = der_read(buf, pos)
        out.append((tag, body, bytes(buf[start:pos])))
    return out


def der_len(n):
    if n < 128:
        return bytes([n])
    b = n.to_bytes((n.bit_length() + 7) // 8, 'big')
    return bytes([0x80 | len(b)]) + b


def der_tlv(tag, body):
    return bytes([tag]) + der_len(len(body)) + body


def der_uint(v):
    b = v.to_bytes((v.bit_length() + 7) // 8 or 1, 'big')
    return der_tlv(2, (b'\0' if b[0] & 0x80 else b'') + b)


def _oid(body):
    arcs = [body[0] // 40, body[0] % 40]
    v = 0
    for b in body[1:]:
        v = (v << 7) | (b & 0x7F)
        if not b & 0x80:
            arcs.append(v)
            v = 0
    return '.'.join(map(str, arcs))


def _int(body):
    return int.from_bytes(body, 'big', signed=True)


def _expect(item, tag):
    if item[0] != tag:
        raise ValueError('Cấu trúc keystore không đúng định dạng.')
    return item[1]


# ---------------------------------------------------------------- AES (giải mã)
def _xt(a):
    return ((a << 1) ^ 0x1B) & 0xFF if a & 0x80 else a << 1


def _mul(a, b):
    r = 0
    while b:
        if b & 1:
            r ^= a
        a, b = _xt(a), b >> 1
    return r


def _build_sbox():
    sbox = []
    for i in range(256):
        x = 1
        for _ in range(254 if i else 0):  # i^254 = nghịch đảo trong GF(2^8); 0 -> 0
            x = _mul(x, i)
        if not i:
            x = 0
        r = x
        for s in (1, 2, 3, 4):
            r ^= ((x << s) | (x >> (8 - s))) & 0xFF
        sbox.append(r ^ 0x63)
    inv = [0] * 256
    for i, s in enumerate(sbox):
        inv[s] = i
    return sbox, inv


_SBOX, _INV = _build_sbox()
_M9, _M11, _M13, _M14 = ([_mul(i, m) for i in range(256)] for m in (9, 11, 13, 14))


def _expand(key):
    nk = len(key) // 4
    rounds = nk + 6
    w = [list(key[4 * i:4 * i + 4]) for i in range(nk)]
    rcon = 1
    for i in range(nk, 4 * (rounds + 1)):
        t = list(w[i - 1])
        if i % nk == 0:
            t = [_SBOX[b] for b in t[1:] + t[:1]]
            t[0] ^= rcon
            rcon = _xt(rcon)
        elif nk > 6 and i % nk == 4:
            t = [_SBOX[b] for b in t]
        w.append([a ^ b for a, b in zip(w[i - nk], t)])
    return [sum(w[4 * r:4 * r + 4], []) for r in range(rounds + 1)], rounds


def _decrypt_block(block, rk, rounds):
    s = [a ^ b for a, b in zip(block, rk[rounds])]
    for r in range(rounds - 1, -1, -1):
        s = [s[0], s[13], s[10], s[7], s[4], s[1], s[14], s[11], s[8], s[5], s[2], s[15], s[12], s[9], s[6], s[3]]
        s = [_INV[b] ^ k for b, k in zip(s, rk[r])]
        if r:
            t = []
            for c in range(0, 16, 4):
                a0, a1, a2, a3 = s[c:c + 4]
                t += [_M14[a0] ^ _M11[a1] ^ _M13[a2] ^ _M9[a3], _M9[a0] ^ _M14[a1] ^ _M11[a2] ^ _M13[a3],
                      _M13[a0] ^ _M9[a1] ^ _M14[a2] ^ _M11[a3], _M11[a0] ^ _M13[a1] ^ _M9[a2] ^ _M14[a3]]
            s = t
    return bytes(s)


def aes_cbc_decrypt(key, iv, data):
    if len(key) not in (16, 24, 32) or len(iv) != 16 or not data or len(data) % 16:
        raise ValueError('Tham số AES không hợp lệ.')
    rk, rounds = _expand(key)
    out, prev = bytearray(), iv
    for i in range(0, len(data), 16):
        blk = data[i:i + 16]
        out += bytes(a ^ b for a, b in zip(_decrypt_block(blk, rk, rounds), prev))
        prev = blk
    pad = out[-1]
    if not 1 <= pad <= 16 or out[-pad:] != bytes([pad]) * pad:
        raise ValueError('Mật khẩu keystore sai hoặc dữ liệu hỏng.')
    return bytes(out[:-pad])


# ---------------------------------------------------------------- PBES2
def pbes2_decrypt(alg_body, data, password):
    """alg_body: nội dung SEQUENCE AlgorithmIdentifier (OID + params)."""
    items = der_items(alg_body)
    if _oid(_expect(items[0], 6)) != OID_PBES2:
        raise ValueError('Chỉ hỗ trợ keystore PKCS12 dùng PBES2 (AES + PBKDF2).')
    kdf, enc = der_items(_expect(items[1], 0x30))
    kdf_items = der_items(_expect(kdf, 0x30))
    if _oid(_expect(kdf_items[0], 6)) != OID_PBKDF2:
        raise ValueError('KDF của keystore không được hỗ trợ.')
    params = der_items(_expect(kdf_items[1], 0x30))
    salt, iters = _expect(params[0], 4), _int(_expect(params[1], 2))
    prf, key_len = 'sha1', None
    for tag, body, _ in params[2:]:
        if tag == 2:
            key_len = _int(body)
        elif tag == 0x30:
            prf = OID_PRF.get(_oid(_expect(der_items(body)[0], 6)))
            if not prf:
                raise ValueError('PRF của keystore không được hỗ trợ.')
    enc_items = der_items(_expect(enc, 0x30))
    size = OID_AES_CBC.get(_oid(_expect(enc_items[0], 6)))
    if not size:
        raise ValueError('Thuật toán mã hóa keystore không được hỗ trợ.')
    key = hashlib.pbkdf2_hmac(prf, password, salt, iters, key_len or size)
    return aes_cbc_decrypt(key, _expect(enc_items[1], 4), data)


# ---------------------------------------------------------------- RSA
class RsaKey:
    def __init__(self, n, e, d, p, q, dp, dq, qi, cert_der):
        self.n, self.e, self.d, self.p, self.q, self.dp, self.dq, self.qi = n, e, d, p, q, dp, dq, qi
        self.cert_der = cert_der
        rsa_pub = der_tlv(0x30, der_uint(n) + der_uint(e))
        self.spki_der = der_tlv(0x30, bytes.fromhex('300d06092a864886f70d0101010500') + der_tlv(3, b'\0' + rsa_pub))

    @property
    def size(self):
        return (self.n.bit_length() + 7) // 8

    def _em(self, message):
        t = SHA256_PREFIX + hashlib.sha256(message).digest()
        return b'\x00\x01' + b'\xff' * (self.size - len(t) - 3) + b'\x00' + t

    def sign(self, message):
        """RSASSA-PKCS1-v1_5 SHA-256 (APK scheme algorithm id 0x0103)."""
        m = int.from_bytes(self._em(message), 'big')
        s1, s2 = pow(m % self.p, self.dp, self.p), pow(m % self.q, self.dq, self.q)
        s = s2 + self.q * ((self.qi * (s1 - s2)) % self.p)
        if pow(s, self.e, self.n) != m:
            raise ValueError('Chữ ký RSA không tự kiểm chứng được.')
        return s.to_bytes(self.size, 'big')

    def verify(self, message, signature):
        em = pow(int.from_bytes(signature, 'big'), self.e, self.n).to_bytes(self.size, 'big')
        return em == self._em(message)


def _parse_pkcs8_rsa(der):
    seq = der_items(_expect(der_items(der)[0], 0x30))
    if _oid(_expect(der_items(_expect(seq[1], 0x30))[0], 6)) != '1.2.840.113549.1.1.1':
        raise ValueError('Chỉ hỗ trợ khóa riêng RSA.')
    rsa = der_items(_expect(der_items(_expect(seq[2], 4))[0], 0x30))
    return [_int(b) for _, b, _ in rsa[1:9]]


# ---------------------------------------------------------------- PKCS12
def _safe_bags(content):
    for _, bag, _ in der_items(_expect(der_items(content)[0], 0x30)):
        items = der_items(bag)
        yield _oid(_expect(items[0], 6)), _expect(items[1], 0xA0)


def load_keystore(data, password=b'android'):
    """Đọc PKCS12 → RsaKey (khóa riêng đầu tiên + chứng chỉ đầu tiên)."""
    if isinstance(password, str):
        password = password.encode()
    pfx = der_items(_expect(der_items(data)[0], 0x30))
    auth = der_items(_expect(pfx[1], 0x30))
    if _oid(_expect(auth[0], 6)) != OID_DATA:
        raise ValueError('Keystore PKCS12 không hợp lệ.')
    outer = _expect(der_items(_expect(auth[1], 0xA0))[0], 4)
    key_params = cert_der = None
    for _, ci_body, _ in der_items(_expect(der_items(outer)[0], 0x30)):
        ci = der_items(ci_body)
        kind, wrapped = _oid(_expect(ci[0], 6)), _expect(ci[1], 0xA0)
        if kind == OID_DATA:
            content = _expect(der_items(wrapped)[0], 4)
        elif kind == OID_ENCRYPTED:
            ed = der_items(_expect(der_items(wrapped)[0], 0x30))
            eci = der_items(_expect(ed[1], 0x30))
            content = pbes2_decrypt(eci[1][1], eci[2][1], password)
        else:
            continue
        for oid, body in _safe_bags(content):
            if oid == OID_SHROUDED and key_params is None:
                epki = der_items(_expect(der_items(body)[0], 0x30))
                key_params = _parse_pkcs8_rsa(pbes2_decrypt(epki[0][1], _expect(epki[1], 4), password))
            elif oid == OID_KEY_BAG and key_params is None:
                key_params = _parse_pkcs8_rsa(body)
            elif oid == OID_CERT_BAG and cert_der is None:
                cb = der_items(_expect(der_items(body)[0], 0x30))
                cert_der = _expect(der_items(_expect(cb[1], 0xA0))[0], 4)
    if key_params is None or cert_der is None:
        raise ValueError('Keystore thiếu khóa riêng hoặc chứng chỉ.')
    n, e, d, p, q, dp, dq, qi = key_params
    return RsaKey(n, e, d, p, q, dp, dq, qi, cert_der)
