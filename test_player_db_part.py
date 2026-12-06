import copy, os, struct, sys, unittest, zlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from modules import p40_player_db as db
from modules.countries import COUNTRIES

NOSYNC = lambda profile, previous: None


def make_table(pids):
    raw = bytearray(struct.pack('<III', db.TABLE_VERSION, db.TABLE_KIND, len(pids)))
    for n, pid in enumerate(pids):
        rec = bytearray(db.RECORD_SIZE)
        db.set_name(rec, 0, 32, 'An%d' % pid); db.set_name(rec, 32, 48, 'Nguyễn')
        struct.pack_into('<H', rec, 112, pid); struct.pack_into('<H', rec, 116, 11)
        struct.pack_into('<H', rec, 142, 180); rec[146] = rec[147] = 19; rec[151] = 1
        stats = [100 + 10 * i + n for i in range(10)]
        for slot, index in enumerate(db.NATIVE_ORDER):
            struct.pack_into('<H', rec, 152 + slot * 2, stats[index])
        raw += rec
    return zlib.compress(bytes(raw))


def make_world():
    pids = [5, 7, 9]
    blob = make_table(pids)
    raw, offsets = db.parse_table(blob)
    cat = {'rating_weights': [[1000] * 10, [2000] * 10], 'rating_bias': 0, 'players': {}}
    prof = {'Prf': {'PrPs': {'PrPl': []}, 'DrT': {'Man': {'LU': [5]}}}}
    for pid in pids:
        stats = db.native_stats(raw, offsets[pid])
        ira = db.calculate_rating(stats, 3, cat)
        p = {'PSt': stats, 'FSt': [0] * 10, 'IRa': ira, 'PGP': 3}
        cat['players'][str(pid)] = {'name': 'An%d Nguyễn' % pid, 'position': 19, 'position_group': 3,
                                    'foot': 1, 'special_type': 0, 'rating': ira // 100, 'profile': copy.deepcopy(p),
                                    'native_teams': [1]}
    prof['Prf']['PrPs']['PrPl'].append({'PID': 5, 'PPt': [1], **copy.deepcopy(cat['players']['5']['profile'])})
    return blob, raw, offsets, cat, prof


class PlayerDbTests(unittest.TestCase):
    def setUp(self):
        self.blob, self.raw, self.offsets, self.cat, self.prof = make_world()

    def test_table_roundtrip_and_errors(self):
        raw, offsets = db.parse_table(db.build_table(self.raw))
        self.assertEqual(raw, self.raw); self.assertEqual(sorted(offsets), [5, 7, 9])
        for bad in (zlib.compress(b'x' * 5), zlib.compress(struct.pack('<III', 1, 10, 0))):
            with self.assertRaises(ValueError): db.parse_table(bad)

    def test_unchanged_form_is_noop(self):
        for pid in (5, 7):
            form = db.read_player_form(self.raw, self.offsets, self.cat, self.prof, pid, COUNTRIES)
            p2, c2, new = db.prepare(self.prof, self.cat, self.raw, self.offsets, pid, form, NOSYNC)
            self.assertEqual(zlib.decompress(new), bytes(self.raw), pid)
            self.assertEqual(c2, self.cat); self.assertEqual(p2, self.prof)

    def test_edit_owned(self):
        form = db.read_player_form(self.raw, self.offsets, self.cat, self.prof, 5)
        form.update(first='Bình', height='190', position='0 - GK', foot='0', socks='1', body='2', beard='3', hair='7',
                    face='4', hair_color='2', country='20 - X')
        form['base'] = ['500'] * 10; form['current'] = ['510'] * 10
        p2, c2, new = db.prepare(self.prof, self.cat, self.raw, self.offsets, 5, form, NOSYNC)
        raw2, off2 = db.parse_table(new); o = off2[5]
        self.assertEqual(db.read_name(raw2, o, 32), 'Bình')
        self.assertEqual(db.native_stats(raw2, o), [500] * 10)
        self.assertEqual((raw2[o + 146], raw2[o + 147], raw2[o + 151], raw2[o + 173] & 3, raw2[o + 125]), (0, 0, 0, 1, 3))
        self.assertEqual(db.body_type(struct.unpack_from('<I', raw2, o + 176)[0]), 2)
        self.assertEqual(struct.unpack_from('<HHHHH', raw2, o + 116)[0], 20)
        card = p2['Prf']['PrPs']['PrPl'][0]
        self.assertEqual(card['PSt'], [510] * 10)
        self.assertEqual(card['IRa'], db.calculate_rating([500] * 10, 0, self.cat))
        self.assertEqual(c2['players']['5']['position_group'], 0)
        self.assertEqual(self.cat['players']['5']['position'], 19, 'bản gốc không bị đổi')

    def test_edit_not_owned_changes_base_only(self):
        form = db.read_player_form(self.raw, self.offsets, self.cat, self.prof, 7)
        form['base'][0] = '999'
        p2, c2, new = db.prepare(self.prof, self.cat, self.raw, self.offsets, 7, form, NOSYNC)
        raw2, off2 = db.parse_table(new)
        self.assertEqual(db.native_stats(raw2, off2[7])[0], 999)
        self.assertEqual(p2['Prf']['PrPs']['PrPl'], self.prof['Prf']['PrPs']['PrPl'])

    def test_card_type(self):
        form = db.read_player_form(self.raw, self.offsets, self.cat, self.prof, 7)
        form.update(card_type='2 - Special tím', card_year='2020')
        _, c2, new = db.prepare(self.prof, self.cat, self.raw, self.offsets, 7, form, NOSYNC)
        raw2, off2 = db.parse_table(new); o = off2[7]
        self.assertEqual(struct.unpack_from('<H', raw2, o + 186)[0], 2)
        self.assertEqual(struct.unpack_from('<H', raw2, o + 174)[0], 2020)
        self.assertTrue(struct.unpack_from('<I', raw2, o + 176)[0] & 0x8000)
        form['card_year'] = '1800'
        with self.assertRaises(ValueError): db.prepare(self.prof, self.cat, self.raw, self.offsets, 7, form, NOSYNC)

    def test_invalid_inputs(self):
        base = db.read_player_form(self.raw, self.offsets, self.cat, self.prof, 5)
        cases = [('first', '  '), ('height', '300'), ('foot', '9'), ('face', '99'), ('hair', '40'),
                 ('hair_color', '50'), ('beard', '50'), ('position', '9'), ('height', 'abc'), ('first', 'x' * 20)]
        for key, bad in cases:
            form = dict(base); form[key] = bad
            with self.assertRaises(ValueError, msg=key):
                db.prepare(self.prof, self.cat, self.raw, self.offsets, 5, form, NOSYNC)
        form = dict(base); form['base'] = ['1001'] + base['base'][1:]
        with self.assertRaises(ValueError): db.prepare(self.prof, self.cat, self.raw, self.offsets, 5, form, NOSYNC)
        with self.assertRaises(ValueError): db.prepare(self.prof, self.cat, self.raw, self.offsets, 1234, base, NOSYNC)

    def test_list_players(self):
        self.assertEqual([p for p, _ in db.list_players(self.raw, self.offsets, self.cat, self.prof)], [5, 7, 9])
        self.assertEqual([p for p, _ in db.list_players(self.raw, self.offsets, self.cat, self.prof, owned_only=True)], [5])
        self.assertEqual([p for p, _ in db.list_players(self.raw, self.offsets, self.cat, self.prof, 'nguyen an7')], [])
        self.assertEqual([p for p, _ in db.list_players(self.raw, self.offsets, self.cat, self.prof, 'NGUYEN')], [5, 7, 9])
        self.assertEqual(db.search_text('Đặng Nguyễn'), 'dang nguyen')


if __name__ == '__main__':
    unittest.main()
