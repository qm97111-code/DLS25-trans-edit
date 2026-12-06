import copy, io, json, os, shutil, struct, sys, tempfile, unittest, zipfile, zlib
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from PIL import Image
import core_editor as ce
from modules import p20_apk, p40_player_db as db, p50_transfers_sync as p50, p60_patches_avatar as p60
import test_player_db_part as tp, test_transfers_part as tt, test_patches_part as tpp, test_logo_e2e as te
from test_p65 import build_pak

PIDS = list(range(1, 15)) + list(range(21, 35)) + list(range(41, 61))
A, B = tt.A, tt.B


def world():
    blob = tp.make_table(PIDS); raw, offsets = db.parse_table(blob)
    cat = {'rating_weights': [[1000] * 10, [2000] * 10], 'rating_bias': 0, 'players': {}}
    for pid in PIDS:
        gk = pid in (1, 12, 21, 32, 41); grp = 0 if gk else 3
        prof = {'PSt': db.native_stats(raw, offsets[pid]), 'FSt': [0] * 10, 'PGP': grp}
        prof['IRa'] = db.calculate_rating(prof['PSt'], grp, cat)
        cat['players'][str(pid)] = {'name': 'An%d Nguyễn' % pid, 'position': 0 if gk else 19, 'position_group': grp, 'foot': 1,
                                    'special_type': 0, 'rating': prof['IRa'] // 100, 'profile': prof, 'available': True,
                                    'native_teams': [A] if pid < 20 else [B]}
    lineup = list(range(41, 58))
    cards = [dict(copy.deepcopy(cat['players'][str(p)]['profile']), PID=p, PPt=[1], ShN=i + 1) for i, p in enumerate(lineup)]
    prof = {'metadata': {'Tok': 'x', 'UId': 5, 'LId': 'a', 'GPa': 'b', 'TId': 'c'}, 'local_credentials': True,
            'Prf': {'PrPs': {'PrPl': cards}, 'DrT': {'Man': {'LU': lineup, 'Frm': 0, 'Phi': 0, 'GKS': 0, 'Ro': [41] * 5}},
                    'DSPls': {'DSPl': []}, 'Sta': {'Fac': [0, 0, 0]}}}
    return blob, cat, prof


def make_apk(path, blob, cat, prof, teams, links):
    keys = ['TXT_TEAMNAMEABBR_%d' % t for t in (A, B)] + ['TXT_TEAMNAMELONG_%d' % t for t in (A, B)]
    text, _ = tpp.make_text_pak(keys, ['AAA', 'BBB', 'Alpha FC', 'Beta FC'])
    fe = build_pak({'t%d.ftc' % A: te.tex(256, 9, 87408), 't%d_thumb.ftc' % A: te.tex(64, 7, 5488)})
    cfg = {'Common': {'Stadium': {'AccomodationBoosts': {'MaxSquadSize': [20]}}, 'PlayerPhotos': {'Enabled': True, 'PhotoOverrides': []}}}
    dex = open(os.path.join(ROOT, 'assets', 'patches', 'classes5.dex'), 'rb').read()
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('AndroidManifest.xml', b'm'); z.writestr(ce.CATALOG, json.dumps(cat)); z.writestr(ce.TEAMS, json.dumps({'names': {str(A): 'Alpha', str(B): 'Beta'}, 'club_ids': [A, B], 'national_ids': []}))
        z.writestr(ce.CONFIG, json.dumps(cfg)); z.writestr(ce.TEMPLATE, json.dumps({'fresh_profile': True, 'PrD': {'Prf': prof['Prf']}}))
        z.writestr(ce.PLAYERS, blob); z.writestr(ce.NATIVE_TEAMS, teams); z.writestr(ce.TEAM_LINKS, links)
        z.writestr(ce.PHOTO_BUNDLE, json.dumps({'packs': [], 'data': []})); z.writestr(ce.TEXT_PAK, text); z.writestr(ce.FE_PAK, fe)
        z.writestr(ce.ROSTER_DEX, dex); z.writestr('lib/arm64-v8a/libDLS25.so', b'ELF')


class T(unittest.TestCase):
    def setUp(self):
        old = p60.zstd; p60.zstd = tpp.fake_zstd; self.addCleanup(setattr, p60, 'zstd', old)  # text.pak giả (chỉ trong lớp này)
        self.tmp = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, self.tmp)
        self.blob, self.cat, self.prof = world(); self.teams, self.links = tt.make_blobs()
        self.src = os.path.join(self.tmp, 'src'); os.makedirs(self.src)
        make_apk(os.path.join(self.src, 'game.apk'), self.blob, self.cat, self.prof, self.teams, self.links)
        for name, data in (('profile.json', json.dumps(self.prof).encode()), ('players.dat', self.blob), ('teams.dat', self.teams), ('teamplayerlinks.dat', self.links)):
            open(os.path.join(self.src, name), 'wb').write(data)
        shutil.copy(os.path.join(ROOT, 'assets', 'signing', 'debug.keystore'), os.path.join(self.src, 'debug.keystore'))
        self.ed = ce.Editor(os.path.join(self.tmp, 'work'))

    def test_import_modes_and_archive(self):
        rep = self.ed.import_files([os.path.join(self.src, 'game.apk')]); self.assertEqual(rep[0][1:], ('apk', None))
        self.assertEqual(self.ed.status()['mode'], 'apk'); self.assertEqual(self.ed.load()['mode'], 'apk')
        z = os.path.join(self.tmp, 'data.zip')  # như ZArchiver: nén 4 tệp, có thư mục lồng và tên nguy hiểm
        with zipfile.ZipFile(z, 'w') as f:
            for n in ('profile.json', 'players.dat', 'teams.dat'): f.write(os.path.join(self.src, n), 'files/' + n)
            f.writestr('../../evil.txt', b'x')
        rep = self.ed.import_files([z]); self.assertEqual(len(rep), 3); self.assertEqual(self.ed.status()['mode'], 'partial')
        self.assertRaises(ValueError, self.ed.load)
        self.ed.import_files([os.path.join(self.src, 'teamplayerlinks.dat')]); self.assertEqual(self.ed.load()['mode'], 'full')
        bad = os.path.join(self.tmp, 'players.dat'); open(bad, 'wb').write(b'junk')
        self.assertIsNotNone(self.ed.import_files([bad])[0][2]); self.assertEqual(self.ed.load()['players'], len(PIDS))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, 'evil.txt')))

    def test_full_apply(self):
        orig = p60.owned_patch_library; p60.owned_patch_library = lambda d: d + b'+OWN'; self.addCleanup(setattr, p60, 'owned_patch_library', orig)
        self.ed.import_files([self.src]); self.assertEqual(self.ed.load()['mode'], 'full')
        img = io.BytesIO(); Image.new('RGBA', (80, 80), (200, 20, 20, 255)).save(img, 'PNG')
        form = self.ed.player_form(41); form['first'] = 'Zed'; form['position'] = '0 - GK · Thủ môn'; form['height'] = '195'; self.ed.edit_player(41, form)
        self.ed.edit_team(A, name='Alpha Mới', abbreviation='NEW', logo=img.getvalue())
        self.ed.swap_lineup(B, 22, 33)
        self.ed.transfer(5, A, B)
        self.assertEqual(self.ed.pending()['transfers'], 1)
        res = self.ed.apply()
        info = p20_apk.verify_apk(res['apk']); self.assertTrue(info['v2'] and info['v3'])
        with zipfile.ZipFile(res['apk']) as z:
            self.assertIsNone(z.testzip())
            teams = p50.read_tables(z.read(ce.NATIVE_TEAMS), z.read(ce.TEAM_LINKS))
            self.assertIn(5, [p['pid'] for p in teams[B]['players']]); self.assertNotIn(5, [p['pid'] for p in teams[A]['players']])
            self.assertEqual(json.loads(z.read(ce.TEAMS))['names'][str(A)], 'Alpha Mới')
            self.assertEqual(p60.team_abbreviations(z.read(ce.TEXT_PAK))[str(A)], 'NEW')
            self.assertEqual(json.loads(z.read(ce.TEMPLATE))['metadata']['UId'], 0); self.assertEqual(z.read(ce.LIB), b'ELF+OWN')
            self.assertEqual(db.read_name(db.parse_table(z.read(ce.PLAYERS))[0], db.parse_table(z.read(ce.PLAYERS))[1][41], 32).strip(), 'Zed') if hasattr(db, 'read_name') else None
        self.assertEqual(sorted(res['private']), ['players.dat', 'profile.json', 'teamplayerlinks.dat', 'teams.dat'])
        dest = os.path.join(self.tmp, 'Download'); files = self.ed.export_to(res, dest); self.assertTrue(files)
        self.assertRaises(ValueError, self.ed.export_to, res, dest)  # không ghi đè
        self.assertTrue(os.listdir(os.path.join(self.ed.backups, os.listdir(self.ed.backups)[0])))

    def test_apk_mode_player_edit_and_errors(self):
        self.ed.import_files([os.path.join(self.src, 'game.apk')]); self.ed.load()
        self.assertRaises(ValueError, self.ed.apply)  # chưa có thay đổi
        self.assertRaises(ValueError, self.ed.edit_team, 999, name='X')
        self.assertRaises(ValueError, self.ed.edit_player, 5, {'height': 'abc'})
        bad = self.ed.player_form(5); bad['height'] = 'abc'; self.assertRaises(ValueError, self.ed.edit_player, 5, bad)
        self.ed.set_option('difficulty', False); self.assertRaises(ValueError, self.ed.set_option, 'nope', True)
        form = self.ed.player_form(5); form['height'] = '190'; self.ed.edit_player(5, form)
        self.ed.edit_team(B, abbreviation='BBX')
        res = self.ed.apply(name='out.apk'); self.assertTrue(p20_apk.verify_apk(res['apk'])['v2']); self.assertEqual(res['private'], [])
if __name__ == '__main__': unittest.main()
