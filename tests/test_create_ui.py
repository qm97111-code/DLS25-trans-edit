"""Luồng giao diện tạo cầu thủ (Flet giả): chọn mẫu -> sửa chỉ số (xem trước OVR) -> CLB + liên kết -> tạo."""
import os, struct, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_phase_a as pa
import test_core_editor as tce
from modules import p40_player_db as db


class T(pa.UI):
    def field(self, prefix):
        return [t for t in self.made['TextField'] if str(getattr(t, 'label', '')).startswith(prefix)]

    def test_create_flow(self):
        main, page = self.boot(); ed = main.ED
        self.assertTrue(main.ED.loaded)  # form tạo cầu thủ có sẵn ngay, KHÔNG bắt buộc chọn mẫu
        stat = {t.label[:3]: t for t in self.made['TextField'] if str(getattr(t, 'label', ''))[:3] in db.STAT_ABBR and ' · ' in t.label}
        self.assertEqual(len(stat), 10)
        preview = [t for t in self.made['Text'] if getattr(t, 'size', None) == 13 and hasattr(t, 'weight')][0]; before = preview.value; self.assertTrue(before.startswith('OVR'))
        stat['SPE'].value = '99'; stat['SPE'].on_change(None); self.assertNotEqual(preview.value, before); self.assertIn('Giá tự tính', preview.value)
        hexbox = self.field('Mã hex')[0]; face = self.field('Mặt')[0]
        hexbox.value = 'zz'; [b for b in self.made['ElevatedButton'] if b.text == 'Áp dụng mã hex'][0].on_click(None); self.assertEqual(page.overlay[-1].title.value, 'Có lỗi'); page.overlay[-1].actions[0].on_click(None)
        o = ed.offsets[7]; ed.raw[o + 122] = 5; hexbox.value = db.appearance_hex(ed.raw, o)
        [b for b in self.made['ElevatedButton'] if b.text == 'Áp dụng mã hex'][0].on_click(None); self.assertTrue(face.value.startswith('5 -'))
        goal = self.field('Giá mong muốn')[0]; goal.value = '2085'; goal.on_change(None)
        hint = [t for t in self.made['Text'] if 'không đặt giá riêng' in str(t.value)]; self.assertTrue(hint)
        club = [d for d in self.made['Dropdown'] if str(getattr(d, 'label', '')).startswith('CLB')][0]; self.assertEqual(club.value, 'none'); club.value = str(tce.B)
        lq = self.field('Liên kết với')[0]; lq.value = '25'; lq.on_change(None)
        link_res = [l for l in self.lists() if getattr(l, 'height', None) == 140][0]; link_res.controls[0].on_click(None)
        names = {t.label: t for t in self.field('')}; names['Tên'].value, names['Họ'].value = 'Neo', 'Star'
        # chỉ số sai -> báo lỗi, không tạo gì
        stat['STR'].value = 'abc'; create = [b for b in self.made['ElevatedButton'] if b.text == 'Tạo cầu thủ'][0]; create.on_click(None)
        self.assertEqual(ed.created, set()); self.assertEqual(page.overlay[-1].title.value, 'Có lỗi'); page.overlay[-1].actions[0].on_click(None)
        stat['STR'].value = '70'; create.on_click(None)
        self.assertEqual(ed.created, {db.CUSTOM_ID_START}); pid = db.CUSTOM_ID_START
        self.assertEqual(ed.linked_cards(pid), [25]); self.assertIn(pid, [r['pid'] for r in ed.native_teams[tce.B]['players']])
        base = ed.player_edits[pid]['base']; self.assertEqual((int(base[0]) // 10, int(base[2]) // 10), (70, 99))
        self.assertEqual(ed.catalog['players'][str(pid)]['name'], 'Neo Star'); self.assertTrue(ed.player_edits[pid]['face'].startswith('5 -'))  # mã hex đã vào bản nháp
        self.assertEqual(page.overlay[-1].title.value, f'Cầu thủ {pid}')  # tự mở form để xem lại


for name in [n for n in dir(pa.UI) if n.startswith('test_') and n != 'test_create_flow']:
    setattr(T, name, None)
if __name__ == '__main__': unittest.main()
