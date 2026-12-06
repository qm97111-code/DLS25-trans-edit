import glob, os, shutil, subprocess, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from modules import p10_zstd as Z
JS = """const z=require('zlib'),fs=require('fs');const k=process.argv[1];
fs.writeFileSync(k+'.out',z.zstdDecompressSync(fs.readFileSync(k)))"""

def _raw_a(): return b'player team goal pass shoot league cup ' * 12
def _raw_b():
    x, out, al = 12345, [], b'abcdefghijklmnopqrstu'
    for _ in range(300):
        x = (x * 1103515245 + 12345) & 0x7FFFFFFF; out.append(al[(x >> 16) % 21])
    s = bytes(out); return s + s + b'tail'
EMBEDDED = ((bytes.fromhex('28b52ffd60d4008501007402706c61796572207465616d20676f616c20706173732073686f6f74206c6561677565206375702001005755aa7a02'), _raw_a), (bytes.fromhex('28b52ffd605c0155060006d32f0fc07799a448369184ca95340000e0172a002b002a00601b550579f33fe118439be9b21a143b0239a323fbc70f9ae18821c254595895a64064924e809999dc1001f9304034a07294737d53b9f3cb9b3c6d1e300390635dd769173cd221c99453743422040a93b482d3947ee210b7ca082cd607c0324819c5f4454258663f5a54243dbd7444babdca9099b8b40ccdc3ce5cb7b1460745eb8f77e3df19797836387797aff35ac001400262c0a58823b70872998cb741f75df8c58ae6be03d2f801002c292fea9a02'), _raw_b))  # tạo bằng zstd của Node (mức 3 và 19)

class T(unittest.TestCase):
    def test_embedded_node_vectors(self):  # luôn chạy, kể cả khi không có /tmp/vec
        for comp, raw in EMBEDDED:
            self.assertEqual(Z.zstd_decompress_pure(comp), raw())
            self.assertEqual(Z.zstd_decompress(comp, len(raw())), raw())
    def test_vs_node(self):
        d = os.environ.get('ZSTD_VECTORS', '/tmp/vec')
        files = sorted(glob.glob(d + '/v*.zst'))
        if not files: self.skipTest('Không có vector (tạo bằng Node zlib.zstdCompressSync).')
        for f in files:
            self.assertEqual(Z.zstd_decompress_pure(open(f, 'rb').read()), open(f[:-4] + '.raw', 'rb').read(), f)
    def test_roundtrip_and_node(self):
        data = [b'', b'a', b'a' * 1000, os.urandom(300000), (b'abc' * 50000)[:140000] + os.urandom(10)]
        for x in data:
            c = Z.zstd_compress_pure(x); self.assertEqual(Z.zstd_decompress_pure(c), x)
            if shutil.which('node'):
                with tempfile.TemporaryDirectory() as t:
                    p = os.path.join(t, 'a.zst'); open(p, 'wb').write(c)
                    subprocess.run(['node', '-e', JS, p], check=True)
                    self.assertEqual(open(p + '.out', 'rb').read(), x)
    def test_errors(self):
        for bad in (b'xxxx', b'\x28\xb5\x2f\xfd', b'\x28\xb5\x2f\xfd\x00\x00'):
            self.assertRaises(ValueError, Z.zstd_decompress_pure, bad)
        self.assertEqual(Z.xxh if False else Z._xxh64(b''), 0xEF46DB3751D8E999)
        self.assertEqual(Z._xxh64(b'abc'), 0x44BC2CF5AD770999)
if __name__ == '__main__': unittest.main()
