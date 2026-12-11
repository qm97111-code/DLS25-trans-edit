"""Tạo cầu thủ không bắt buộc chọn mẫu, mã hex ngoại hình, và thao tác sửa nháp chờ khóa (không báo lỗi ngay)."""
import os, struct, sys, threading, time, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import core_editor as ce
from modules import p40_player_db as db
import test_core_editor as tce


class Pure(unittest.TestCase):
    def test_hex_roundtrip_matches_form(self):
        blob, cat, prof = tce.world(); raw, off = db.parse_table(blob); o = off[7]
        struct.pack_into('<4H', raw, o + 116, 8, 9, 2, 3); raw[o + 125] = 7; raw[o + 173] = (raw[o + 173] & 0xfc) | 1
        flags = struct.unpack_from('<I', raw, o + 176)[0]; struct.pack_into('<I', raw, o + 176, (flags & ~0x30) | 0x10)
        form = db.read_player_form(raw, off, cat, prof, 7); got = db.appearance_from_hex(db.appearance_hex(raw, o))
        for key, value in got.items():
            self.assertEqual(value, form[key], key)
        self.assertEqual(db.appearance_from_hex(db.appearance_hex(raw, o).upper().replace(' | ', '  ')), got)  # chấp nhận hoa/thường, dấu cách

    def test_hex_errors(self):
        for bad in ('', 'zz', 'ab' * 10, 'ff' * 19):
            self.assertRaises(ValueError, db.appearance_from_hex, bad)


class T(tce.T):
    def loaded(self):
        self.ed.import_files([self.src]); self.ed.load(); return self.ed

    def test_default_template_and_create_without_sample(self):
        ed = self.loaded(); donor = ed.default_template(); self.assertIn(donor, tce.PIDS)
        gk = ed.default_template(0); self.assertEqual(ed.catalog['players'][str(gk)]['position_group'], 0)
        pid = ed.create_player_full(None, {'position': '0 - GK · Thủ môn'}, first='Neo', last='Keeper')  # không chọn mẫu
        item = ed.catalog['players'][str(pid)]; self.assertEqual(item['custom_player']['face_donor'], gk); self.assertEqual(item['name'], 'Neo Keeper')
        self.assertEqual(ed.query_players('neo keeper')['total'], 1)
        pid2 = ed.create_player_full(first='Out', last='Field'); self.assertEqual(pid2, pid + 1)

    def test_edits_wait_for_lock_instead_of_failing(self):
        ed = self.loaded(); started, release = threading.Event(), threading.Event()
        def hold():
            with ed._lock:
                ed.current_task = 'apply'; started.set(); release.wait(5); ed.current_task = None
        t = threading.Thread(target=hold); t.start(); started.wait(5)
        threading.Timer(0.3, release.set).start()
        t0 = time.monotonic(); ed.set_hidden(3, True); self.assertGreaterEqual(time.monotonic() - t0, 0.25)  # đã chờ rồi chạy
        t.join(); self.assertTrue(ed.player_flags(3)['hidden'])
        old = ce.MUTATE_WAIT; ce.MUTATE_WAIT = 0.1; self.addCleanup(setattr, ce, 'MUTATE_WAIT', old)
        started, release = threading.Event(), threading.Event(); t = threading.Thread(target=hold); t.start(); started.wait(5)
        try:
            self.assertRaisesRegex(ValueError, 'apply', ed.set_hidden, 4, True)  # quá lâu -> báo tên tác vụ đang chạy
            self.assertRaisesRegex(ValueError, 'Đang chạy', ed.load)  # tác vụ nặng vẫn từ chối ngay
        finally:
            release.set(); t.join()
        self.assertIsNone(ed.current_task)

    def test_slow_operations_are_logged(self):
        ed = self.loaded(); lines = ed.read_log(); self.assertTrue(any('Xong: load (' in l and 'giây' in l for l in lines))


for name in [n for n in dir(tce.T) if n.startswith('test_')]:
    setattr(T, name, None)
for name in ('test_default_template_and_create_without_sample', 'test_edits_wait_for_lock_instead_of_failing', 'test_slow_operations_are_logged'):
    setattr(T, name, T.__dict__[name]) if name in T.__dict__ else None
if __name__ == '__main__': unittest.main()
