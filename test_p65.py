import io, os, struct, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image
from modules import p65_logo as L

_FAKE = lambda data, decompress=False, expected=0, level=9: bytes(data)  # chỉ dùng trong lớp T này
enc = lambda rgba, w, h: bytes([rgba[0] & 255]) * (w * h)  # ETC2 RGBA8 giả: 1 byte/pixel
def tex(w, mips, raw_len, tail):
    raw = bytes(raw_len); return struct.pack('<4sIIHHHH', b'FTC5', raw_len, 0, w, w, 33, mips) + raw + tail
def build_pak(textures):
    names = list(textures); strings = b''.join(n.encode() + b'\0' for n in names)
    hdr, idx = 16, 24 * len(names); base = hdr + idx + len(strings)
    body, rows, so, off = b'', b'', 0, base
    for n in names:
        t = textures[n]; rows += struct.pack('<6I', so, len(t), off, 0, 0, 0); so += len(n) + 1; off += len(t); body += t
    return struct.pack('<4I', L.PAK_MAGIC, 0, len(names), len(strings)) + rows + strings + body

class T(unittest.TestCase):
    def setUp(self):
        old = L.zstd; L.zstd = _FAKE; self.addCleanup(setattr, L, 'zstd', old)
    def pak(self):
        def full(w, m, n):  # compressed = uncompressed (zstd giả) + đuôi dự phòng 8 byte
            raw = n; t = struct.pack('<4sIIHHHH', b'FTC5', raw, raw, w, w, 33, m) + bytes(raw) + b'TAILTAIL'; return t
        return build_pak({'t7.ftc': full(256, 9, 87408), 't7_thumb.ftc': full(64, 7, 5488), 't8.ftc': full(256, 9, 87408), 't8_thumb.ftc': full(64, 7, 5488)})
    def test_replace(self):
        pak = self.pak(); before = L.logo_textures(pak)
        img = io.BytesIO(); Image.new('RGBA', (300, 200), (200, 10, 10, 255)).save(img, 'PNG')
        out = L.replace_team_logo(pak, 7, img.getvalue(), encoder=enc)
        after = L.logo_textures(out)
        self.assertEqual(after[8], before[8])               # đội khác không đổi
        self.assertNotEqual(after[7], before[7]); self.assertTrue(after[7].endswith(b'TAILTAIL'))
        m, size, packed, w, h, fmt, mips = struct.unpack_from('<4sIIHHHH', after[7]); self.assertEqual((size, w, mips), (87408, 256, 9))
        self.assertEqual(len(L.logo_textures(out)), 2)
    def test_errors(self):
        img = io.BytesIO(); Image.new('RGBA', (8, 8)).save(img, 'PNG')
        self.assertRaises(ValueError, L.replace_team_logo, self.pak(), 99, img.getvalue(), enc)
        self.assertRaises(ValueError, L.replace_team_logo, b'x' * 40, 7, img.getvalue(), enc)
        self.assertRaises(ValueError, L.replace_team_logo, self.pak(), 7, img.getvalue(), lambda *a: b'short')
    def test_decode(self):
        pak = self.pak(); im = L.decode_texture(L.logo_textures(pak)[7], decoder=lambda raw, w, h: bytes(w * h * 4))
        self.assertEqual(im.size, (256, 256))
if __name__ == '__main__': unittest.main()
