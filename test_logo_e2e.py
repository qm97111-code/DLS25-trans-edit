import io, os, struct, sys, time, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image
from modules import p65_logo as L, p10_zstd as Z
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_p65 import build_pak

def tex(w, mips, n):
    raw = bytes(n); c = Z.zstd_compress_pure(raw); return struct.pack('<4sIIHHHH', b'FTC5', n, len(c), w, w, 33, mips) + c + b'TAIL'

class T(unittest.TestCase):
    def test_bridges_real(self):  # không mock: p60.zstd / p65.zstd -> p10; p65 -> p30
        from modules import p60_patches_avatar as p60, p30_etc2
        data = (b'abc' * 5000) + os.urandom(2000)
        for bridge in (p60.zstd, L.zstd):
            c = bridge(data, False, 0, 3); self.assertIsInstance(c, bytes)
            self.assertEqual(bridge(c, True, len(data)), data)
            self.assertEqual(Z.zstd_decompress_pure(c), data)
        self.assertEqual(len(p30_etc2.encode_etc2_rgba(bytes(64), 4, 4)), 16)
        self.assertEqual(len(L._enc()(bytes(64), 4, 4)), 16); self.assertEqual(len(L._dec()(bytes(16), 4, 4)), 64)
    def test_e2e(self):  # p65 + p60.zstd -> p10 + p30 thật
        pak = build_pak({'t3.ftc': tex(256, 9, 87408), 't3_thumb.ftc': tex(64, 7, 5488)})
        im = Image.new('RGBA', (256, 256), (0, 0, 0, 0))
        for y in range(40, 216):
            for x in range(60, 200): im.putpixel((x, y), (30 + x // 2, 120, 220 - y // 2, 255))
        b = io.BytesIO(); im.save(b, 'PNG'); t = time.time()
        out = L.replace_team_logo(pak, 3, b.getvalue()); print('encode s=%.1f' % (time.time() - t))
        dec = L.decode_texture(L.logo_textures(out)[3])
        d = [abs(a - c) for p, q in zip(im.getdata(), dec.getdata()) if p[3] for a, c in zip(p[:3], q[:3])]
        self.assertLess(sum(d) / len(d), 6); self.assertEqual(dec.getpixel((0, 0))[3], 0); self.assertEqual(dec.getpixel((100, 100))[3], 255)
if __name__ == '__main__': unittest.main()
