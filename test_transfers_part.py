import copy, os, struct, sys, unittest, zlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from modules import p50_transfers_sync as t

A, B = 100, 101
GK_A, GK_B = 1, 21


def make_blobs():
    teams = bytearray(struct.pack('<III', 134300, 4, 2))
    links = bytearray(struct.pack('<III', 134300, 2, 2))
    for tid, first in ((A, 1), (B, 21)):
        rec = bytearray(456)
        struct.pack_into('<II', rec, 0, tid, 5); rec[15] = 3
        for j in range(5):
            struct.pack_into('<I', rec, 324 + 4 * j, 0xFFFFFFFF)
        teams += rec
        lk = bytearray(520); struct.pack_into('<II', lk, 0, tid, 14)
        for i in range(14):
            flags = int(i < 11)
            struct.pack_into('<BBHI', lk, 8 + 8 * i, i + 1, 0 if i in (0, 11) else i, flags, first + i)
        links += lk
    return zlib.compress(bytes(teams)), zlib.compress(bytes(links))


def make_world():
    cat = {'players': {}}
    for pid in list(range(1, 15)) + list(range(21, 35)) + list(range(41, 61)):
        gk = pid in (1, 12, 21, 32, 41)
        prof = {'PID': pid, 'PSt': [500] * 10, 'FSt': [0] * 10, 'IRa': 5000, 'PGP': 0 if gk else 3}
        cat['players'][str(pid)] = {'position': 0 if gk else 19, 'position_group': prof['PGP'], 'profile': prof,
                                    'available': True, 'native_teams': [A] if pid < 20 else [B]}
    lineup = list(range(41, 58))  # 17 người, 41 là thủ môn duy nhất
    cards = [dict(copy.deepcopy(cat['players'][str(p)]['profile']), PID=p, PPt=[1], ShN=i + 1) for i, p in enumerate(lineup)]
    prof = {'Prf': {'PrPs': {'PrPl': cards}, 'DrT': {'Man': {'LU': lineup, 'Frm': 0, 'Phi': 0, 'GKS': 0, 'Ro': [41] * 5}},
                    'DSPls': {'DSPl': []}, 'Sta': {'Fac': [0, 0, 0]}}}
    cfg = {'Common': {'Stadium': {'AccomodationBoosts': {'MaxSquadSize': [20]}}}}
    return prof, cat, cfg, {'club_ids': [A, B], 'national_ids': []}


def tables_of(*blobs):
    return t.read_tables(*blobs)


class TransferTests(unittest.TestCase):
    def setUp(self):
        self.teams, self.links = make_blobs()
        self.prof, self.cat, self.cfg, self.tc = make_world()
        self.cap = t.squad_capacity(self.prof, self.cfg)

    def mv(self, **kw):
        return t.move(self.prof, self.cat, self.teams, self.links, self.tc, self.cap, **kw)

    def test_read_and_formation(self):
        tabs = tables_of(self.teams, self.links)
        self.assertEqual(sorted(tabs), [A, B]); self.assertEqual(len(tabs[A]['players']), 14)
        self.assertEqual(t.formation_name(3), '4-2-3-1'); self.assertIn('không được hỗ trợ', t.formation_name(99))
        self.assertEqual(t.club_ids(self.tc, self.teams), {A, B})
        with self.assertRaises(ValueError): t.read_tables(zlib.compress(b'x' * 20), self.links)

    def test_swap_lineup(self):
        new = t.swap_lineup(self.teams, self.links, A, 3, 13)
        rows = tables_of(self.teams, new)[A]['players']
        self.assertEqual(rows[2]['pid'], 13); self.assertEqual(rows[12]['pid'], 3)
        self.assertEqual((rows[2]['flags'], rows[12]['flags']), (1, 0))
        with self.assertRaises(ValueError): t.swap_lineup(self.teams, self.links, A, 3, 4)
        with self.assertRaises(ValueError): t.swap_lineup(self.teams, self.links, A, 3, 3)

    def test_change_formation_same_pattern(self):
        teams, links = t.change_formation(self.teams, self.links, A, 3)
        self.assertEqual(tables_of(teams, links)[A]['formation'], 3)
        with self.assertRaises(ValueError): t.change_formation(self.teams, self.links, A, 5)

    def test_club_to_club(self):
        _, cat, teams, links, changed = self.mv(pid=5, source=A, destination=B)
        tabs = tables_of(teams, links)
        self.assertEqual(changed, [A, B])
        self.assertNotIn(5, [p['pid'] for p in tabs[A]['players']]); self.assertEqual(len(tabs[A]['players']), 13)
        self.assertIn(5, [p['pid'] for p in tabs[B]['players']]); self.assertEqual(len(tabs[B]['players']), 15)
        self.assertEqual(cat['players']['5']['native_teams'], [B])
        self.assertEqual(self.cat['players']['5']['native_teams'], [A], 'đầu vào không bị sửa')

    def test_club_to_my_team_and_back(self):
        prof, cat, teams, links, _ = self.mv(pid=25, source=B, destination=t.MY_TEAM)
        self.assertEqual(len(prof['Prf']['DrT']['Man']['LU']), 18)
        card = next(c for c in prof['Prf']['PrPs']['PrPl'] if c['PID'] == 25)
        self.assertEqual(card['PPt'], [1]); self.assertEqual(card['ShN'], 18)
        self.assertEqual(len(tables_of(teams, links)[B]['players']), 14)
        # bán một cầu thủ dự bị từ Đội của tôi sang A
        prof2, _, teams2, links2, changed = t.move(prof, cat, teams, links, self.tc, self.cap, pid=57, source=t.MY_TEAM, destination=A)
        self.assertNotIn(57, prof2['Prf']['DrT']['Man']['LU']); self.assertEqual(changed, [A])
        self.assertIn(57, [p['pid'] for p in tables_of(teams2, links2)[A]['players']])

    def test_rejections(self):
        with self.assertRaises(ValueError): self.mv(pid=5, source=A, destination=A)
        with self.assertRaises(ValueError): self.mv(pid=41, source=t.MY_TEAM, destination=A)  # thủ môn cuối
        with self.assertRaises(ValueError): self.mv(pid=5, source=A, destination=999)
        with self.assertRaises(ValueError): self.mv(pid=4242, source=A, destination=B)
        full = copy.deepcopy(self.prof); full['Prf']['DrT']['Man']['LU'] = list(range(41, 61))
        full['Prf']['PrPs']['PrPl'] = [dict(copy.deepcopy(self.cat['players'][str(p)]['profile']), PID=p, PPt=[1], ShN=p) for p in range(41, 61)]
        with self.assertRaises(ValueError):
            t.move(full, self.cat, self.teams, self.links, self.tc, 20, pid=25, source=B, destination=t.MY_TEAM)

    def test_synchronize(self):
        before = copy.deepcopy(self.prof['Prf']['DrT']['Man'])
        prof = copy.deepcopy(self.prof); prof['Prf']['DrT']['Man']['LU'].reverse()
        t.synchronize(prof, before)
        self.assertTrue(prof.get(t.PENDING))
        self.assertEqual([e['PID'] for e in prof['Prf']['DSPls']['DSPl']], prof['Prf']['DrT']['Man']['LU'])
        bad = copy.deepcopy(self.prof); bad['Prf']['DrT']['Man']['LU'].append(99)
        with self.assertRaises(ValueError): t.synchronize(bad, before)


if __name__ == '__main__':
    unittest.main()
