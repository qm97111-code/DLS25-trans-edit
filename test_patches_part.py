import copy, hashlib, json, os, struct, sys, unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from modules import p60_patches_avatar as m


def fake_zstd(data, decompress=False, expected=0, level=3):
    return bytes(data)  # chỉ để thử logic bố cục; zstd thật nằm ở p10


def make_text_pak(keys, values):
    """text.pak tối thiểu: 1 thư mục, 2 mục (dlsteamnames.xlc nén 'zstd' + một mục dữ liệu phía sau)."""
    kb = ('\0'.join(keys) + '\0').encode('utf-16le')
    raw = bytearray(152) + kb
    struct.pack_into('<4sIII', raw, 0, b'FTTL', 0, 0, 16)
    struct.pack_into('<III', raw, 16, len(keys), 0, len(kb))
    for i in range(15):
        block = ('\0'.join(values) + '\0').encode('utf-16le')
        struct.pack_into('<I', raw, 32 + 8 * i, len(block)); raw += block
    struct.pack_into('<I', raw, 20, len(raw))
    names = b'dlsteamnames.xlc\0other.bin\0'
    start = 16 + 20 + 2 * 24 + len(names)
    tail = b'TAILDATA'
    pak = bytearray(struct.pack('<4I', m.PAK_MAGIC, 1, 2, len(names))) + bytes(20)
    pak += struct.pack('<6I', 0, len(raw), start, 2, 0, len(raw))
    pak += struct.pack('<6I', 17, len(tail), start + len(raw), 0, 0, 0)
    return bytes(pak + names + raw + tail), len(raw)


class PatchTests(unittest.TestCase):
    def setUp(self):
        self._z = m.zstd; m.zstd = fake_zstd
        self.addCleanup(setattr, m, 'zstd', self._z)

    def test_avatar_pack_roundtrip(self):
        empty = struct.pack('<4I5I', m.PAK_MAGIC, 1, 0, 0, 0, 0, 0, 0, 0)
        pak = m.patch_pack(empty, {7: b'A' * 100, 12: b'B' * 50})
        slots = m.image_slots(pak, {7, 12, 99})
        self.assertEqual(sorted(slots), [7, 12])
        new = m.replace_existing(pak, {7: b'C' * 60})
        _, start, cap = m.image_slots(new, {7})[7]
        self.assertEqual(new[start:start + 60], b'C' * 60)
        self.assertEqual(len(new), len(pak))
        with self.assertRaises(ValueError): m.replace_existing(pak, {7: b'D' * 5000})
        with self.assertRaises(ValueError): m.replace_existing(pak, {99: b'x'})
        self.assertEqual(sorted(m.image_slots(m.replace_existing(pak, {99: b'x'}, require_all=False), {7, 12})), [7, 12])
        with self.assertRaises(ValueError): m.image_slots(b'\0' * 64, {1})

    def test_photo_override_plan(self):
        cfg = {'Common': {'PlayerPhotos': {'Enabled': True, 'PhotoOverrides': [{'ID': 7, 'Version': 2}]}}}
        new, paths = m.photo_override_plan(cfg, {7, 8}, lambda p: p != 'files/7_3.webp')
        self.assertEqual(paths, {7: 'files/7_4.webp', 8: 'files/8_1.webp'})
        self.assertEqual({o['ID']: o['Version'] for o in new['Common']['PlayerPhotos']['PhotoOverrides']}, {7: 4, 8: 1})
        self.assertEqual(cfg['Common']['PlayerPhotos']['PhotoOverrides'], [{'ID': 7, 'Version': 2}])
        cfg['Common']['PlayerPhotos']['Enabled'] = False
        with self.assertRaises(ValueError): m.photo_override_plan(cfg, {1}, lambda p: True)

    def test_team_names(self):
        keys = ['TXT_TEAMNAMEABBR_7', 'TXT_TEAMNAMELONG_7']
        pak, size = make_text_pak(keys, ['ABC', 'Câu lạc bộ ABC'])
        self.assertEqual(m.team_abbreviations(pak), {'7': 'ABC'})
        out = m.rename_team_text(pak, 7, 'Đội Mới Rất Dài Tên')
        self.assertTrue(out.endswith(b'TAILDATA'))
        _, _, raw, k, start, off, csize = m._text_read(out)
        self.assertIn('Đội Mới Rất Dài Tên'.encode('utf-16le'), raw)
        out2 = m.rename_team_text(out, 7, 'XYZ', abbreviated=True)
        self.assertEqual(m.team_abbreviations(out2), {'7': 'XYZ'})
        # mục phía sau được dời đúng offset
        index = 16 + 20
        tail_off = struct.unpack_from('<I', out2, index + 24 + 8)[0]
        self.assertEqual(out2[tail_off:tail_off + 8], b'TAILDATA')
        for bad in ('', '  ', 'a\0b', 'x' * 41):
            with self.assertRaises(ValueError): m.rename_team_text(pak, 7, bad)
        with self.assertRaises(ValueError): m.rename_team_text(pak, 8, 'Zed')

    def test_difficulty_config(self):
        cfg = {'Common': {'ProfileDifficulty': {'LeagueRange': [[1, 2]] * 8, 'ModeAdjust': [1, 5, 3]},
                          'ScenarioInfo': {'Procedural': {'DifficultyChance': {'Easy': 10, 'Medium': 20, 'Hard': 30, 'VeryHard': 40}}}}}
        out = json.loads(m.difficulty_patch_config(json.dumps(cfg)))['Common']
        self.assertEqual(out['ProfileDifficulty']['LeagueRange'], [[2, 2]] * 8)
        self.assertEqual(out['ProfileDifficulty']['ModeAdjust'], [5, 5, 5])
        self.assertEqual(out['ScenarioInfo']['Procedural']['DifficultyChance'], {'Easy': 0, 'Medium': 0, 'Hard': 0, 'VeryHard': 100})
        cfg['Common']['ProfileDifficulty']['LeagueRange'] = [[1, 2]]
        with self.assertRaises(ValueError): m.difficulty_patch_config(json.dumps(cfg))

    def test_roster_dex_payload(self):
        with open(m.DEX_PAYLOAD, 'rb') as f:
            payload = f.read()
        self.assertEqual(hashlib.sha256(payload).hexdigest(), m.DEX_PATCHED)
        self.assertEqual(m.roster_patch_dex(payload), payload)  # idempotent
        with self.assertRaises(ValueError): m.roster_patch_dex(b'dex\n' + bytes(100))
        with self.assertRaises(ValueError): m.roster_patch_dex(payload + b'x')

    def test_binary_patches_refuse_other_builds(self):
        blank = bytes(0x700000)
        for fn in (m.owned_patch_library, m.career_patch_library, m.commentary_patch_library, m.commentary_verify):
            args = (blank, {}) if fn is m.commentary_patch_library else (blank,)
            with self.assertRaises(ValueError, msg=fn.__name__): fn(*args)
        with self.assertRaises(ValueError): m.stamina_patch_dex(b'dex\n' + bytes(0x30000))
        with self.assertRaises(ValueError): m.stamina_patch_dex(b'xx')


if __name__ == '__main__':
    unittest.main()
