"""p20 · Ghi lại APK (giữ nén gốc, căn chỉnh zipalign) + ký APK Signature Scheme v2/v3, thuần Python.

    rewrite_apk(src, out, replacements={'assets/x': b'..'}, key=p19.load_keystore(...))
    verify_apk(out)  -> {'v2': True, 'v3': True, 'cert_sha256': '...'}
Thư viện .so lưu thô được căn 16384B (đủ cho trang nhớ 4K và 16K). Không có v1 (jar) - phù hợp minSdk >= 24. Không ghi đè tệp đích đã có. Không dùng Java/zipalign/apksigner.
"""
import hashlib
import os
import struct
import tempfile
import zlib
import zipfile

from modules import p19_apk_key as p19

ALGO_RSA_PKCS1_SHA256 = 0x0103
ID_V2, ID_V3 = 0x7109871A, 0xF05368C0
MAGIC = b'APK Sig Block 42'
CHUNK = 1 << 20
SIG_SUFFIX = ('.RSA', '.DSA', '.EC', '.SF', 'MANIFEST.MF')
U32, U64 = 0xFFFFFFFF, 0xFFFFFFFFFFFFFFFF


def _lp(b):
    return struct.pack('<I', len(b)) + b


def _dos(dt):
    y, mo, d, h, mi, s = dt
    return ((h << 11) | (mi << 5) | (s // 2)) & 0xFFFF, (((max(y, 1980) - 1980) << 9) | (mo << 5) | d) & 0xFFFF


# ---------------------------------------------------------------- ghi ZIP
def _compress(data):
    c = zlib.compressobj(6, zlib.DEFLATED, -15)
    return c.compress(data) + c.flush()


def _copy(src, dst, n):
    while n:
        b = src.read(min(n, CHUNK))
        if not b:
            raise ValueError('APK nguồn bị cắt cụt.')
        dst.write(b)
        n -= len(b)


def write_zip_part(src, out, replacements, remove=(), keep_signatures=False, so_align=16384):
    """Ghi các entry + trả (central_directory_bytes, số entry). `out` phải seekable từ vị trí hiện tại 0."""
    pending, cd, count = dict(replacements), [], 0

    def emit(name, method, crc, usize, csize, stored_so, dt, attr, source):
        nonlocal count
        raw = name.encode('utf-8')
        flags = 0x800 if any(b > 127 for b in raw) else 0
        align = so_align if stored_so and name.endswith('.so') and method == 0 else 4 if method == 0 else 0
        off = out.tell()
        pad = (-(off + 30 + len(raw))) % align if align else 0
        if 0 < pad < 4:
            pad += align
        extra = struct.pack('<HH', 0xD935, pad - 4) + bytes(pad - 4) if pad else b''
        if off > U32 or csize > U32 or usize > U32:
            raise ValueError('APK vượt quá giới hạn ZIP32.')
        t, d = _dos(dt)
        out.write(struct.pack('<IHHHHHIIIHH', 0x04034B50, 20, flags, method, t, d, crc, csize, usize, len(raw), len(extra)) + raw + extra)
        source(out)
        cd.append(struct.pack('<IHHHHHHIIIHHHHHII', 0x02014B50, 0x0314, 20, flags, method, t, d, crc, csize, usize,
                              len(raw), 0, 0, 0, 0, attr, off) + raw)
        count += 1

    for info in src.infolist():
        name = info.filename
        if name in remove or (not keep_signatures and name.startswith('META-INF/') and name.upper().endswith(SIG_SUFFIX)):
            continue
        if info.flag_bits & 1:
            raise ValueError('APK có entry bị mã hóa.')
        if name in pending:
            data = pending.pop(name)
            method = 0 if info.compress_type == 0 else 8
            body = data if method == 0 else _compress(data)
            emit(name, method, zlib.crc32(data), len(data), len(body), True, info.date_time, info.external_attr,
                 lambda o, b=body: o.write(b))
        else:
            if info.compress_type not in (0, 8):
                raise ValueError('Kiểu nén ZIP không được hỗ trợ: ' + name)

            def copier(o, info=info):
                with open(src.filename, 'rb') as f:
                    f.seek(info.header_offset)
                    h = f.read(30)
                    if h[:4] != b'PK\x03\x04':
                        raise ValueError('Local header ZIP hỏng.')
                    f.seek(struct.unpack_from('<HH', h, 26)[0] + struct.unpack_from('<HH', h, 26)[1], 1)
                    _copy(f, o, info.compress_size)
            emit(name, info.compress_type, info.CRC, info.file_size, info.compress_size, True, info.date_time,
                 info.external_attr, copier)
    for name, data in pending.items():
        body = _compress(data)
        emit(name, 8, zlib.crc32(data), len(data), len(body), False, (1980, 1, 1, 0, 0, 0), 0o100644 << 16,
             lambda o, b=body: o.write(b))
    return b''.join(cd), count


def _eocd(count, cd_size, cd_off):
    if count > 0xFFFF or cd_off > U32:
        raise ValueError('APK vượt quá giới hạn ZIP32.')
    return struct.pack('<IHHHHIIH', 0x06054B50, 0, 0, count, count, cd_size, cd_off, 0)


# ---------------------------------------------------------------- ký
def _digest(fp, end, cd, eocd):
    """Chunk digest (SHA-256) của [0,end) của file + cd + eocd (đã đặt offset = end)."""
    digests = []

    def add(chunk):
        digests.append(hashlib.sha256(b'\xa5' + struct.pack('<I', len(chunk)) + chunk).digest())
    fp.seek(0)
    left = end
    while left:
        b = fp.read(min(left, CHUNK))
        if not b:
            raise ValueError('Không đọc được dữ liệu để băm.')
        add(b)
        left -= len(b)
    for blob in (cd, eocd):
        for i in range(0, len(blob), CHUNK):
            add(blob[i:i + CHUNK])
    return hashlib.sha256(b'\x5a' + struct.pack('<I', len(digests)) + b''.join(digests)).digest()


def build_signing_block(key, digest, min_sdk_v3=28, v3=True):
    digests = _lp(_lp(struct.pack('<I', ALGO_RSA_PKCS1_SHA256) + _lp(digest)))
    certs = _lp(_lp(key.cert_der))

    def signer(signed, extra):
        sig = key.sign(signed)
        return _lp(_lp(signed) + extra[0] + _lp(_lp(struct.pack('<I', ALGO_RSA_PKCS1_SHA256) + _lp(sig))) + _lp(key.spki_der))
    v2_signed = digests + certs + _lp(b'')
    v2 = _lp(signer(v2_signed, (b'',)))
    pairs = [(ID_V2, v2)]
    if v3:
        sdk = struct.pack('<II', min_sdk_v3, 0x7FFFFFFF)
        v3_signed = digests + certs + sdk + _lp(b'')
        s = key.sign(v3_signed)
        v3_signer = _lp(v3_signed) + sdk + _lp(_lp(struct.pack('<I', ALGO_RSA_PKCS1_SHA256) + _lp(s))) + _lp(key.spki_der)
        pairs.append((ID_V3, _lp(_lp(v3_signer))))
    body = b''.join(struct.pack('<QI', len(v) + 4, i) + v for i, v in pairs)
    size = len(body) + 8 + 16
    return struct.pack('<Q', size) + body + struct.pack('<Q', size) + MAGIC


def rewrite_apk(src, output, replacements=None, key=None, remove=(), v3=True, min_sdk_v3=28, so_align=16384):
    """Tạo APK mới từ `src` với các entry thay thế/thêm; ký v2(+v3) nếu có `key`. Trả đường dẫn đích."""
    src, output = str(src), str(output)
    if os.path.exists(output) or os.path.abspath(output) == os.path.abspath(src):
        raise ValueError('Hãy chọn tên APK mới; không ghi đè tệp đã có.')
    folder = os.path.dirname(os.path.abspath(output))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='dls25-', suffix='.apk', dir=folder)
    try:
        with os.fdopen(fd, 'w+b') as out, zipfile.ZipFile(src) as z:
            cd, count = write_zip_part(z, out, replacements or {}, remove, so_align=so_align)
            end = out.tell()
            if key is None:
                out.write(cd + _eocd(count, len(cd), end))
            else:
                digest = _digest(out, end, cd, _eocd(count, len(cd), end))
                block = build_signing_block(key, digest, min_sdk_v3, v3)
                out.seek(end)
                out.write(block + cd + _eocd(count, len(cd), end + len(block)))
        os.replace(tmp, output)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return output


# ---------------------------------------------------------------- kiểm tra
def _rsa_pub(spki):
    bits = p19._expect(p19.der_items(p19._expect(p19.der_items(spki)[0], 0x30))[1], 3)
    n, e = p19.der_items(p19._expect(p19.der_items(bits[1:])[0], 0x30))
    return int.from_bytes(n[1], 'big'), int.from_bytes(e[1], 'big')


def _rsa_verify(spki, msg, sig):
    n, e = _rsa_pub(spki)
    size = (n.bit_length() + 7) // 8
    t = p19.SHA256_PREFIX + hashlib.sha256(msg).digest()
    return pow(int.from_bytes(sig, 'big'), e, n).to_bytes(size, 'big') == b'\x00\x01' + b'\xff' * (size - len(t) - 3) + b'\x00' + t


def _cert_spki(cert):
    tbs = p19.der_items(p19._expect(p19.der_items(cert)[0], 0x30))
    items = p19.der_items(p19._expect(tbs[0], 0x30))
    return items[6 if items[0][0] == 0xA0 else 5][2]


def _read_lp(buf, pos):
    n = struct.unpack_from('<I', buf, pos)[0]
    if pos + 4 + n > len(buf):
        raise ValueError('Khối chữ ký APK hỏng.')
    return buf[pos + 4:pos + 4 + n], pos + 4 + n


def verify_apk(path):
    """Kiểm tra chữ ký v2/v3 (digest + RSA + khóa công khai khớp chứng chỉ). Raise ValueError nếu sai."""
    with open(path, 'rb') as f:
        f.seek(0, 2)
        size = f.tell()
        f.seek(max(0, size - 65557))
        tail = f.read()
        i = tail.rfind(b'PK\x05\x06')
        if i < 0:
            raise ValueError('Không tìm thấy EOCD.')
        eocd = bytearray(tail[i:i + 22])
        cd_size, cd_off = struct.unpack_from('<II', eocd, 12)
        f.seek(cd_off - 24)
        blk_size = struct.unpack('<Q', f.read(8))[0]
        f.seek(cd_off - 16)
        if f.read(16) != MAGIC:
            raise ValueError('APK chưa có khối chữ ký.')
        start = cd_off - blk_size - 8
        f.seek(start)
        block = f.read(blk_size + 8)
        if struct.unpack_from('<Q', block)[0] != blk_size:
            raise ValueError('Khối chữ ký APK hỏng.')
        f.seek(cd_off)
        cd = f.read(cd_size)
        struct.pack_into('<I', eocd, 16, start)
        digest = _digest(f, start, cd, bytes(eocd))
    pos, found, result = 8, {}, {}
    while pos < len(block) - 24:
        ln, pid = struct.unpack_from('<QI', block, pos)
        found[pid] = block[pos + 12:pos + 8 + ln]
        pos += 8 + ln
    for pid, name in ((ID_V2, 'v2'), (ID_V3, 'v3')):
        if pid not in found:
            result[name] = False
            continue
        signers, _ = _read_lp(found[pid], 0)
        signer, _ = _read_lp(signers, 0)
        signed, p = _read_lp(signer, 0)
        if pid == ID_V3:
            p += 8
        sigs, p = _read_lp(signer, p)
        spki, _ = _read_lp(signer, p)
        algo, sig = struct.unpack_from('<I', _read_lp(sigs, 0)[0])[0], _read_lp(_read_lp(sigs, 0)[0], 4)[0]
        d, q = _read_lp(signed, 0)
        dd, _ = _read_lp(d, 0)
        a2 = struct.unpack_from('<I', dd)[0]
        dig, _ = _read_lp(dd, 4)
        certs, _ = _read_lp(signed, q)
        cert, _ = _read_lp(certs, 0)
        if algo != ALGO_RSA_PKCS1_SHA256 or a2 != algo or dig != digest:
            raise ValueError('Digest APK không khớp (%s).' % name)
        if not _rsa_verify(spki, signed, sig) or _cert_spki(cert) != spki:
            raise ValueError('Chữ ký APK sai (%s).' % name)
        result[name] = True
        result['cert_sha256'] = hashlib.sha256(cert).hexdigest()
    if not (result.get('v2') or result.get('v3')):
        raise ValueError('APK không có chữ ký v2/v3.')
    return result
