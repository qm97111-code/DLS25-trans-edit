"""p30 · ETC2 RGBA8 (EAC alpha + ETC2 RGB) thuần Python: giải mã đủ mode, mã hóa mode Individual/Differential.

    encode_etc2_rgba(rgba, w, h) -> bytes   (w, h chia hết cho 4; khối 16 byte theo hàng)
    decode_etc2_rgba(data, w, h) -> bytes RGBA
"""
from bisect import bisect_left

_MOD = ((2, 8, -2, -8), (5, 17, -5, -17), (9, 29, -9, -29), (13, 42, -13, -42),
        (18, 60, -18, -60), (24, 80, -24, -80), (33, 106, -33, -106), (47, 183, -47, -183))
_DIST = (3, 6, 11, 16, 23, 32, 41, 64)
_EAC = ((-3, -6, -9, -15, 2, 5, 8, 14), (-3, -7, -10, -13, 2, 6, 9, 12), (-2, -5, -8, -13, 1, 4, 7, 12),
        (-2, -4, -6, -13, 1, 3, 5, 12), (-3, -6, -8, -12, 2, 5, 7, 11), (-3, -7, -9, -11, 2, 6, 8, 10),
        (-4, -7, -8, -11, 3, 6, 7, 10), (-3, -5, -8, -11, 2, 4, 7, 10), (-2, -6, -8, -10, 1, 5, 7, 9),
        (-2, -5, -8, -10, 1, 4, 7, 9), (-2, -4, -8, -10, 1, 3, 7, 9), (-2, -5, -7, -10, 1, 4, 6, 9),
        (-3, -4, -7, -10, 2, 3, 6, 9), (-1, -2, -3, -10, 0, 1, 2, 9), (-4, -6, -8, -9, 3, 5, 7, 8),
        (-3, -5, -7, -9, 2, 4, 6, 8))


def _c(v):
    return 0 if v < 0 else 255 if v > 255 else v


# ------------------------------------------------------------ giải mã
def _mode(b0, b1, b2, b3):
    if not (b3 >> 1) & 1:
        return 'I'
    for value, delta, mode in ((b0 >> 3, b0 & 7, 'T'), (b1 >> 3, b1 & 7, 'H'), (b2 >> 3, b2 & 7, 'P')):
        if not 0 <= value + (delta - 8 if delta > 3 else delta) <= 31:
            return mode
    return 'D'


def _rgb_block(b):
    b0, b1, b2, b3 = b[0], b[1], b[2], b[3]
    word = int.from_bytes(b[4:8], 'big')
    sel = [(((word >> (16 + k)) & 1) << 1) | ((word >> k) & 1) for k in range(16)]
    mode = _mode(b0, b1, b2, b3)
    out = [None] * 16
    if mode in ('I', 'D'):
        if mode == 'I':
            c1 = tuple((v << 4) | v for v in (b0 >> 4, b1 >> 4, b2 >> 4))
            c2 = tuple((v << 4) | v for v in (b0 & 15, b1 & 15, b2 & 15))
        else:
            base = (b0 >> 3, b1 >> 3, b2 >> 3)
            delta = tuple((v & 7) - 8 if v & 4 else v & 7 for v in (b0, b1, b2))
            c1 = tuple((v << 3) | (v >> 2) for v in base)
            c2 = tuple((((v + d) << 3) | ((v + d) >> 2)) for v, d in zip(base, delta))
        t1, t2, flip = _MOD[(b3 >> 5) & 7], _MOD[(b3 >> 2) & 7], b3 & 1
        for k in range(16):
            x, y = k >> 2, k & 3
            second = (y >= 2) if flip else (x >= 2)
            base, table = (c2, t2) if second else (c1, t1)
            m = table[sel[k]]
            out[k] = (_c(base[0] + m), _c(base[1] + m), _c(base[2] + m))
        return out
    if mode == 'P':
        ro = (b0 >> 1) & 0x3F
        go = ((b0 & 1) << 6) | ((b1 >> 1) & 0x3F)
        bo = ((b1 & 1) << 5) | (b2 & 0x18) | ((b2 & 3) << 1) | (b3 >> 7)
        rh = (((b3 >> 2) & 0x1F) << 1) | (b3 & 1)
        gh = b[4] >> 1
        bh = ((b[4] & 1) << 5) | (b[5] >> 3)
        rv = ((b[5] & 7) << 3) | (b[6] >> 5)
        gv = ((b[6] & 0x1F) << 2) | (b[7] >> 6)
        bv = b[7] & 0x3F
        e6 = lambda v: (v << 2) | (v >> 4)
        e7 = lambda v: (v << 1) | (v >> 6)
        ro, go, bo, rh, gh, bh, rv, gv, bv = e6(ro), e7(go), e6(bo), e6(rh), e7(gh), e6(bh), e6(rv), e7(gv), e6(bv)
        for k in range(16):
            x, y = k >> 2, k & 3
            out[k] = (_c((x * (rh - ro) + y * (rv - ro) + 4 * ro + 2) >> 2),
                      _c((x * (gh - go) + y * (gv - go) + 4 * go + 2) >> 2),
                      _c((x * (bh - bo) + y * (bv - bo) + 4 * bo + 2) >> 2))
        return out
    if mode == 'T':
        r1, g1, b1 = (((b0 >> 3) & 3) << 2) | (b0 & 3), b1 >> 4, b1 & 15
        r2, g2, b2_ = b2 >> 4, b2 & 15, b3 >> 4
        d = _DIST[(((b3 >> 2) & 3) << 1) | (b3 & 1)]
        c1 = tuple((v << 4) | v for v in (r1, g1, b1))
        c2 = tuple((v << 4) | v for v in (r2, g2, b2_))
        paint = (c1, tuple(_c(v + d) for v in c2), c2, tuple(_c(v - d) for v in c2))
    else:  # 'H'
        r1, g1 = (b0 >> 3) & 15, ((b0 & 7) << 1) | ((b1 >> 4) & 1)
        b1_ = (b1 & 8) | ((b1 & 3) << 1) | (b2 >> 7)
        r2, g2, b2_ = (b2 >> 3) & 15, ((b2 & 7) << 1) | (b3 >> 7), (b3 >> 3) & 15
        v1, v2 = (r1 << 8) | (g1 << 4) | b1_, (r2 << 8) | (g2 << 4) | b2_
        d = _DIST[((b3 & 4)) | ((b3 & 1) << 1) | (1 if v1 >= v2 else 0)]
        c1 = tuple((v << 4) | v for v in (r1, g1, b1_))
        c2 = tuple((v << 4) | v for v in (r2, g2, b2_))
        paint = (tuple(_c(v + d) for v in c1), tuple(_c(v - d) for v in c1),
                 tuple(_c(v + d) for v in c2), tuple(_c(v - d) for v in c2))
    return [paint[s] for s in sel]


def _eac_block(b):
    base, mult, table = b[0], b[1] >> 4, _EAC[b[1] & 15]
    bits = int.from_bytes(b[2:8], 'big')
    return [_c(base + table[(bits >> (45 - 3 * k)) & 7] * mult) for k in range(16)]


def decode_etc2_rgba(data, w, h):
    if w % 4 or h % 4 or len(data) < w * h:
        raise ValueError('Kích thước texture ETC2 không hợp lệ.')
    out = bytearray(w * h * 4)
    bw, pos = w // 4, 0
    for by in range(h // 4):
        for bx in range(bw):
            blk = data[pos:pos + 16]
            pos += 16
            alpha, rgb = _eac_block(blk[:8]), _rgb_block(blk[8:])
            for k in range(16):
                o = ((by * 4 + (k & 3)) * w + bx * 4 + (k >> 2)) * 4
                r, g, bl = rgb[k]
                out[o:o + 4] = bytes((r, g, bl, alpha[k]))
    return bytes(out)


# ------------------------------------------------------------ mã hóa
def _best_sel(ds, table):
    """Chọn selector gần nhất cho từng d; trả (lỗi, [sel])."""
    pairs = sorted((m, i) for i, m in enumerate(table))
    keys = [m for m, _ in pairs]
    err, sels = 0, []
    for d in ds:
        j = bisect_left(keys, d)
        cands = [c for c in (j - 1, j) if 0 <= c < 4]
        best = min(cands, key=lambda c: abs(keys[c] - d))
        err += (keys[best] - d) ** 2
        sels.append(pairs[best][1])
    return err, sels


def _sub(px, wts, idxs):
    """Màu trung bình của khối con, và danh sách pixel."""
    pts = [px[i] for i in idxs if wts[i]] or [px[i] for i in idxs]
    n = len(pts)
    return tuple(sum(p[c] for p in pts) / n for c in range(3))


def _encode_rgb(px, wts):
    best = None
    for flip in (0, 1):
        groups = [[k for k in range(16) if (((k & 3) >= 2) if flip else ((k >> 2) >= 2)) == s] for s in (0, 1)]
        avg = [_sub(px, wts, g) for g in groups]
        q5 = [tuple(min(31, max(0, round(v * 31 / 255))) for v in a) for a in avg]
        diff = all(-4 <= q5[1][c] - q5[0][c] <= 3 for c in range(3))
        if diff:
            cols = [tuple((q << 3) | (q >> 2) for q in qq) for qq in q5]
        else:
            q4 = [tuple(min(15, max(0, round(v * 15 / 255))) for v in a) for a in avg]
            cols = [tuple(q * 17 for q in qq) for qq in q4]
        total, tabs, sels = 0, [], [0] * 16
        for g, col in zip(groups, cols):
            res = None
            ds = [sum(px[k][c] - col[c] for c in range(3)) / 3 for k in g]
            for t in range(8):
                e, s = _best_sel(ds, _MOD[t])
                if res is None or e < res[0]:
                    res = (e, t, s)
            total += res[0]
            tabs.append(res[1])
            for k, s in zip(g, res[2]):
                sels[k] = s
        if best is None or total < best[0]:
            best = (total, flip, diff, q5 if diff else q4, tabs, sels)
    _, flip, diff, q, tabs, sels = best
    if diff:
        b = [(q[0][c] << 3) | ((q[1][c] - q[0][c]) & 7) for c in range(3)]
    else:
        b = [(q[0][c] << 4) | q[1][c] for c in range(3)]
    b.append((tabs[0] << 5) | (tabs[1] << 2) | (int(diff) << 1) | flip)
    word = 0
    for k, s in enumerate(sels):
        word |= ((s >> 1) << (16 + k)) | ((s & 1) << k)
    return bytes(b) + word.to_bytes(4, 'big')


def _encode_alpha(al):
    lo, hi = min(al), max(al)
    if lo == hi:  # hằng: bảng 13 có modifier 0 ở chỉ số 4 → đúng với mọi cách hiểu multiplier
        return bytes([lo, (1 << 4) | 13]) + ((0b100100100100100100100100100100100100100100100100) & ((1 << 48) - 1)).to_bytes(6, 'big')
    best = None
    for t, table in enumerate(_EAC):
        pairs = sorted((m, i) for i, m in enumerate(table))
        keys = [m for m, _ in pairs]
        m0 = round((hi - lo) / (keys[-1] - keys[0]))
        for mult in {max(1, min(15, m0 + d)) for d in (-1, 0, 1)}:
            base = max(0, min(255, round((lo + hi) / 2 - (keys[0] + keys[-1]) / 2 * mult)))
            err, idx = 0, []
            for a in al:
                v = (a - base) / mult
                j = bisect_left(keys, v)
                c = min((x for x in (j - 1, j) if 0 <= x < 8), key=lambda x: abs(keys[x] - v))
                idx.append(pairs[c][1])
                err += (_c(base + keys[c] * mult) - a) ** 2
            if best is None or err < best[0]:
                best = (err, base, mult, t, idx)
    _, base, mult, t, idx = best
    bits = 0
    for k, i in enumerate(idx):
        bits |= i << (45 - 3 * k)
    return bytes([base, (mult << 4) | t]) + bits.to_bytes(6, 'big')


def encode_etc2_rgba(rgba, w, h):
    if w % 4 or h % 4 or len(rgba) != w * h * 4:
        raise ValueError('Kích thước ảnh ETC2 không hợp lệ.')
    out, cache = bytearray(), {}
    for by in range(h // 4):
        for bx in range(w // 4):
            key = b''.join(bytes(rgba[((by * 4 + y) * w + bx * 4) * 4:((by * 4 + y) * w + bx * 4 + 4) * 4]) for y in range(4))
            blk = cache.get(key)
            if blk is None:
                px, al = [None] * 16, [0] * 16
                for y in range(4):
                    for x in range(4):
                        o = (y * 4 + x) * 4
                        px[x * 4 + y] = (key[o], key[o + 1], key[o + 2])
                        al[x * 4 + y] = key[o + 3]
                blk = cache[key] = _encode_alpha(al) + _encode_rgb(px, [a > 0 for a in al])
            out += blk
    return bytes(out)


encode = encode_etc2_rgba
decode = decode_etc2_rgba
