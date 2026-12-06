"""p10 · Zstandard thuần Python (giải nén đầy đủ RFC 8878, nén khối raw/RLE hợp lệ).

API: zstd_decompress(data, expected=0), zstd_compress(data, level=3)  (+ *_pure).
Ưu tiên compression.zstd (Python 3.14) -> zstandard -> bản thuần Python.
Nén thuần Python chỉ dùng khối raw/RLE (đúng chuẩn, lớn hơn bản nén thật).
"""
import struct

try:
    from compression import zstd as _cz
except Exception:
    _cz = None
try:
    import zstandard as _zs
except Exception:
    _zs = None

_LL = [4, 3] + [2] * 11 + [1] * 3 + [2] * 9 + [3, 2, 1, 1, 1, 1, 1] + [-1] * 4
_ML = [1, 4, 3] + [2] * 6 + [1] * 37 + [-1] * 7
_OF = [1] * 6 + [2] * 3 + [1] * 15 + [-1] * 5
_LL_BASE = list(range(16)) + [16, 18, 20, 22, 24, 28, 32, 40, 48, 64, 128, 256, 512, 1024, 2048, 4096, 8192, 16384, 32768, 65536]
_LL_BITS = [0] * 16 + [1, 1, 1, 1, 2, 2, 3, 3, 4, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16]
_ML_BASE = [i + 3 for i in range(32)] + [35, 37, 39, 41, 43, 47, 51, 59, 67, 83, 99, 131, 259, 515, 1027, 2051, 4099, 8195, 16387, 32771, 65539]
_ML_BITS = [0] * 32 + [1, 1, 1, 1, 2, 2, 3, 3, 4, 4, 5, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16]
_MAGIC = 0xFD2FB528
_BLOCK = 1 << 17


def _err(msg='Luồng zstd không hợp lệ.'):
    raise ValueError(msg)


def _xxh64(data, seed=0):
    M = 0xFFFFFFFFFFFFFFFF
    P1, P2, P3, P4, P5 = 11400714785074694791, 14029467366897019727, 1609587929392839161, 9650029242287828579, 2870177450012600261

    def rnd(acc, v):
        acc = (acc + v * P2) & M
        return (((acc << 31) | (acc >> 33)) & M) * P1 & M
    n, i = len(data), 0
    if n >= 32:
        v1, v2, v3, v4 = (seed + P1 + P2) & M, (seed + P2) & M, seed & M, (seed - P1) & M
        while i <= n - 32:
            a, b, c, d = struct.unpack_from('<4Q', data, i)
            v1, v2, v3, v4 = rnd(v1, a), rnd(v2, b), rnd(v3, c), rnd(v4, d)
            i += 32
        h = ((((v1 << 1) | (v1 >> 63)) + ((v2 << 7) | (v2 >> 57)) + ((v3 << 12) | (v3 >> 52)) + ((v4 << 18) | (v4 >> 46))) & M)
        for v in (v1, v2, v3, v4):
            h = ((h ^ rnd(0, v)) * P1 + P4) & M
    else:
        h = (seed + P5) & M
    h = (h + n) & M
    while i + 8 <= n:
        k = rnd(0, struct.unpack_from('<Q', data, i)[0])
        h = ((((h ^ k) << 27) | ((h ^ k) >> 37)) & M) * P1 + P4 & M
        i += 8
    if i + 4 <= n:
        h = ((((h ^ (struct.unpack_from('<I', data, i)[0] * P1)) << 23) | ((h ^ (struct.unpack_from('<I', data, i)[0] * P1 & M)) >> 41)) & M) * P2 + P3 & M
        i += 4
    while i < n:
        h ^= data[i] * P5 & M
        h = (((h << 11) | (h >> 53)) & M) * P1 & M
        i += 1
    h ^= h >> 33; h = h * P2 & M
    h ^= h >> 29; h = h * P3 & M
    return h ^ (h >> 32)


def _bits(d, pos, n):
    """n bit trong [pos-n, pos) của luồng đọc ngược; phần dưới 0 được đệm số 0."""
    if n <= 0:
        return 0
    lo = pos - n
    if lo >= 0:
        return (int.from_bytes(d[lo >> 3:((pos - 1) >> 3) + 1], 'little') >> (lo & 7)) & ((1 << n) - 1)
    if pos <= 0:
        return 0
    return (int.from_bytes(d[:((pos - 1) >> 3) + 1], 'little') & ((1 << pos) - 1)) << -lo


def _start(d):
    if not d or d[-1] == 0:
        _err()
    return (len(d) - 1) * 8 + d[-1].bit_length() - 1


def _fse_build(counts, acc):
    size = 1 << acc
    sym, high = [0] * size, size - 1
    for s, c in enumerate(counts):
        if c == -1:
            sym[high] = s
            high -= 1
    step, mask, pos = (size >> 1) + (size >> 3) + 3, size - 1, 0
    for s, c in enumerate(counts):
        for _ in range(max(c, 0)):
            sym[pos] = s
            pos = (pos + step) & mask
            while pos > high:
                pos = (pos + step) & mask
    if pos:
        _err()
    nxt = [1 if c == -1 else max(c, 0) for c in counts]
    nb, base = [0] * size, [0] * size
    for i in range(size):
        s = sym[i]
        n = nxt[s]
        nxt[s] += 1
        b = acc - (n.bit_length() - 1)
        nb[i], base[i] = b, (n << b) - size
    return acc, sym, nb, base


def _fse_read(d, pos, max_acc, max_sym):
    v = int.from_bytes(d[pos:pos + 600], 'little')
    acc = (v & 15) + 5
    if acc > max_acc:
        _err()
    bp, remaining, thr, nb, counts, prev0 = 4, (1 << acc) + 1, 1 << acc, acc + 1, [], False
    while remaining > 1 and len(counts) <= max_sym:
        if prev0:
            n = 0
            while (v >> bp) & 3 == 3:
                n += 3
                bp += 2
            n += (v >> bp) & 3
            bp += 2
            counts += [0] * n
        mx = 2 * thr - 1 - remaining
        low = (v >> bp) & (thr - 1)
        if low < mx:
            c, bp = low, bp + nb - 1
        else:
            c = (v >> bp) & (2 * thr - 1)
            bp += nb
            if c >= thr:
                c -= mx
        c -= 1
        remaining -= -c if c < 0 else c
        counts.append(c)
        prev0 = c == 0
        while remaining < thr:
            nb -= 1
            thr >>= 1
    if remaining != 1 or len(counts) > max_sym + 1 or (bp + 7) >> 3 > len(d) - pos:
        _err()
    return _fse_build(counts, acc), pos + ((bp + 7) >> 3)


_PRE = None


def _predefined():
    global _PRE
    if _PRE is None:
        _PRE = (_fse_build(_LL, 6), _fse_build(_OF, 5), _fse_build(_ML, 6))
    return _PRE


def _huff_build(ws):
    total = sum(1 << (w - 1) for w in ws if w)
    if not total:
        _err()
    mb = total.bit_length()
    rest = (1 << mb) - total
    if rest & (rest - 1) or mb > 11:
        _err()
    ws = ws + [rest.bit_length()]
    tsym, tnb, pos = [0] * (1 << mb), [0] * (1 << mb), 0
    for w in range(1, mb + 1):
        cnt = 1 << (w - 1)
        for s, x in enumerate(ws):
            if x == w:
                tsym[pos:pos + cnt] = [s] * cnt
                tnb[pos:pos + cnt] = [mb + 1 - w] * cnt
                pos += cnt
    return mb, tsym, tnb


def _huff_weights(d, pos):
    hdr = d[pos]
    pos += 1
    if hdr >= 128:
        n = hdr - 127
        ln = (n + 1) // 2
        raw = d[pos:pos + ln]
        if len(raw) < ln:
            _err()
        return [(raw[i >> 1] >> 4) if not i & 1 else raw[i >> 1] & 15 for i in range(n)], pos + ln
    blob = d[pos:pos + hdr]
    if len(blob) < hdr:
        _err()
    (acc, sym, nb, base), q = _fse_read(blob, 0, 6, 255)
    bs = blob[q:]
    p = _start(bs)
    s1, p = _bits(bs, p, acc), p - acc
    s2, p = _bits(bs, p, acc), p - acc
    if p < 0:
        _err()
    ws = []
    while len(ws) <= 255:
        ws.append(sym[s1])
        n = nb[s1]
        if p < n:
            ws.append(sym[s2])
            break
        s1, p = base[s1] + _bits(bs, p, n), p - n
        ws.append(sym[s2])
        n = nb[s2]
        if p < n:
            ws.append(sym[s1])
            break
        s2, p = base[s2] + _bits(bs, p, n), p - n
    else:
        _err()
    return ws, pos + hdr


def _huff_stream(d, tab, count):
    mb, tsym, tnb = tab
    p = _start(d)
    out = bytearray()
    for _ in range(count):
        v = _bits(d, p, mb)
        out.append(tsym[v])
        p -= tnb[v]
        if p < 0:
            _err()
    if p:
        _err()
    return out


def _literals(d, pos, st):
    b0 = d[pos]
    typ, sf = b0 & 3, (b0 >> 2) & 3
    if typ < 2:
        if sf in (0, 2):
            size, pos = b0 >> 3, pos + 1
        elif sf == 1:
            size, pos = (b0 >> 4) | (d[pos + 1] << 4), pos + 2
        else:
            size, pos = (b0 >> 4) | (d[pos + 1] << 4) | (d[pos + 2] << 12), pos + 3
        if typ == 0:
            lit = d[pos:pos + size]
            pos += size
        else:
            lit = d[pos:pos + 1] * size
            pos += 1
        if len(lit) != size:
            _err()
        return bytes(lit), pos
    hl, nbits, streams = {0: (3, 10, 1), 1: (3, 10, 4), 2: (4, 14, 4), 3: (5, 18, 4)}[sf]
    v = int.from_bytes(d[pos:pos + hl], 'little')
    mask = (1 << nbits) - 1
    regen, comp = (v >> 4) & mask, (v >> (4 + nbits)) & mask
    pos += hl
    body = d[pos:pos + comp]
    if len(body) != comp:
        _err()
    if typ == 2:
        ws, q = _huff_weights(body, 0)
        st['huff'] = _huff_build(ws)
        body = body[q:]
    elif not st.get('huff'):
        _err()
    tab = st['huff']
    if streams == 1:
        lit = _huff_stream(body, tab, regen)
    else:
        if len(body) < 6:
            _err()
        s1, s2, s3 = struct.unpack_from('<3H', body)
        parts, o = [], 6
        for ln in (s1, s2, s3, len(body) - 6 - s1 - s2 - s3):
            parts.append(body[o:o + ln])
            o += ln
        if parts[3] == b'' or min(map(len, parts)) == 0 and regen > 3:
            _err()
        seg = (regen + 3) // 4
        lit = b''.join(_huff_stream(p, tab, c) for p, c in zip(parts, (seg, seg, seg, regen - 3 * seg)))
    return bytes(lit), pos + comp


def _seq_table(mode, d, pos, kind, st):
    max_acc, max_sym = ((9, 35), (8, 31), (9, 52))[kind]
    if mode == 0:
        return _predefined()[kind], pos
    if mode == 1:
        if pos >= len(d):
            _err()
        return (0, [d[pos]], [0], [0]), pos + 1
    if mode == 2:
        return _fse_read(d, pos, max_acc, max_sym)
    if st.get('seq') is None or st['seq'][kind] is None:
        _err()
    return st['seq'][kind], pos


def _block(d, out, st):
    lits, pos = _literals(d, 0, st)
    if pos >= len(d):
        _err()
    n = d[pos]
    pos += 1
    if n == 0:
        out += lits
        return
    if n >= 255:
        n = d[pos] + (d[pos + 1] << 8) + 0x7F00
        pos += 2
    elif n >= 128:
        n = ((n - 128) << 8) + d[pos]
        pos += 1
    modes = d[pos]
    pos += 1
    if modes & 3:
        _err()
    seq = st.setdefault('seq', [None, None, None])
    tabs = []
    for kind, shift in ((0, 6), (1, 4), (2, 2)):
        t, pos = _seq_table((modes >> shift) & 3, d, pos, kind, st)
        seq[kind] = t
        tabs.append(t)
    sd = d[pos:]
    bp = _start(sd)
    (la, lsym, lnb, lbase), (oa, osym, onb, obase), (ma, msym, mnb, mbase) = tabs
    sl, bp = _bits(sd, bp, la), bp - la
    so, bp = _bits(sd, bp, oa), bp - oa
    sm, bp = _bits(sd, bp, ma), bp - ma
    h0, h1, h2 = st['hist']
    lp = 0
    for i in range(n):
        oc, mc, lc = osym[so], msym[sm], lsym[sl]
        if oc > 31 or mc > 52 or lc > 35:
            _err()
        ov = (1 << oc) + _bits(sd, bp, oc)
        bp -= oc
        mlv = _ML_BASE[mc] + _bits(sd, bp, _ML_BITS[mc])
        bp -= _ML_BITS[mc]
        llv = _LL_BASE[lc] + _bits(sd, bp, _LL_BITS[lc])
        bp -= _LL_BITS[lc]
        if i < n - 1:
            sl, bp = lbase[sl] + _bits(sd, bp, lnb[sl]), bp - lnb[sl]
            sm, bp = mbase[sm] + _bits(sd, bp, mnb[sm]), bp - mnb[sm]
            so, bp = obase[so] + _bits(sd, bp, onb[so]), bp - onb[so]
        if bp < 0:
            _err()
        if ov > 3:
            off = ov - 3
            h0, h1, h2 = off, h0, h1
        else:
            idx = ov - 1 + (1 if llv == 0 else 0)
            if idx == 0:
                off = h0
            elif idx == 1:
                off, h0, h1 = h1, h1, h0
            elif idx == 2:
                off, h0, h1, h2 = h2, h2, h0, h1
            else:
                off = h0 - 1
                if off <= 0:
                    _err()
                h0, h1, h2 = off, h0, h1
        if lp + llv > len(lits):
            _err()
        out += lits[lp:lp + llv]
        lp += llv
        if off <= 0 or off > len(out):
            _err()
        if off >= mlv:
            out += out[-off:len(out) - off + mlv]
        else:
            pat = bytes(out[-off:])
            out += (pat * (mlv // off + 1))[:mlv]
    if bp != 0:
        _err()
    out += lits[lp:]
    st['hist'] = [h0, h1, h2]


def zstd_decompress_pure(data, expected=0):
    try:
        return _decompress(data, expected)
    except (IndexError, struct.error, KeyError, OverflowError) as e:
        raise ValueError('Luồng zstd không hợp lệ.') from e


def _decompress(data, expected):
    data = bytes(data)
    out, pos = bytearray(), 0
    while pos < len(data):
        if pos + 4 > len(data):
            _err()
        magic = struct.unpack_from('<I', data, pos)[0]
        if magic >> 4 == 0x184D2A5:
            pos += 8 + struct.unpack_from('<I', data, pos + 4)[0]
            continue
        if magic != _MAGIC:
            _err('Không phải dữ liệu zstd.')
        fhd = data[pos + 4]
        pos += 5
        fcs_flag, single, csum, dflag = fhd >> 6, (fhd >> 5) & 1, (fhd >> 2) & 1, fhd & 3
        if fhd & 0x18:
            _err()
        if not single:
            pos += 1
        if dflag:
            if int.from_bytes(data[pos:pos + (1, 2, 4)[dflag - 1]], 'little'):
                _err('zstd có từ điển, chưa được hỗ trợ.')
            pos += (1, 2, 4)[dflag - 1]
        fw = (1 if single else 0, 2, 4, 8)[fcs_flag]
        fcs = int.from_bytes(data[pos:pos + fw], 'little') + (256 if fcs_flag == 1 else 0) if fw else None
        pos += fw
        start, st = len(out), {'hist': [1, 4, 8], 'huff': None}
        while True:
            if pos + 3 > len(data):
                _err()
            h = data[pos] | (data[pos + 1] << 8) | (data[pos + 2] << 16)
            pos += 3
            last, typ, size = h & 1, (h >> 1) & 3, h >> 3
            if typ == 3:
                _err()
            if typ == 1:
                if pos >= len(data):
                    _err()
                out += data[pos:pos + 1] * size
                pos += 1
            else:
                body = data[pos:pos + size]
                if len(body) != size:
                    _err()
                pos += size
                if typ == 0:
                    out += body
                else:
                    _block(body, out, st)
            if expected and len(out) > expected:
                _err()
            if last:
                break
        if csum:
            if pos + 4 > len(data) or struct.unpack_from('<I', data, pos)[0] != _xxh64(bytes(out[start:])) & 0xFFFFFFFF:
                _err('Sai checksum zstd.')
            pos += 4
        if fcs is not None and fcs != len(out) - start:
            _err()
    return bytes(out)


def zstd_compress_pure(data, level=3):
    data = bytes(data)
    n = len(data)
    head = struct.pack('<IBB', _MAGIC, 0x80 if n < 1 << 32 else 0xC0, 0x38)
    head += struct.pack('<I' if n < 1 << 32 else '<Q', n)
    blocks, pos = [], 0
    while True:
        chunk = data[pos:pos + _BLOCK]
        pos += len(chunk)
        last = 1 if pos >= n else 0
        if len(chunk) > 1 and chunk.count(chunk[:1]) == len(chunk):
            blocks.append(struct.pack('<I', last | (1 << 1) | (len(chunk) << 3))[:3] + chunk[:1])
        else:
            blocks.append(struct.pack('<I', last | (len(chunk) << 3))[:3] + chunk)
        if last:
            break
    return head + b''.join(blocks)


def zstd_decompress(data, expected=0):
    try:
        if _cz is not None:
            out = _cz.decompress(bytes(data))
        elif _zs is not None:
            out = _zs.ZstdDecompressor().decompressobj().decompress(bytes(data))
        else:
            return zstd_decompress_pure(data, expected)
        if expected and len(out) > expected:
            _err()
        return out
    except ValueError:
        raise
    except Exception:
        return zstd_decompress_pure(data, expected)


def zstd_compress(data, level=3):
    try:
        if _cz is not None:
            return _cz.compress(bytes(data), level=level)
        if _zs is not None:
            return _zs.ZstdCompressor(level=level).compress(bytes(data))
    except Exception:
        pass
    return zstd_compress_pure(data, level)
