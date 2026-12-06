import hashlib, io, os, struct, sys, tempfile, unittest, zipfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from modules import p19_apk_key as p19, p20_apk as p20
KS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'assets', 'signing', 'debug.keystore')

def make_apk(path):
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('AndroidManifest.xml', b'M' * 1000, zipfile.ZIP_DEFLATED)
        z.writestr('lib/arm64-v8a/libx.so', os.urandom(5000), zipfile.ZIP_STORED)
        z.writestr('assets/a.bin', os.urandom(300000), zipfile.ZIP_STORED)
        z.writestr('assets/d/', b'')
        z.writestr('classes.dex', os.urandom(3 << 20), zipfile.ZIP_DEFLATED)
        z.writestr('META-INF/CERT.RSA', b'old'); z.writestr('META-INF/CERT.SF', b'old'); z.writestr('META-INF/MANIFEST.MF', b'old')

class T(unittest.TestCase):
    def test_roundtrip_sign_verify(self):
        key = p19.load_keystore(open(KS, 'rb').read(), b'android')
        with tempfile.TemporaryDirectory() as d:
            src, out = os.path.join(d, 's.apk'), os.path.join(d, 'o.apk'); make_apk(src)
            p20.rewrite_apk(src, out, {'assets/a.bin': b'new' * 100, 'assets/new.webp': b'RIFFxxxxWEBP'}, key)
            with zipfile.ZipFile(out) as z, zipfile.ZipFile(src) as s:
                self.assertIsNone(z.testzip())
                self.assertEqual(z.read('assets/a.bin'), b'new' * 100); self.assertEqual(z.read('assets/new.webp'), b'RIFFxxxxWEBP')
                self.assertEqual(z.read('classes.dex'), s.read('classes.dex'))
                self.assertFalse([n for n in z.namelist() if n.startswith('META-INF/')])
                for i in z.infolist():
                    if i.compress_type == 0 and i.file_size:  # căn chỉnh
                        with open(out, 'rb') as f:
                            f.seek(i.header_offset + 26); n, m = struct.unpack('<HH', f.read(4))
                        off = i.header_offset + 30 + n + m
                        self.assertEqual(off % (16384 if i.filename.endswith('.so') else 4), 0, i.filename)
            r = p20.verify_apk(out); self.assertTrue(r['v2'] and r['v3'])
            with open(out, 'r+b') as f:  # sửa 1 byte -> phải fail
                f.seek(100); b = f.read(1); f.seek(100); f.write(bytes([b[0] ^ 1]))
            self.assertRaises(ValueError, p20.verify_apk, out)
            self.assertRaises(ValueError, p20.rewrite_apk, src, src, {}, key)

    def test_so_align_default_16k(self):
        with tempfile.TemporaryDirectory() as d:
            src, out = os.path.join(d, 's.apk'), os.path.join(d, 'o.apk'); make_apk(src)
            p20.rewrite_apk(src, out, {}, None)
            with zipfile.ZipFile(out) as z, open(out, 'rb') as f:
                i = z.getinfo('lib/arm64-v8a/libx.so'); f.seek(i.header_offset + 26); n, m = struct.unpack('<HH', f.read(4))
                self.assertEqual((i.header_offset + 30 + n + m) % 16384, 0)

    def test_so_align_option(self):
        with tempfile.TemporaryDirectory() as d:
            src, out = os.path.join(d, 's.apk'), os.path.join(d, 'o.apk'); make_apk(src)
            p20.rewrite_apk(src, out, {}, None, so_align=4096)
            with zipfile.ZipFile(out) as z, open(out, 'rb') as f:
                i = z.getinfo('lib/arm64-v8a/libx.so'); f.seek(i.header_offset + 26); n, m = struct.unpack('<HH', f.read(4))
                self.assertEqual((i.header_offset + 30 + n + m) % 4096, 0)

    def test_independent_digest_and_signature(self):  # tính lại độc lập + cryptography
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding
        from cryptography.x509 import load_der_x509_certificate
        key = p19.load_keystore(open(KS, 'rb').read(), b'android')
        with tempfile.TemporaryDirectory() as d:
            src, out = os.path.join(d, 's.apk'), os.path.join(d, 'o.apk'); make_apk(src)
            p20.rewrite_apk(src, out, {}, key); data = open(out, 'rb').read()
            e = data.rfind(b'PK\x05\x06'); cd_size, cd_off = struct.unpack_from('<II', data, e + 12)
            bsz = struct.unpack_from('<Q', data, cd_off - 24)[0]; start = cd_off - bsz - 8
            ee = bytearray(data[e:]); struct.pack_into('<I', ee, 16, start)
            secs = [data[:start], data[cd_off:e], bytes(ee)]; ch = []
            for s in secs:
                for i in range(0, len(s), 1 << 20):
                    c = s[i:i + (1 << 20)]; ch.append(hashlib.sha256(b'\xa5' + struct.pack('<I', len(c)) + c).digest())
            top = hashlib.sha256(b'\x5a' + struct.pack('<I', len(ch)) + b''.join(ch)).digest()
            blk = data[start + 8:cd_off - 24]; self.assertEqual(struct.unpack_from('<I', blk, 8)[0], p20.ID_V2)
            v2 = blk[12:struct.unpack_from('<Q', blk, 0)[0] + 8]
            u = lambda b, p: (b[p + 4:p + 4 + struct.unpack_from('<I', b, p)[0]], p + 4 + struct.unpack_from('<I', b, p)[0])
            signers, _ = u(v2, 0); signer, _ = u(signers, 0); signed, p = u(signer, 0); sigs, p = u(signer, p); spki, _ = u(signer, p)
            self.assertIn(top, signed)
            sig = u(u(sigs, 0)[0], 4)[0]
            cert = load_der_x509_certificate(key.cert_der)
            cert.public_key().verify(sig, signed, padding.PKCS1v15(), hashes.SHA256())
            self.assertEqual(spki, key.spki_der)
if __name__ == '__main__': unittest.main()
