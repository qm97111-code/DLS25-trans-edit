import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from modules import p40_player_db as db
import test_core_editor as tce

# Bernardo Silva (ID 12427): PSt trong catalog theo thứ tự STATS = STR, STA, SPE, ACC, CON, PAS, SHO, TAC, GKR, GKH
BERNARDO = [609, 899, 679, 869, 899, 849, 759, 729, 100, 100]
GAME = {'SPE': 67, 'ACC': 86, 'STA': 89, 'STR': 60, 'CON': 89, 'PAS': 84, 'SHO': 75, 'TAC': 72}


class T(unittest.TestCase):
    def test_bernardo_display_matches_game(self):
        rows = db.stats_for_display(BERNARDO)
        self.assertEqual({abbr: shown for _, abbr, _, shown in rows if abbr in GAME}, GAME)
        self.assertEqual([abbr for _, abbr, _, _ in rows[:8]], ['SPE', 'ACC', 'STA', 'STR', 'CON', 'PAS', 'SHO', 'TAC'])  # thứ tự hiển thị của game
        self.assertEqual([lbl for _, _, lbl, _ in rows[:4]], ['Tốc độ', 'Tăng tốc', 'Thể lực', 'Sức mạnh'])

    def test_unchanged_keeps_raw_tail(self):
        shown = [v // 10 for v in BERNARDO]
        self.assertEqual(db.stats_from_display(shown, BERNARDO), BERNARDO)
        self.assertEqual(db.stats_from_display([str(v) for v in shown], BERNARDO), BERNARDO)

    def test_change_writes_correct_slot_with_tail(self):
        shown = [v // 10 for v in BERNARDO]; shown[db.STAT_ABBR.index('SPE')] = 70  # sửa Tốc độ -> đúng chỉ số SPE, không lệch sang STA/STR
        out = db.stats_from_display(shown, BERNARDO)
        self.assertEqual(out[2], 709); self.assertEqual(out[:2] + out[3:], BERNARDO[:2] + BERNARDO[3:])
        shown[db.STAT_ABBR.index('STR')] = 100; self.assertEqual(db.stats_from_display(shown, BERNARDO)[0], 1000)  # kẹp biên
        self.assertEqual(db.stat_to_raw(0, 609), 9); self.assertEqual(db.stat_to_raw(55), 550)

    def test_bounds_and_errors(self):
        for bad in (-1, 101, 'abc'):
            self.assertRaises(ValueError, db.stat_to_raw, bad, 609)
        self.assertRaises(ValueError, db.stats_from_display, [1] * 9, BERNARDO)

    def test_roundtrip_through_apply(self):  # form -> hiển thị -> sửa SPE -> apply -> catalog & file đều đúng chỗ
        blob, cat, prof = tce.world(); raw, offsets = db.parse_table(blob)
        form = db.read_player_form(raw, offsets, cat, prof, 5)
        before = [int(v) for v in form['base']]
        shown = [v // 10 for v in before]; shown[2] = min(100, shown[2] + 3)
        form['base'] = [str(v) for v in db.stats_from_display(shown, before)]
        new_prof, new_cat, new_blob = db.prepare_batch(prof, cat, raw, offsets, {5: form})
        after = new_cat['players']['5']['profile']['PSt']
        self.assertEqual(after[2], before[2] - before[2] // 10 * 10 + shown[2] * 10)
        self.assertEqual([a for i, a in enumerate(after) if i != 2], [b for i, b in enumerate(before) if i != 2])
        raw2, off2 = db.parse_table(new_blob); self.assertEqual(db.native_stats(raw2, off2[5]), after)
if __name__ == '__main__': unittest.main()
