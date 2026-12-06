import math, os, sys, time, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from modules import p30_etc2 as E
def img(w=64, h=64):
    b = bytearray()
    for y in range(h):
        for x in range(w):
            inside = (x - 32) ** 2 + (y - 32) ** 2 < 600
            b += bytes((x * 4 % 256, y * 4 % 256, 128, 255 if inside else (0 if x < 8 else 90)))
    return bytes(b)
class T(unittest.TestCase):
    def test_roundtrip_quality(self):
        src = img(); t = time.time(); enc = E.encode_etc2_rgba(src, 64, 64); self.assertEqual(len(enc), 64 * 64)
        dec = E.decode_etc2_rgba(enc, 64, 64); self.assertEqual(len(dec), len(src))
        se = n = ae = 0
        for i in range(0, len(src), 4):
            if src[i + 3] == 0: continue
            se += sum((src[i + c] - dec[i + c]) ** 2 for c in range(3)); n += 3
        psnr = 10 * math.log10(255 ** 2 / (se / n)); self.assertGreater(psnr, 28, psnr)
        alpha_err = max(abs(src[i] - dec[i]) for i in range(3, len(src), 4)); self.assertLessEqual(alpha_err, 12)
    def test_solid_exact(self):
        src = bytes((10, 200, 30, 255)) * 16; dec = E.decode_etc2_rgba(E.encode_etc2_rgba(src, 4, 4), 4, 4)
        self.assertEqual(dec[3::4], bytes([255]) * 16); self.assertTrue(all(abs(dec[i] - src[i]) <= 6 for i in range(64) if i % 4 != 3))
    def test_alpha_const_and_zero(self):
        for a in (0, 255, 77):
            d = E.decode_etc2_rgba(E.encode_etc2_rgba(bytes((1, 2, 3, a)) * 16, 4, 4), 4, 4); self.assertEqual(set(d[3::4]), {a})
    def test_T_H_modes_handcrafted(self):  # giá trị tính tay theo spec
        word = 0
        for k in range(16): word |= (((k % 4) >> 1) << (16 + k)) | (((k % 4) & 1) << k)
        sel = word.to_bytes(4, 'big')
        T = E._rgb_block(bytes([0b11111001, 0x25, 0x7A, 0x37]) + sel)
        self.assertEqual(E._mode(0b11111001, 0x25, 0x7A, 0x37), 'T')
        exp = [(221, 34, 85), (135, 186, 67), (119, 170, 51), (103, 154, 35)]
        self.assertEqual(T, [exp[k % 4] for k in range(16)])
        H = E._rgb_block(bytes([0b01010011, 0b11111001, 0b10110101, 0xA7]) + sel)
        self.assertEqual(E._mode(0b01010011, 0b11111001, 0b10110101, 0xA7), 'H')
        exp = [(234, 183, 251), (106, 55, 123), (166, 251, 132), (38, 123, 4)]
        self.assertEqual(H, [exp[k % 4] for k in range(16)])
        self.assertEqual(E._mode(0, 0, 0, 0), 'I'); self.assertEqual(E._mode(0, 0, 0, 2), 'D')
        self.assertEqual(E._mode(0, 0, 0b11111001, 2), 'P')
    def test_bad(self): self.assertRaises(ValueError, E.encode_etc2_rgba, b'x', 4, 4)
if __name__ == '__main__': unittest.main()
