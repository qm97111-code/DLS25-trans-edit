"""Giai đoạn B: dữ liệu cầu thủ mới đúng định dạng catalog thật, xem trước OVR/giá, tạo trọn gói có hoàn tác."""
import json, os, struct, sys, unittest, zipfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import core_editor as ce
from modules import p20_apk, p40_player_db as db, p60_patches_avatar as p60
import test_core_editor as tce

PV = {'Common': {'PlayerValues': tce.PV}}


class Pure(unittest.TestCase):
    def test_rarity_rule(self):  # đúng với toàn bộ catalog thật: <70 -> 0, 70-79 -> 1, >=80 -> 2
        self.assertEqual([db.rarity_for(r) for r in (50, 69, 70, 79, 80, 99)], [0, 0, 1, 1, 2, 2])

    def test_price_uses_integer_rating(self):  # Bernardo: OVR 82 (IRa 8222) -> game hiện 2.085; dùng 82.22 sẽ ra 2.115 (sai)
        self.assertEqual(db.player_value(82, 2, PV), 2085); self.assertEqual(db.player_value(8222 / 100, 2, PV), 2115)

    def test_ovr_for_price(self):
        for price in (800, 1965, 4000):
            r = db.ovr_for_price(price, 2, PV); self.assertLessEqual(abs(db.player_value(r, 2, PV) - price), 200)
        self.assertEqual(db.ovr_for_price(2085, 2, PV), 82)

    def test_rating_preview_matches_apply(self):
        blob, cat, prof = tce.world(); raw, off = db.parse_table(blob); form = db.read_player_form(raw, off, cat, prof, 5)
        shown = [int(v) // 10 for v in form['base']]; pos = int(form['position'].split(' - ')[0])
        before = db.rating_preview(pos, shown, cat)
        shown[0] = min(100, shown[0] + 20); after = db.rating_preview(pos, shown, cat)
        self.assertNotEqual(before, after)
        new_form = dict(form); new_form['base'] = [str(v) for v in db.stats_from_display(shown, [int(v) for v in form['base']])]
        _, new_cat, _ = db.prepare_batch(prof, cat, raw, off, {5: new_form})
        ira = new_cat['players']['5']['profile']['IRa']  # xem trước phải khớp OVR do apply tính (với phần dư đơn vị ≤ 9)
        self.assertLessEqual(abs(ira - after), 60)

    def test_rarity_follows_rating_on_edit_and_height_sync(self):
        blob, cat, prof = tce.world(); raw, off = db.parse_table(blob)
        item = cat['players']['5']; item['rarity'] = 0; item['custom_player'] = {'height_cm': 180}
        form = db.read_player_form(raw, off, cat, prof, 5); form['height'] = '190'
        form['base'] = ['1000'] * 10; form['current'] = ['1000'] * 10
        _, nc, _ = db.prepare_batch(prof, cat, raw, off, {5: form}); n = nc['players']['5']
        self.assertEqual(n['rarity'], db.rarity_for(n['rating'])); self.assertEqual(n['custom_player']['height_cm'], 190)


class T(tce.T):
    def loaded(self):
        self.ed.import_files([self.src]); self.ed.load(); return self.ed

    def test_preview_and_price_hint(self):
        ed = self.loaded(); form = ed.player_form(5); pos = int(form['position'].split(' - ')[0]); shown = [int(v) // 10 for v in form['base']]
        p = ed.preview(pos, shown); self.assertEqual(p['rating'], int(p['ovr'])); self.assertEqual(p['rarity'], db.rarity_for(p['rating']))
        self.assertEqual(p['price'], db.player_value(p['rating'], p['group'], ed.config))
        hint = ed.ovr_for_price(2085, 18); self.assertEqual(hint['rating'], 82)

    def test_create_full_with_club_card_link(self):
        orig = p60.owned_patch_library; p60.owned_patch_library = lambda d: d + b'+OWN'; self.addCleanup(setattr, p60, 'owned_patch_library', orig)  # thư viện giả trong fixture
        ed = self.loaded(); form = ed.player_form(5)
        values = {'height': '188', 'foot': '3 - Hai chân', 'card_type': '1 - Special xám', 'card_year': '2009', 'country': '8', 'position': '18 - AM · Tiền vệ tấn'}
        values = {k: v for k, v in values.items() if k in form}
        pid = ed.create_player_full(5, values, first='Neo', last='Star', club=tce.B, link_with=25)
        self.assertEqual(pid, db.CUSTOM_ID_START); self.assertEqual(ed.linked_cards(pid), [25])
        self.assertIn(pid, [r['pid'] for r in ed.native_teams[tce.B]['players']])
        res = ed.apply()
        with zipfile.ZipFile(res['apk']) as z:
            raw, off = db.parse_table(z.read(ce.PLAYERS)); cat = json.loads(z.read(ce.CATALOG))
            teams = __import__('modules.p50_transfers_sync', fromlist=['x']).read_tables(z.read(ce.NATIVE_TEAMS), z.read(ce.TEAM_LINKS))
        item = cat['players'][str(pid)]
        self.assertEqual((item['custom_player']['height_cm'], item['special_type'], item['custom_player']['edition_year']), (188, 1, 2009))
        self.assertEqual(struct.unpack_from('<H', raw, off[pid] + 174)[0], 2009); self.assertEqual(raw[off[pid] + 151], 3)
        self.assertIn(pid, [r['pid'] for r in teams[tce.B]['players']]); self.assertTrue(p20_apk.verify_apk(res['apk'])['v2'])

    def test_create_full_free_agent_and_independent(self):
        ed = self.loaded(); pid = ed.create_player_full(5, first='Free', last='Agent')
        self.assertEqual(ed.catalog['players'][str(pid)]['native_teams'], []); self.assertEqual(ed.linked_cards(pid), [])

    def test_create_full_rolls_back_cleanly(self):
        ed = self.loaded(); n, raw_len = len(ed.offsets), len(ed.raw); cat_n = len(ed.catalog['players'])
        for kwargs in ({'club': 987654}, {'link_with': 424242}, {'values': {'height': 'abc'}}):
            self.assertRaises(ValueError, ed.create_player_full, 5, first='Bad', last='One', **kwargs)
            self.assertEqual((len(ed.offsets), len(ed.raw), len(ed.catalog['players'])), (n, raw_len, cat_n))
            self.assertEqual((ed.created, ed.player_edits, ed.card_groups), (set(), {}, []))
        self.assertEqual(ed.query_players()['total'], n)


for name in [n for n in dir(tce.T) if n.startswith('test_')]:
    setattr(T, name, None)
for name in ('test_preview_and_price_hint', 'test_create_full_with_club_card_link', 'test_create_full_free_agent_and_independent', 'test_create_full_rolls_back_cleanly'):
    setattr(T, name, T.__dict__[name]) if name in T.__dict__ else None
if __name__ == '__main__': unittest.main()
