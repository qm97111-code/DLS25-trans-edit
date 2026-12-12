import json, os, struct, sys, unittest, zipfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import core_editor as ce
from modules import p20_apk, p40_player_db as db, p50_transfers_sync as p50
import test_core_editor as tce


class Pure(unittest.TestCase):
    def test_create_record(self):
        blob, cat, prof = tce.world(); raw, off = db.parse_table(blob); before = bytes(raw); n = len(off)
        self.assertEqual(db.next_free_pid(off, cat), db.CUSTOM_ID_START)  # ID cầu thủ tự tạo bắt đầu từ 30000
        raw2, off2, cat2 = db.create_record(raw, off, cat, 5, 777, 'Neo', 'Star')
        self.assertEqual(bytes(raw), before); self.assertNotIn(777, off)
        self.assertEqual(len(off2), n + 1); self.assertEqual(len(raw2), 12 + (n + 1) * db.RECORD_SIZE)
        parsed_raw, parsed_off = db.parse_table(db.build_table(raw2)); self.assertEqual(parsed_off, off2)  # định dạng bảng vẫn hợp lệ
        o_new, o_old = off2[777], off2[5]
        self.assertEqual(db.read_name(raw2, o_new, 32), 'Neo'); self.assertEqual(db.read_name(raw2, o_new + 32, 48), 'Star'); self.assertEqual(db.read_name(raw2, o_new + 80, 32), '')
        same = lambda a, b: bytes(raw2[o_new + a:o_new + b]) == bytes(raw2[o_old + a:o_old + b])
        self.assertTrue(same(116, 200) and same(112 + 2, 116))  # chỉ số/ngoại hình/thẻ nhân bản nguyên vẹn (trừ tên và ID)
        item = cat2['players']['777']; self.assertEqual((item['name'], item['native_teams'], item['available']), ('Neo Star', [], True))
        self.assertNotIn('777', cat['players']); self.assertEqual({k: v for k, v in item['profile'].items() if k != 'PID'}, {k: v for k, v in cat['players']['5']['profile'].items() if k != 'PID'})
        self.assertEqual(item['profile']['PID'], 777); self.assertEqual(item['custom_player']['face_donor'], 5); self.assertEqual(item['custom_player']['edition_year'], 0)
        self.assertEqual(item['rarity'], db.rarity_for(item['rating'])); self.assertFalse(item['hidden'] or item['retired'])
        for bad in ((5, 5), (5, 0), (5, 70000), (999999, 800)):
            self.assertRaises(ValueError, db.create_record, raw, off, cat, bad[0], bad[1])
        self.assertRaises(ValueError, db.create_record, raw, off, cat, 5, 778, '  ', 'X')

    def test_appearance_hex(self):
        blob, cat, prof = tce.world(); raw, off = db.parse_table(blob)
        h = db.appearance_hex(raw, off[5]); a, b = h.split(' | '); self.assertEqual((len(a), len(b)), (24, 14))


class T(tce.T):
    def loaded(self):
        self.ed.import_files([self.src]); self.ed.load(); return self.ed

    def test_create_edit_apply(self):
        ed = self.loaded(); n = ed.query_players()['total']
        pid = ed.create_player(5, first='Neo', last='Star'); self.assertEqual(pid, db.CUSTOM_ID_START)
        row = [r for r in ed.query_players('neo star')['rows'] if r['pid'] == pid][0]; self.assertTrue(row['created']); self.assertEqual(row['team'], 'Chưa xác định CLB')
        form = ed.player_form(pid); form['height'] = '191'; ed.edit_player(pid, form)
        self.assertEqual(ed.pending()['created'], 1); self.assertEqual(ed.query_players()['total'], n + 1)
        res = ed.apply()
        with zipfile.ZipFile(res['apk']) as z:
            raw, off = db.parse_table(z.read(ce.PLAYERS)); cat = json.loads(z.read(ce.CATALOG))
        self.assertIn(pid, off); self.assertEqual(struct.unpack_from('<H', raw, off[pid] + 142)[0], 191); self.assertEqual(cat['players'][str(pid)]['name'], 'Neo Star')
        self.assertTrue(p20_apk.verify_apk(res['apk'])['v2'])
        self.assertRaises(ValueError, ed.create_player, 5, pid)  # trùng ID
        self.assertRaises(ValueError, ed.create_player, 999999)

    def test_create_then_delete_cancels_out(self):
        ed = self.loaded(); n = len(ed.offsets); pid = ed.create_player(5); ed.delete_player(pid)
        res = ed.apply()
        with zipfile.ZipFile(res['apk']) as z: raw, off = db.parse_table(z.read(ce.PLAYERS))
        self.assertEqual(len(off), n); self.assertNotIn(pid, off)

    def test_appearance_lookup_and_copy(self):
        ed = self.loaded(); o = ed.offsets[7]
        struct.pack_into('<H', ed.raw, o + 122, 3); struct.pack_into('<H', ed.raw, o + 118, 9); struct.pack_into('<H', ed.raw, o + 120, 2); ed.raw[o + 125] = 1
        ap = ed.appearance(7); self.assertEqual(set(ap['fields']), set(ce.APPEARANCE_FIELDS)); self.assertTrue(ap['fields']['face'].startswith('3 -'))
        self.assertEqual(ap['pid'], 7); self.assertIn(' | ', ap['hex'])
        form = ed.player_form(5); form.update(ap['fields']); ed.edit_player(5, form); res = ed.apply()
        with zipfile.ZipFile(res['apk']) as z: raw, off = db.parse_table(z.read(ce.PLAYERS))
        for a, size in ((122, 2), (118, 2), (120, 2), (125, 1)):
            self.assertEqual(bytes(raw[off[5] + a:off[5] + a + size]), bytes(ed.raw[o + a:o + a + size]), a)  # đã copy đúng ô ngoại hình

    def test_card_links(self):
        ed = self.loaded(); clone = ed.create_player(5, first='An5', last='Nguyễn')  # cùng tên với cầu thủ 5 -> được gợi ý
        self.assertEqual([r['pid'] for r in ed.suggest_links(5)], [clone])
        self.assertRaises(ValueError, ed.link_cards, [5]); self.assertRaises(ValueError, ed.link_cards, [5, 424242])
        ed.link_cards([5, clone]); self.assertEqual(ed.linked_cards(5), [clone]); self.assertEqual(ed.suggest_links(5), [])
        ed.link_cards([clone, 25]); self.assertEqual(ed.linked_cards(5), sorted([clone, 25]))  # nhóm được gộp
        again = ce.Editor(os.path.join(self.tmp, 'work')); self.assertEqual(again.card_groups, ed.card_groups)  # lưu bền qua phiên
        ed.unlink_card(25); self.assertEqual(ed.linked_cards(5), [clone]); ed.unlink_card(clone); self.assertEqual(ed.card_groups, [])

    def test_links_block_transfer_and_warn(self):
        ed = self.loaded(); ed.link_cards([5, 25])  # 5 ở đội A, 25 ở đội B
        self.assertRaisesRegex(ValueError, 'cùng cầu thủ', ed.transfer, 5, tce.A, tce.B)
        self.assertEqual(ed.pending()['transfers'], 0)
        ed.link_cards([5, 41])  # 41 trong đội của bạn
        self.assertRaisesRegex(ValueError, 'cùng cầu thủ', ed.transfer, 5, tce.A, p50.MY_TEAM)
        ed.unlink_card(41); ed.unlink_card(25); ed.link_cards([5, 6])  # 5 và 6 cùng ở đội A -> cảnh báo khi áp dụng
        self.assertEqual(ed.link_conflicts()[0]['pids'], [5, 6])
        ed.set_hidden(3, True); res = ed.apply(); self.assertEqual(res['link_warnings'][0]['where'], 'Alpha'); self.assertTrue(os.path.exists(os.path.join(res['dir'], 'card_links.json')))


for name in [n for n in dir(tce.T) if n.startswith('test_')]:
    setattr(T, name, None)
for name in ('test_create_edit_apply', 'test_create_then_delete_cancels_out', 'test_appearance_lookup_and_copy', 'test_card_links', 'test_links_block_transfer_and_warn'):
    setattr(T, name, T.__dict__[name]) if name in T.__dict__ else None
if __name__ == '__main__': unittest.main()
