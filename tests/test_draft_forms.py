"""Form cầu thủ phản ánh bản nháp (không hiện lại dữ liệu gốc), một bộ chỉ số, mã quốc tịch 3 chữ số, thẻ + năm."""
import os, struct, sys, unittest, zipfile, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import core_editor as ce
from modules import p40_player_db as db
import test_core_editor as tce
import test_phase_a as pa


class Pure(unittest.TestCase):
    def test_single_stats(self):
        base = [609, 899, 679, 869, 899, 849, 759, 729, 100, 100]; cur = [619, 899, 689, 869, 899, 849, 759, 729, 100, 100]  # gốc khác hiện tại ở vài ô
        shown = [c // 10 for c in cur]
        self.assertEqual(db.stats_from_single(shown, base, cur), (base, cur))  # không đổi gì -> giữ nguyên cả hai
        shown[2] = 70; shown[0] = 61  # đổi SPE, giữ STR như đang hiển thị (61)
        nb, nc = db.stats_from_single([str(v) for v in shown], base, cur)
        self.assertEqual((nb[2], nc[2]), (709, 709)); self.assertEqual((nb[0], nc[0]), (609, 619))  # ô không đổi giữ giá trị riêng
        self.assertEqual([x for i, x in enumerate(nb) if i != 2], [x for i, x in enumerate(base) if i != 2])
        for bad in (['abc'] + [1] * 9, [101] + [1] * 9, [1] * 9):
            self.assertRaises(ValueError, db.stats_from_single, bad, base, cur)


class Core(tce.T):
    def loaded(self):
        self.ed.import_files([self.src]); self.ed.load(); return self.ed

    def test_form_shows_draft_and_apply_writes_it(self):
        ed = self.loaded(); form = ed.player_form(5); before = ed.query_players('an5')['rows'][0]
        nb, nc = db.stats_from_single([99] * 10, form['base'], form['current'])
        form.update({'base': [str(v) for v in nb], 'current': [str(v) for v in nc], 'country': '137', 'card_type': '1 - Special xám', 'card_year': '2009', 'first': 'Moi', 'last': 'Ten'})
        form = {k: v for k, v in form.items()}; ed.edit_player(5, form)
        again = ed.player_form(5)  # mở lại: phải thấy giá trị vừa áp dụng, không phải mặc định
        self.assertEqual((again['country'], again['card_year'], again['first']), ('137', '2009', 'Moi')); self.assertTrue(again['card_type'].startswith('1 -'))
        self.assertEqual([int(v) // 10 for v in again['current']], [99] * 10)
        row = [r for r in ed.query_players('moi ten')['rows'] if r['pid'] == 5][0]  # danh sách cũng theo bản nháp
        self.assertGreater(row['ovr'], before['ovr']); self.assertNotIn(5, [r['pid'] for r in ed.query_players('an5 nguyen')['rows']])  # tên cũ không còn khớp
        res = ed.apply()
        with zipfile.ZipFile(res['apk']) as z:
            raw, off = db.parse_table(z.read(ce.PLAYERS)); cat = json.loads(z.read(ce.CATALOG))
        self.assertEqual(struct.unpack_from('<H', raw, off[5] + 116)[0], 137)  # mã 3 chữ số được ghi đủ
        self.assertEqual(struct.unpack_from('<H', raw, off[5] + 174)[0], 2009); self.assertEqual(cat['players']['5']['special_type'], 1)
        self.assertEqual([v // 10 for v in db.native_stats(raw, off[5])], [99] * 10)

    def test_card_year_validation_messages(self):
        ed = self.loaded(); form = ed.player_form(5)
        form.update({'card_type': '1 - Special xám', 'card_year': ''}); self.assertRaisesRegex(ValueError, '1900', ed.edit_player, 5, form)
        form.update({'card_type': '0 - Thường', 'card_year': '2009'}); self.assertRaisesRegex(ValueError, 'Thẻ thường', ed.edit_player, 5, form)
        self.assertNotIn(5, ed.player_edits)  # lỗi thì không để lại nháp


class UI(pa.UI):
    def test_reopen_shows_applied_values_single_stats(self):
        main, page = self.boot(); ed = main.ED

        def open_first():
            n0 = len(self.made['TextField']); t0 = len(self.made['Text'])
            lst = [l for l in self.lists() if getattr(l, 'expand', False)][0]; lst.controls[0].on_click(None)
            new = self.made['TextField'][n0:]; texts = [str(getattr(t, 'value', '')) for t in self.made['Text'][t0:]]
            return page.overlay[-1], {t.label: t for t in new if hasattr(t, 'label')}, texts
        dlg, fields, texts = open_first(); pid = int(dlg.title.value.split()[-1])
        self.assertEqual(dlg.actions[0].text, 'Áp dụng')
        stat = [k for k in fields if ' · ' in k and k.split(' · ')[0] in db.STAT_ABBR]; self.assertEqual(len(stat), 10)  # chỉ một bộ chỉ số
        self.assertFalse([t for t in texts if t in ('Chỉ số gốc', 'Chỉ số hiện tại')]); self.assertFalse([t for t in texts if 'Đang hiển thị bản đã áp dụng' in t])
        spe = [k for k in stat if k.startswith('SPE')][0]; fields[spe].value, fields['Quốc gia (mã)'].value = '91', '137'
        dlg.actions[0].on_click(None); self.assertIn(pid, ed.player_edits)
        dlg2, fields2, texts2 = open_first()  # mở lại: phải thấy giá trị đã áp dụng
        self.assertEqual((fields2[spe].value, fields2['Quốc gia (mã)'].value), ('91', '137')); self.assertTrue([t for t in texts2 if 'Đang hiển thị bản đã áp dụng' in t])


for cls, keep in ((Core, ('test_form_shows_draft_and_apply_writes_it', 'test_card_year_validation_messages')), (UI, ('test_reopen_shows_applied_values_single_stats',))):
    for name in [n for n in dir(tce.T) if n.startswith('test_')] + [n for n in dir(pa.UI) if n.startswith('test_')]:
        if name not in keep: setattr(cls, name, None)
del cls, keep, name
if __name__ == '__main__': unittest.main()
