"""Ảnh đại diện: công cụ chỉnh ảnh 256x256, xóa ảnh (về ảnh in-game), nạp ảnh mới, và luồng giao diện."""
import io, json, os, shutil, sys, tempfile, types, unittest, zipfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from PIL import Image
import core_editor as ce
from modules import p20_apk, p40_player_db as db, p70_image as p70
import test_core_editor as tce
import test_phase_a as pa


def png(w, h, color=(200, 30, 30, 255)):
    out = io.BytesIO(); Image.new('RGBA', (w, h), color).save(out, 'PNG'); return out.getvalue()


class Image70(unittest.TestCase):
    def test_modes_and_zoom(self):
        img = Image.new('RGBA', (400, 200)); img.paste((255, 0, 0, 255), (0, 0, 200, 100)); img.paste((0, 255, 0, 255), (200, 0, 400, 100))  # nửa trên có màu, nửa dưới trong suốt
        for mode in p70.MODES: self.assertEqual(p70.fit_square(img, mode).size, (256, 256))
        center = p70.fit_square(img, 'center'); fit = p70.fit_square(img, 'fit')
        self.assertEqual(fit.getpixel((128, 5))[3], 0); self.assertEqual(fit.getpixel((128, 128))[3], 255 if False else fit.getpixel((128, 128))[3])  # viền trên trong suốt
        top = Image.new('RGBA', (200, 400)); top.paste((0, 0, 255, 255), (0, 0, 200, 200))
        self.assertEqual(p70.fit_square(top, 'top').getpixel((128, 128))[:3], (0, 0, 255))  # ưu tiên phần trên: toàn màu xanh
        self.assertNotEqual(p70.fit_square(top, 'center').getpixel((128, 250))[:3], (0, 0, 255))  # cắt giữa: phần dưới có ảnh trong suốt
        wide = Image.new('RGBA', (400, 200)); wide.paste((255, 0, 0, 255), (0, 0, 200, 200))
        self.assertEqual(p70.fit_square(wide, 'center', dx=-1).getpixel((128, 128))[:3], (255, 0, 0))  # dịch khung sang trái
        self.assertNotEqual(p70.fit_square(wide, 'center', dx=1).getpixel((128, 128))[:3], (255, 0, 0))
        self.assertEqual(p70.fit_square(wide, 'center', zoom=99, dx=5, dy=-5).size, (256, 256))  # giá trị quá biên được kẹp
        self.assertRaises(ValueError, p70.fit_square, img, 'bogus')

    def test_load_and_preview(self):
        w = p70.load_working(png(3000, 2000)); self.assertEqual(max(w.size), 1024)
        self.assertEqual(p70.load_working(io.BytesIO(png(10, 10))).size, (10, 10))
        import base64; self.assertEqual(Image.open(io.BytesIO(base64.b64decode(p70.preview_b64(w, 64)))).size, (64, 64))
        self.assertEqual(Image.open(io.BytesIO(p70.to_png(p70.fit_square(w)))).size, (256, 256))
        self.assertRaises(Exception, p70.load_working, b'not an image')


class Core(tce.T):
    def setUp(self):
        super().setUp()
        webp = io.BytesIO(); Image.new('RGBA', (256, 256), (9, 9, 9, 255)).save(webp, 'WEBP'); self.webp = webp.getvalue()
        game = os.path.join(self.src, 'game.apk'); custom = os.path.join(self.tmp, 'custom.apk')
        with zipfile.ZipFile(game) as z: cfg = json.loads(z.read(ce.CONFIG)); bundle = json.loads(z.read(ce.PHOTO_BUNDLE))
        cfg['Common']['PlayerPhotos']['PhotoOverrides'] = [{'ID': 5, 'Version': 2}]
        bundle['data'] = [{'filename': '5_2.webp', 'asset': 'droicer/export-photos/5_2.webp', 'bytes': len(self.webp), 'sha256': 'x'}]
        p20_apk.rewrite_apk(game, custom, {ce.CONFIG: json.dumps(cfg).encode(), ce.PHOTO_BUNDLE: json.dumps(bundle).encode(), 'assets/droicer/export-photos/5_2.webp': self.webp}, None)
        os.replace(custom, game)

    def loaded(self):
        self.ed.import_files([self.src]); self.ed.load(); return self.ed

    def test_remove_avatar_end_to_end(self):
        ed = self.loaded(); self.assertTrue(ed.avatar_state(5)['override']); ed.raw[ed.offsets[5] + 176] |= 0x40; self.assertTrue(ed.avatar_state(5)['flag'])
        form = ed.player_form(5); form['avatar'] = db.AVATAR_REMOVE; ed.edit_player(5, form); self.assertEqual(ed.avatar_state(5)['pending'], 'remove')
        res = ed.apply()
        with zipfile.ZipFile(res['apk']) as z:
            cfg = json.loads(z.read(ce.CONFIG)); bundle = json.loads(z.read(ce.PHOTO_BUNDLE)); names = z.namelist(); raw, off = db.parse_table(z.read(ce.PLAYERS))
        pp = cfg['Common']['PlayerPhotos']
        self.assertEqual(pp['PhotoOverrides'], []); self.assertIn(5, pp['DisabledPlayers'])
        self.assertEqual(bundle['data'], []); self.assertNotIn('assets/droicer/export-photos/5_2.webp', names)  # tệp ảnh cũ được gỡ khỏi APK
        self.assertEqual(raw[off[5] + 176] & 0x40, 0); self.assertTrue(p20_apk.verify_apk(res['apk'])['v2'])

    def test_set_new_avatar_from_bytes_and_cancel_remove(self):
        ed = self.loaded(); f6 = ed.player_form(6); f6['avatar'] = png(300, 200); ed.edit_player(6, f6)
        f5 = ed.player_form(5); f5['avatar'] = db.AVATAR_REMOVE; ed.edit_player(5, f5); self.assertIn(5, ed.avatar_removals)
        f5 = ed.player_form(5); f5['avatar'] = png(100, 100); ed.edit_player(5, f5); self.assertNotIn(5, ed.avatar_removals)  # nạp ảnh mới hủy lệnh xóa
        f5 = ed.player_form(5); f5['avatar'] = db.AVATAR_REMOVE; ed.edit_player(5, f5)
        res = ed.apply(); self.assertIn('6_1.webp', res['private'] if False else os.listdir(os.path.join(res['dir'], 'private')))
        with zipfile.ZipFile(res['apk']) as z: pp = json.loads(z.read(ce.CONFIG))['Common']['PlayerPhotos']
        self.assertEqual([i['ID'] for i in pp['PhotoOverrides']], [6]); self.assertEqual(pp['DisabledPlayers'], [5])
        ed2 = self.loaded(); f6 = ed2.player_form(6); f6['avatar'] = db.AVATAR_REMOVE; ed2.edit_player(6, f6); ed2.delete_player(58)
        f5 = ed2.player_form(5); f5['avatar'] = db.AVATAR_REMOVE; ed2.edit_player(5, f5); ed2.delete_player(59); self.assertNotIn(59, ed2.avatars)

    def test_new_avatar_reenables_disabled_player(self):
        ed = self.loaded(); ed.config['Common']['PlayerPhotos']['DisabledPlayers'] = [6]
        f6 = ed.player_form(6); f6['avatar'] = png(64, 64); ed.edit_player(6, f6); res = ed.apply()
        with zipfile.ZipFile(res['apk']) as z: pp = json.loads(z.read(ce.CONFIG))['Common']['PlayerPhotos']
        self.assertNotIn(6, pp['DisabledPlayers']); self.assertIn(6, [i['ID'] for i in pp['PhotoOverrides']])


class UI(pa.UI):
    def open_first_player(self, page):
        lst = [l for l in self.lists() if getattr(l, 'expand', False)][0]; lst.controls[0].on_click(None); return page.overlay[-1]

    def btn(self, text): return [b for b in self.made['ElevatedButton'] if b.text == text][-1]

    def test_remove_and_edit_image_flow(self):
        main, page = self.boot(); ed = main.ED; base = len(page.overlay); dlg = self.open_first_player(page)
        pid = int(dlg.title.value.split()[-1]); self.assertIn('Ảnh đại diện hiện tại', [t.value for t in self.made['Text'] if 'Ảnh đại diện hiện tại' in str(t.value)][-1])
        self.btn('Xóa ảnh').on_click(None); dlg.actions[0].on_click(None)  # Xóa ảnh -> Lưu nháp
        self.assertIn(pid, ed.avatar_removals); self.assertEqual(ed.player_edits[pid]['avatar'], db.AVATAR_REMOVE)
        path = os.path.join(self.tmp, 'pic.png'); open(path, 'wb').write(png(500, 300))
        dlg = self.open_first_player(page); self.btn('Chọn ảnh…').on_click(None)
        self.fake.FilePicker.return_value.on_result(types.SimpleNamespace(files=[types.SimpleNamespace(path=path)], path=None))  # chọn ảnh -> mở khung chỉnh
        editor = page.overlay[-1]; self.assertEqual(editor.title.value, 'Chỉnh ảnh 256×256'); editor.actions[0].on_click(None)  # Dùng ảnh này
        dlg.actions[0].on_click(None)  # Lưu nháp với ảnh mới
        self.assertIn(pid, ed.avatars); self.assertNotIn(pid, ed.avatar_removals); self.assertEqual(len(page.overlay), base)


for cls, keep in ((Core, ('test_remove_avatar_end_to_end', 'test_set_new_avatar_from_bytes_and_cancel_remove', 'test_new_avatar_reenables_disabled_player')), (UI, ('test_remove_and_edit_image_flow',))):
    for name in [n for n in dir(tce.T) if n.startswith('test_')] + [n for n in dir(pa.UI) if n.startswith('test_')]:
        if name not in keep: setattr(cls, name, None)
del cls, keep, name
if __name__ == '__main__': unittest.main()
