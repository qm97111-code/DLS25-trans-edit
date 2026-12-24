"""Giai đoạn D: gộp CB, cầu thủ tự do (để xóa), dựng APK không vấp bản vá lạ phiên bản, xuất tự dựng khi chưa có APK."""
import hashlib, json, os, shutil, struct, sys, unittest, zipfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import core_editor as ce
from modules import p20_apk, p40_player_db as db, p50_transfers_sync as p50, p60_patches_avatar as p60
import test_core_editor as tce
import test_phase_a as pa


class Pure(unittest.TestCase):
    def test_cb_merged(self):
        self.assertEqual({db.POSITIONS[c][0] for c in db.CB_CODES}, {'CB · Trung vệ'})
        opts = db.position_options(); self.assertEqual([o for o in opts if 'CB' in o], ['5 - CB · Trung vệ']); self.assertIn('0 - GK · Thủ môn', opts)
        self.assertEqual(db.normalize_position('5 - CB · Trung vệ', '3 - CB · Trung vệ'), '3 - CB · Trung vệ')  # giữ mã gốc
        self.assertEqual(db.normalize_position('5 - CB · Trung vệ', '4 - CB · Trung vệ'), '4 - CB · Trung vệ')
        self.assertEqual(db.normalize_position('5 - CB · Trung vệ', '19 - CF · Tiền đạo cắm'), '5 - CB · Trung vệ')  # đổi sang CB thật sự
        self.assertEqual(db.normalize_position('18 - AM · Tiền vệ tấn', '3 - CB · Trung vệ'), '18 - AM · Tiền vệ tấn')


class Core(tce.T):
    def loaded(self):
        self.ed.import_files([self.src]); self.ed.load(); return self.ed

    def make_junk_dex_apk(self):
        game = os.path.join(self.src, 'game.apk'); custom = os.path.join(self.tmp, 'junk.apk')
        p20_apk.rewrite_apk(game, custom, {ce.ROSTER_DEX: b'junk-dex'}, None); os.replace(custom, game)

    def test_release_to_free_agent_then_delete(self):
        ed = self.loaded(); ed.transfer(5, tce.A, ce.FREE_AGENT)
        self.assertNotIn(5, [r['pid'] for r in ed.native_teams[tce.A]['players']]); self.assertEqual(ed.catalog['players']['5']['native_teams'], [])
        self.assertEqual([r['team'] for r in ed.query_players('an5 nguyen')['rows'] if r['pid'] == 5], ['Chưa xác định CLB'])
        self.assertEqual(ed.lib_transfers, 0)  # thả ra tự do khỏi CLB: không cần vá thư viện game
        ed.delete_player(5)  # đã tự do -> xóa được (đúng ràng buộc trước đó)
        res = ed.apply()
        with zipfile.ZipFile(res['apk']) as z:
            raw, off = db.parse_table(z.read(ce.PLAYERS)); teams = p50.read_tables(z.read(ce.NATIVE_TEAMS), z.read(ce.TEAM_LINKS)); lib = z.read(ce.LIB)
        self.assertNotIn(5, off); self.assertNotIn(5, [r['pid'] for t in teams.values() for r in t['players']]); self.assertEqual(lib, b'ELF')

    def test_free_agent_errors(self):
        ed = self.loaded(); pid = ed.create_player_full(first='Free', last='Agent')
        self.assertRaisesRegex(ValueError, 'đã là cầu thủ tự do', ed.transfer, pid, None, ce.FREE_AGENT)
        ed.transfer(5, tce.A, ce.FREE_AGENT); self.assertRaises(ValueError, ed.transfer, 5, tce.A, ce.FREE_AGENT)  # không còn ở CLB nguồn
        ed.transfer(5, None, tce.B); self.assertIn(5, [r['pid'] for r in ed.native_teams[tce.B]['players']])  # tự do -> CLB khác lại được

    def test_release_from_my_team(self):
        orig = p60.owned_patch_library; p60.owned_patch_library = lambda d: d + b'+OWN'; self.addCleanup(setattr, p60, 'owned_patch_library', orig)
        ed = self.loaded(); ed.transfer(57, p50.MY_TEAM, ce.FREE_AGENT)
        self.assertNotIn(57, ed.profile['Prf']['DrT']['Man']['LU']); self.assertEqual(ed.lib_transfers, 1)
        res = ed.apply()
        with zipfile.ZipFile(res['apk']) as z: self.assertEqual(z.read(ce.LIB), b'ELF+OWN')

    def test_unknown_dex_does_not_block_unrelated_edits(self):
        self.make_junk_dex_apk(); ed = self.loaded(); ed.profile[p50.PENDING] = True  # hồ sơ đã mang cờ chờ đồng bộ từ trước
        ed.set_hidden(3, True); res = ed.apply()
        self.assertTrue(any('classes5.dex' in n for n in res['notes'])); self.assertTrue(p20_apk.verify_apk(res['apk'])['v2'])
        with zipfile.ZipFile(res['apk']) as z: self.assertEqual(z.read(ce.ROSTER_DEX), b'junk-dex')  # không ghi đè DEX lạ

    def test_inherent_normalization_does_not_block(self):  # hồ sơ có sẵn vai trò sai (Ro) khiến bước đồng bộ tự chỉnh -> không phải lỗi của người dùng
        pf = os.path.join(self.src, 'profile.json'); prof = json.load(open(pf)); prof['Prf']['DrT']['Man']['Ro'] = [58] * 5; json.dump(prof, open(pf, 'w'))
        ed = self.loaded(); ed.set_hidden(3, True); res = ed.apply()  # DEX đúng bản: đồng bộ chạy, có cờ chờ
        self.assertTrue(json.load(open(os.path.join(res['dir'], 'private', 'profile.json')))[p50.PENDING])
        self.make_junk_dex_apk(); ed2 = ce.Editor(os.path.join(self.tmp, 'work2')); ed2.import_files([self.src]); ed2.load(); ed2.set_hidden(3, True); res2 = ed2.apply()  # DEX lạ: bỏ qua đồng bộ
        out = json.load(open(os.path.join(res2['dir'], 'private', 'profile.json')))
        self.assertEqual(out['Prf']['DrT']['Man']['Ro'], [58] * 5); self.assertNotIn(p50.PENDING, out); self.assertTrue(any('classes5.dex' in n for n in res2['notes']))
        ed3 = ce.Editor(os.path.join(self.tmp, 'work3')); ed3.import_files([self.src]); ed3.load(); f = ed3.player_form(41); f['height'] = '195'; ed3.edit_player(41, f)
        self.assertRaisesRegex(ValueError, 'classes5.dex.*bắt buộc', ed3.apply)  # sửa cầu thủ TRONG đội của bạn -> vẫn phải có bản vá

    def test_unknown_dex_blocks_when_lineup_changed(self):
        orig = p60.owned_patch_library; p60.owned_patch_library = lambda d: d; self.addCleanup(setattr, p60, 'owned_patch_library', orig)
        self.make_junk_dex_apk(); ed = self.loaded(); ed.transfer(57, p50.MY_TEAM, ce.FREE_AGENT)
        self.assertRaisesRegex(ValueError, 'classes5.dex.*bắt buộc', ed.apply)

    def test_dex_found_under_another_name(self):  # game cập nhật làm số thứ tự file DEX đổi: bản khớp nằm ở classes4.dex
        orig = p60.owned_patch_library; p60.owned_patch_library = lambda d: d; self.addCleanup(setattr, p60, 'owned_patch_library', orig)
        game = os.path.join(self.src, 'game.apk'); custom = os.path.join(self.tmp, 'moved.apk'); good = open(os.path.join(ce.ROOT, 'assets', 'patches', 'classes5.dex'), 'rb').read()
        p20_apk.rewrite_apk(game, custom, {ce.ROSTER_DEX: b'other-build-dex', 'classes4.dex': good}, None); os.replace(custom, game)
        ed = self.loaded(); ed.transfer(57, p50.MY_TEAM, ce.FREE_AGENT); res = ed.apply()  # đổi đội của bạn nhưng vẫn dựng được
        with zipfile.ZipFile(res['apk']) as z: self.assertEqual(z.read('classes4.dex'), good); self.assertEqual(z.read(ce.ROSTER_DEX), b'other-build-dex')
        self.assertEqual(res['notes'], [])

    def test_unknown_dex_message_lists_all_hashes(self):
        orig = p60.owned_patch_library; p60.owned_patch_library = lambda d: d; self.addCleanup(setattr, p60, 'owned_patch_library', orig)
        self.make_junk_dex_apk(); ed = self.loaded(); ed.transfer(57, p50.MY_TEAM, ce.FREE_AGENT)
        self.assertRaisesRegex(ValueError, r'các DEX: .*classes5\.dex:[0-9a-f]{8}', ed.apply)

    def write_registry(self, roster, payloads=()):
        d = os.path.join(ce.ROOT, 'assets', 'patches'); path = os.path.join(d, 'registry.json'); self.assertFalse(os.path.exists(path))
        json.dump({'roster': roster}, open(path, 'w')); self.addCleanup(os.remove, path)
        for name, data in payloads:
            open(os.path.join(d, name), 'wb').write(data); self.addCleanup(os.remove, os.path.join(d, name))

    def swap_dex_apk(self, data):
        game = os.path.join(self.src, 'game.apk'); custom = os.path.join(self.tmp, 'swap.apk'); p20_apk.rewrite_apk(game, custom, {ce.ROSTER_DEX: data}, None); os.replace(custom, game)

    def test_registry_adds_support_for_another_game_version(self):
        orig = p60.owned_patch_library; p60.owned_patch_library = lambda d: d; self.addCleanup(setattr, p60, 'owned_patch_library', orig)
        other, payload = b'dex-of-another-version', b'patched-dex-of-another-version'
        self.write_registry([{'original': hashlib.sha256(other).hexdigest(), 'payload': 'test_payload.dex', 'patched': hashlib.sha256(payload).hexdigest()}], [('test_payload.dex', payload)])
        self.swap_dex_apk(other); ed = self.loaded(); ed.transfer(57, p50.MY_TEAM, ce.FREE_AGENT); res = ed.apply()  # đổi đội của bạn: cần bản vá, có trong registry
        with zipfile.ZipFile(res['apk']) as z: self.assertEqual(z.read(ce.ROSTER_DEX), payload)
        self.assertEqual(res['notes'], [])
        lines = self.ed.compat_report(); self.assertTrue(any(l.startswith('✓ Vá đồng bộ đội hình') for l in lines)); self.assertTrue(any('registry.json' in l for l in lines))

    def test_registry_payload_integrity_and_already_patched(self):
        orig = p60.owned_patch_library; p60.owned_patch_library = lambda d: d; self.addCleanup(setattr, p60, 'owned_patch_library', orig)
        other = b'dex-of-another-version'
        self.write_registry([{'original': hashlib.sha256(other).hexdigest(), 'payload': 'bad_payload.dex', 'patched': 'f' * 64}, {'patched': hashlib.sha256(b'already').hexdigest()}], [('bad_payload.dex', b'x')])
        self.swap_dex_apk(other); ed = self.loaded(); ed.transfer(57, p50.MY_TEAM, ce.FREE_AGENT)
        self.assertRaisesRegex(ValueError, 'bị hỏng', ed.apply)  # bản vá sai mã kiểm tra -> không ghi
        shutil.copy(os.path.join(self.src, 'game.apk'), os.path.join(self.tmp, 'bak.apk')); self.swap_dex_apk(b'already'); ed2 = ce.Editor(os.path.join(self.tmp, 'w2')); ed2.import_files([self.src]); ed2.load()
        ed2.transfer(57, p50.MY_TEAM, ce.FREE_AGENT); self.assertEqual(ed2.apply()['notes'], [])  # DEX đã vá theo registry: không đụng tới

    def test_compat_report(self):
        ed = self.loaded(); lines = ed.compat_report()
        self.assertTrue(lines[0].startswith('✓ Sửa dữ liệu')); self.assertTrue(any(l.startswith('✓ Vá đồng bộ đội hình') for l in lines)); self.assertTrue(any('ĐÃ có bản vá' in l for l in lines))
        self.assertTrue(any(l.startswith('✗ Vá cầu thủ trùng đội') for l in lines))  # thư viện giả trong fixture không khớp
        self.make_junk_dex_apk(); ed2 = ce.Editor(os.path.join(self.tmp, 'w3')); ed2.import_files([self.src]); ed2.load(); lines2 = ed2.compat_report()
        self.assertTrue(any(l.startswith('✗ Vá đồng bộ đội hình') and 'KHÔNG có' in l for l in lines2)); self.assertTrue(any('classes5.dex' in l and 'KHÔNG nhận diện' in l for l in lines2))
        self.assertTrue(any('Tương thích' in l for l in ed2.read_log()))

    def test_latest_result(self):
        ed = self.loaded(); self.assertIsNone(ed.latest_result()); ed.set_hidden(3, True); res = ed.apply()
        again = ce.Editor(os.path.join(self.tmp, 'work')).latest_result(); self.assertEqual(again['apk'], res['apk']); self.assertTrue(os.path.exists(again['apk']))
        ed.clear_cache(outputs=True); self.assertIsNone(ed.latest_result())

    def test_cb_code_kept_through_apply(self):
        ed = self.loaded(); o = ed.offsets[5]; ed.raw[o + 146] = ed.raw[o + 147] = 3
        form = ed.player_form(5); self.assertEqual(form['position'][:1], '3'); form['position'] = db.normalize_position('5 - CB · Trung vệ', form['position']); form['height'] = '181'
        ed.edit_player(5, form); res = ed.apply()
        with zipfile.ZipFile(res['apk']) as z: raw, off = db.parse_table(z.read(ce.PLAYERS))
        self.assertEqual(raw[off[5] + 146], 3)


class UI(pa.UI):
    def test_export_builds_when_no_apk_and_transfer_has_free_agent_and_cb_single(self):
        main, page = self.boot(); ed = main.ED; dl = os.path.join(self.tmp, 'Download'); main.DOWNLOAD = dl
        dst = [d for d in self.made['Dropdown'] if getattr(d, 'label', '') == 'Đến'][0]
        [b for b in self.made['ElevatedButton'] if b.text == 'Kiểm tra tương thích bản game'][0].on_click(None)  # nút báo cáo tương thích
        self.assertTrue([t for t in self.made['Text'] if str(getattr(t, 'value', '')).startswith('✓ Sửa dữ liệu')])
        self.assertIn(str(ce.FREE_AGENT), [o.key for o in dst.options if hasattr(o, 'key')]); self.assertIn(str(p50.MY_TEAM), [o.key for o in dst.options if hasattr(o, 'key')])  # có đích 'cầu thủ tự do'
        ed.set_hidden(3, True); btn = [b for b in self.made['ElevatedButton'] if b.text == 'Lưu vào Download'][0]
        btn.on_click(None)  # chưa có APK: tự dựng rồi lưu
        self.assertEqual(len(os.listdir(os.path.join(dl, 'DLS25_Editor'))), 1); folder = os.path.join(dl, 'DLS25_Editor', os.listdir(os.path.join(dl, 'DLS25_Editor'))[0])
        self.assertTrue([f for f in os.listdir(folder) if f.endswith('.apk')])
        ed.set_hidden(4, True); btn.on_click(None)  # đổi thêm -> dựng lại bản mới
        self.assertEqual(len(os.listdir(os.path.join(dl, 'DLS25_Editor'))), 2)
        show = [b for b in self.made['ElevatedButton'] if b.text == 'Xem thay đổi chờ'][0]; show.on_click(None)
        self.assertTrue([t for t in self.made['Text'] if 'Cầu thủ đã ẩn / bật lại: 2' in str(getattr(t, 'value', ''))])

    def test_cb_shown_once_and_original_code_kept(self):
        main, page = self.boot(); ed = main.ED; lst = [l for l in self.lists() if getattr(l, 'expand', False)][0]
        pid = int(lst.controls[0].subtitle.value.split('ID ')[1].split(' ')[0]); o = ed.offsets[pid]; ed.raw[o + 146] = ed.raw[o + 147] = 4
        n0 = len(self.made['Dropdown']); lst.controls[0].on_click(None); dlg = page.overlay[-1]
        pos = [d for d in self.made['Dropdown'][n0:] if getattr(d, 'label', '') == 'Vị trí'][0]; self.assertEqual(pos.value, '5 - CB · Trung vệ')
        dlg.actions[0].on_click(None); self.assertTrue(ed.player_edits[pid]['position'].startswith('4 -'))  # mã gốc 4 được giữ nguyên


for cls, keep in ((Core, ('test_release_to_free_agent_then_delete', 'test_free_agent_errors', 'test_release_from_my_team', 'test_unknown_dex_does_not_block_unrelated_edits',
                          'test_unknown_dex_blocks_when_lineup_changed', 'test_inherent_normalization_does_not_block', 'test_dex_found_under_another_name', 'test_unknown_dex_message_lists_all_hashes', 'test_registry_adds_support_for_another_game_version', 'test_registry_payload_integrity_and_already_patched', 'test_compat_report', 'test_latest_result', 'test_cb_code_kept_through_apply')),
                  (UI, ('test_export_builds_when_no_apk_and_transfer_has_free_agent_and_cb_single', 'test_cb_shown_once_and_original_code_kept'))):
    for name in [n for n in dir(tce.T) if n.startswith('test_')] + [n for n in dir(pa.UI) if n.startswith('test_')]:
        if name not in keep: setattr(cls, name, None)
del cls, keep, name
if __name__ == '__main__': unittest.main()
