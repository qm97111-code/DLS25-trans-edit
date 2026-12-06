import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from modules import p19_apk_key as k
KS = os.environ.get('DLS_KEYSTORE', os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'assets', 'signing', 'debug.keystore'))

class T(unittest.TestCase):
    def test_aes_vector(self):  # FIPS-197 C.3 (AES-256) qua CBC IV=0 + padding giả
        key = bytes(range(32)); pt = bytes.fromhex('00112233445566778899aabbccddeeff')
        ct = bytes.fromhex('8ea2b7ca516745bfeafc49904b496089')
        rk, r = k._expand(key); self.assertEqual(k._decrypt_block(ct, rk, r), pt)
    def test_keystore(self):
        key = k.load_keystore(open(KS, 'rb').read(), b'android')
        self.assertEqual(key.size, 256); sig = key.sign(b'abc'); self.assertTrue(key.verify(b'abc', sig))
        self.assertRaises(ValueError, k.load_keystore, open(KS, 'rb').read(), b'wrong')
        try:
            from cryptography.hazmat.primitives.serialization import pkcs12, Encoding, PublicFormat
            from cryptography.hazmat.primitives import hashes
            from cryptography.hazmat.primitives.asymmetric import padding
            pk, cert, _ = pkcs12.load_key_and_certificates(open(KS, 'rb').read(), b'android')
            self.assertEqual(pk.private_numbers().public_numbers.n, key.n)
            self.assertEqual(cert.public_bytes(Encoding.DER), key.cert_der)
            self.assertEqual(cert.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo), key.spki_der)
            self.assertEqual(pk.sign(b'abc', padding.PKCS1v15(), hashes.SHA256()), sig)
        except ImportError:
            pass
if __name__ == '__main__': unittest.main()
