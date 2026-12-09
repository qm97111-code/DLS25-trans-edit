import copy, os, sys, tempfile, unittest, zipfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import core_editor as ce
from modules import p20_apk, p40_player_db as db, p50_transfers_sync as p50
import test_core_editor as tce


class Pure(unittest.TestCase):
    def test_foot_labels_and_normalize(self):
        self.assertEqual(db.FOOT_CHOICES, {0: 'Trái', 1: 'Phải', 3: 'Hai chân'}); self.assertEqual(db.foot_options(), ['0 - Trái', '1 - Phải', '3 - Hai chân'])
        self.assertEqual(db.FOOT_LABEL[2], db.FOOT_LABEL[3])
        self.assertEqual(db.normalize_foot('3 - Hai chân', '2 - Hai chân'), '2 - Hai chân')  # giữ mã gốc nếu không đổi
        self.assertEqual(db.normalize_foot('3 - Hai chân', '3 - Hai chân'), '3 - Hai chân')
        self.assertEqual(db.normalize_foot('1 - Phải', '2 - Hai chân'), '1 - Phải'); self.assertEqual(db.normalize_foot('3 - Hai chân', '0 - Trái'), '3 - Hai chân')

    def test_foot_in_form_and_write(self):
        blob, cat, prof = tce.world(); raw, off = db.parse_table(blob)
        for code in (0, 1, 2, 3):
            raw[off[5] + 151] = code; form = db.read_player_form(raw, off, cat, prof, 5)
            self.assertEqual(form['foot'], f'{code} - {db.FOOT_LABEL[code]}'); self.assertNotIn(',', form['foot'])
        raw[off[5] + 151] = 2; form = db.read_player_form(raw, off, cat, prof, 5)
        _, _, blob2 = db.prepare_batch(prof, cat, raw, off, {5: form}); raw2, off2 = db.parse_table(blob2); self.assertEqual(raw2[off2[5] + 151], 2)  # mã 2 giữ nguyên
        form['foot'] = '3 - Hai chân'; _, _, blob3 = db.prepare_batch(prof, cat, raw, off, {5: form}); raw3, off3 = db.parse_table(blob3); self.assertEqual(raw3[off3[5] + 151], 3)

    def test_delete_records(self):
        blob, cat, prof = tce.world(); raw, off = db.parse_table(blob); before = bytes(raw)
        raw2, off2, cat2 = db.delete_records(raw, off, cat, [5, 41])
        self.assertEqual(len(raw2), 12 + (len(off) - 2) * db.RECORD_SIZE); self.assertNotIn(5, off2); self.assertNotIn('5', cat2['players']); self.assertIn('5', cat['players'])
        self.assertEqual(bytes(raw), before); self.assertEqual(set(off2), set(off) - {5, 41})
        parsed_raw, parsed_off = db.parse_table(db.build_table(raw2)); self.assertEqual(parsed_off, off2)
        for pid, o in off2.items(): self.assertEqual(bytes(raw2[o:o + 200]), bytes(raw[off[pid]:off[pid] + 200]))  # bản ghi còn lại giữ nguyên
        self.assertRaises(ValueError, db.delete_records, raw, off, cat, [999999])


class T(tce.T):
    def loaded(self):
        self.ed.import_files([self.src]); self.ed.load(); return self.ed

    def test_hide_and_unhide_roundtrip(self):
        ed = self.loaded(); ed.set_hidden(3, True)
        self.assertEqual(ed.pending()['hidden'], 1); self.assertTrue(ed.player_flags(3)['hidden'])
        self.assertTrue([r for r in ed.query_players('an3')['rows'] if r['pid'] == 3][0]['hidden'])
        res = ed.apply()
        with zipfile.ZipFile(res['apk']) as z: cat = __import__('json').loads(z.read(ce.CATALOG)); self.assertTrue(cat['players']['3']['hidden'])
        self.assertTrue(p20_apk.verify_apk(res['apk'])['v2'])
        ed.set_hidden(3, False); self.assertEqual(ed.pending()['hidden'], 0)  # chưa áp dụng -> hủy nháp ẩn
        ed.catalog['players']['5']['hidden'] = True; ed.set_hidden(5, False)  # bật lại cầu thủ vốn đã ẩn
        res = ed.apply()
        with zipfile.ZipFile(res['apk']) as z: cat = __import__('json').loads(z.read(ce.CATALOG)); self.assertNotIn('hidden', cat['players']['5'])

    def test_delete_blocked_when_in_use(self):
        ed = self.loaded()
        for pid in (41, 5):  # 41 trong đội của tôi, 5 trong đội hình CLB
            self.assertRaisesRegex(ValueError, 'Không thể xóa', ed.delete_player, pid)
        self.assertEqual(ed.pending()['deleted'], 0)

    def test_delete_free_player_end_to_end(self):
        ed = self.loaded(); free = [p for p in tce.PIDS if not ed._references(p)]; self.assertTrue(free)
        pid = free[0]; n = ed.query_players()['total']; ed.delete_player(pid)
        self.assertEqual(ed.pending()['deleted'], 1); self.assertTrue([r for r in ed.query_players()['rows'] if r['pid'] == pid][0]['deleted'])
        self.assertRaises(ValueError, ed.set_hidden, pid, True); self.assertRaises(ValueError, ed.transfer, pid, tce.A, tce.B)
        ed.cancel_delete(pid); self.assertEqual(ed.pending()['deleted'], 0); ed.delete_player(pid)
        res = ed.apply()
        with zipfile.ZipFile(res['apk']) as z:
            raw, off = db.parse_table(z.read(ce.PLAYERS)); cat = __import__('json').loads(z.read(ce.CATALOG))
        self.assertEqual(len(off), n - 1); self.assertNotIn(pid, off); self.assertNotIn(str(pid), cat['players'])
        self.assertEqual(sorted(db.parse_table(open(os.path.join(res['dir'], 'private', 'players.dat'), 'rb').read())[1]), sorted(off))
        self.assertTrue(p20_apk.verify_apk(res['apk'])['v3'])


for name in [n for n in dir(tce.T) if n.startswith('test_')]:
    setattr(T, name, None)
for name in ('test_hide_and_unhide_roundtrip', 'test_delete_blocked_when_in_use', 'test_delete_free_player_end_to_end'):
    setattr(T, name, T.__dict__[name]) if name in T.__dict__ else None
if __name__ == '__main__': unittest.main()
