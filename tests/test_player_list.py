import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import core_editor as ce
from modules import p40_player_db as db
import test_core_editor as tce


class Values(unittest.TestCase):
    def test_price_matches_game(self):  # giá quan sát trong game: (OVR, nhóm vị trí) -> giá
        for ovr, group, price in ((71, 2, 800), (82, 2, 2085), (80, 3, 1965), (80, 1, 1690), (80, 2, 1800)):
            self.assertEqual(db.player_value(ovr, group, {'Common': {'PlayerValues': tce.PV}}), price, (ovr, group))
        pv = {'Common': {'PlayerValues': tce.PV}}
        self.assertEqual(db.player_value(10, 2, pv), 60); self.assertEqual(db.player_value(100, 3, pv), 6250); self.assertEqual(db.player_value(120, 0, pv), 4600)
        self.assertEqual(db.player_value(80, 2, {}), 0)

    def test_page_window(self):
        self.assertEqual(ce.page_window(1, 1), [1]); self.assertEqual(ce.page_window(1, 10), [1, 2, 3, None, 10])
        self.assertEqual(ce.page_window(5, 10), [1, None, 3, 4, 5, 6, 7, None, 10]); self.assertEqual(ce.page_window(10, 10), [1, None, 8, 9, 10])
        self.assertEqual(ce.page_window(3, 5), [1, 2, 3, 4, 5])


class T(tce.T):
    def loaded(self):
        self.ed.import_files([self.src]); self.ed.load(); return self.ed

    def test_pagination_covers_everything_once(self):
        ed = self.loaded(); first = ed.query_players(per_page=10); n = len(PIDS_)
        self.assertEqual((first['total'], first['pages'], first['page']), (n, 5, 1))
        seen = [r['pid'] for p in range(1, first['pages'] + 1) for r in ed.query_players(per_page=10, page=p)['rows']]
        self.assertEqual(sorted(seen), sorted(PIDS_)); self.assertEqual(len(seen), len(set(seen)))
        self.assertEqual(ed.query_players(per_page=10, page=99)['page'], 5); self.assertEqual(ed.query_players(per_page=10, page=0)['page'], 1)
        self.assertEqual(len(ed.query_players()['rows']), n)  # mặc định 100/trang: gọn trong 1 trang

    def test_sorting(self):
        ed = self.loaded(); q = lambda s: ed.query_players(sort=s)['rows']
        self.assertEqual([r['pid'] for r in q('none')], sorted(PIDS_))
        for sort, key, rev in (('ovr_desc', 'ovr_f', True), ('ovr_asc', 'ovr_f', False), ('price_desc', 'price', True), ('price_asc', 'price', False), ('name_asc', 'nname', False), ('name_desc', 'nname', True), ('pos_asc', 'pos', False), ('pos_desc', 'pos', True)):
            vals = [r[key] for r in q(sort)]; self.assertEqual(vals, sorted(vals, reverse=rev), sort)
        self.assertRaises(ValueError, ed.query_players, sort='bogus')
        row = q('none')[0]; item = ed.catalog['players'][str(row['pid'])]
        self.assertEqual(row['price'], db.player_value(item['profile']['IRa'] / 100, item['position_group'], ed.config))

    def test_search_owned_and_team(self):
        ed = self.loaded(); one = ed.query_players('an5')['rows']; self.assertIn(5, [r['pid'] for r in one])
        self.assertEqual([r['pid'] for r in ed.query_players('12427' if False else '5 nguyen')['rows'] if r['pid'] == 5], [5])  # nhiều từ, không phân biệt dấu
        self.assertEqual({r['pid'] for r in ed.query_players('alpha')['rows']}, {p for p in PIDS_ if p < 20})
        self.assertEqual(ed.query_players('', True)['total'], 17); self.assertEqual(ed.query_players('zzzz')['total'], 0)
        self.assertEqual(ed.query_players('zzzz')['pages'], 1)

    def test_index_refreshes_after_transfer_and_team_rename(self):
        ed = self.loaded(); self.assertIn('Alpha', [r['team'] for r in ed.query_players('an5')['rows'] if r['pid'] == 5][0])
        ed.transfer(5, tce.A, tce.B)
        self.assertIn('Beta', [r['team'] for r in ed.query_players('an5')['rows'] if r['pid'] == 5][0])


PIDS_ = tce.PIDS
for name in [n for n in dir(tce.T) if n.startswith('test_')]:
    setattr(T, name, None)
for name in ('test_pagination_covers_everything_once', 'test_sorting', 'test_search_owned_and_team', 'test_index_refreshes_after_transfer_and_team_rename'):
    setattr(T, name, T.__dict__[name]) if name in T.__dict__ else None
if __name__ == '__main__': unittest.main()
