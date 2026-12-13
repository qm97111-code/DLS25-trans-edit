"""Giai đoạn A: xóa dự án an toàn, nhật ký, và giao diện không rò rỉ (overlay/nút), tìm kiếm chuyển nhượng hoạt động."""
import os, sys, types, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import core_editor as ce
import test_core_editor as tce


class Core(tce.T):
    def loaded(self):
        self.ed.import_files([self.src]); self.ed.load(); return self.ed

    def test_nothing_deletes_inputs_automatically(self):
        ed = self.loaded(); fp = ed._fingerprint()
        ed.restore(); ed.clean_temp(); ed.clear_cache(outputs=True, backups=True, temp=True); ed.discard(); ed.cache_info(); ce.get_editor(ed.work)
        self.assertEqual(ed._fingerprint(), fp); self.assertTrue(ed.status()['apk']); self.assertTrue(ed.loaded)

    def test_clear_project_is_explicit_and_safe(self):
        ed = self.loaded(); ed.link_cards([5, 6]); ed.set_hidden(3, True)
        self.assertRaisesRegex(ValueError, 'chưa áp dụng', ed.clear_project)  # có nháp -> từ chối
        self.assertTrue(ed.status()['apk']); self.assertEqual(ed.pending()['hidden'], 1)
        res = ed.apply(); ed.discard(); self.assertTrue(os.listdir(ed.outputs) and os.listdir(ed.backups))
        before = ed.cache_info()['inputs']; self.assertGreater(before, 0)
        freed = ed.clear_project()  # không còn nháp -> xóa được; mặc định giữ bản xuất/sao lưu
        self.assertGreaterEqual(freed, before); self.assertEqual(ed.cache_info()['inputs'], 0)
        self.assertFalse(ed.status()['apk']); self.assertFalse(ed.loaded); self.assertIsNone(ed.catalog); self.assertIsNone(ed.raw)
        self.assertTrue(os.listdir(ed.outputs) and os.listdir(ed.backups)); self.assertEqual(ed.card_groups, [[5, 6]])
        self.assertIsNone(ed.restore()); self.assertTrue(ed.needs_reload()); self.assertRaises(ValueError, ed.query_players)
        self.assertTrue(os.path.isdir(os.path.join(ed.inputs, 'avatars')))
        ed.import_files([self.src]); self.assertEqual(ed.load()['mode'], 'full')  # nạp lại bình thường
        ed.set_hidden(3, True); ed.clear_project(include_outputs=True, include_backups=True, force=True)
        self.assertEqual(os.listdir(ed.outputs), []); self.assertEqual(os.listdir(ed.backups), []); self.assertFalse(ed.loaded)

    def test_log(self):
        ed = self.ed; self.assertEqual(ed.read_log(), [])
        self.assertRaises(ValueError, ed.load)  # chưa có APK -> lỗi được ghi lại
        lines = ed.read_log(); self.assertTrue(any('[ERROR] load:' in l for l in lines)); self.assertTrue(any('Bắt đầu: load' in l for l in lines))
        for i in range(6000): ed.log('dòng %d ' % i + 'x' * 60)
        self.assertLess(os.path.getsize(ed.log_path), ce.LOG_MAX * 1.1); self.assertIn('dòng 5999', ed.read_log(1)[0])
        ed.clear_log(); self.assertEqual(ed.read_log(), [])


class InlineThread:
    def __init__(self, target=None, daemon=None): self.t = target
    def start(self): self.t()


class InlineTimer:
    def __init__(self, delay, fn): self.fn = fn
    def cancel(self): pass
    def start(self): self.fn()


def make_fake_flet(made):
    fake = mock.MagicMock()
    def rec(name, **base):
        def make(*args, **kw):
            o = types.SimpleNamespace(**{**base, **kw}); o.update = lambda: None
            if args and name in ('Text', 'TextButton'): o.value = args[0] if name == 'Text' else o.__dict__.get('value')
            if args and name == 'SnackBar': o.content = args[0]
            if args and name == 'TextButton': o.text = args[0]
            made.setdefault(name, []).append(o); return o
        return make
    for name, base in (('TextField', {'value': ''}), ('Switch', {'value': False}), ('Dropdown', {'value': None, 'options': []}), ('ListView', {'controls': []}),
                       ('ListTile', {}), ('Text', {'value': ''}), ('AlertDialog', {'open': False, 'actions': []}), ('TextButton', {}), ('SnackBar', {'open': False}),
                       ('ElevatedButton', {'disabled': False}), ('OutlinedButton', {}), ('Checkbox', {'value': False}), ('ProgressBar', {'visible': False}), ('Slider', {'value': 0}), ('Image', {})):
        setattr(fake, name, rec(name, **base))
    fake.dropdown = types.SimpleNamespace(Option=rec('Option'))  # ghi lại các lựa chọn của ô chọn
    return fake


class UI(tce.T):
    def boot(self):
        self.ed.import_files([self.src]); self.made = {}
        fake = self.fake = make_fake_flet(self.made)
        page = types.SimpleNamespace(overlay=[], update=lambda: None, add=lambda *a: None, data=None, on_disconnect=None)
        def popen(d): d.open = True; (d not in page.overlay) and page.overlay.append(d)
        def pclose(d): d.open = False
        page.open, page.close = popen, pclose
        patches = [mock.patch.dict(sys.modules, {'flet': fake}), mock.patch.dict(os.environ, {'FLET_APP_STORAGE_DATA': os.path.join(self.tmp, 'work'), 'FLET_APP_STORAGE_TEMP': ''})]
        for p in patches: p.start(); self.addCleanup(p.stop)
        sys.modules.pop('main', None); self.addCleanup(sys.modules.pop, 'main', None)
        import main
        for p in (mock.patch.object(main.threading, 'Thread', InlineThread), mock.patch.object(main.threading, 'Timer', InlineTimer)): p.start(); self.addCleanup(p.stop)
        main.main(page); return main, page

    def lists(self): return self.made['ListView']

    def test_transfer_search_filters(self):
        main, page = self.boot(); self.assertTrue(main.ED.loaded)
        t_query = [t for t in self.made['TextField'] if t.label == 'Tìm cầu thủ'][0]
        t_results = [l for l in self.lists() if getattr(l, 'height', None) == 160][0]
        total = len(t_results.controls); self.assertGreater(total, 1)
        t_query.value = 'an5'; t_query.on_change(None)
        titles = [c.title.value for c in t_results.controls]; self.assertTrue(titles); self.assertTrue(all('An5' in t for t in titles)); self.assertLess(len(titles), total)

    def test_dialogs_and_buttons_do_not_leak(self):
        main, page = self.boot()
        player_list = [l for l in self.lists() if getattr(l, 'expand', False)][0]; self.assertTrue(player_list.controls)
        base_overlay, base_buttons, base_slots = len(page.overlay), len(page.data['buttons']), len(page.data['slot_buttons'])
        for i in range(30):
            player_list.controls[i % len(player_list.controls)].on_click(None)
            dlg = page.overlay[-1]; self.assertTrue(dlg.open); dlg.actions[1].on_click(None)  # 'Hủy'
        self.assertEqual(len(page.overlay), base_overlay)
        # lưu nháp -> dùng lại MỘT SnackBar, hộp thoại cũng được gỡ
        player_list.controls[0].on_click(None); page.overlay[-1].actions[0].on_click(None)
        self.assertEqual(len(page.overlay), base_overlay); self.assertEqual(len(self.made['SnackBar']), 1)
        self.assertEqual((len(page.data['buttons']), len(page.data['slot_buttons'])), (base_buttons, base_slots))
        self.assertEqual(main.ED.pending()['players'], 1)

    def test_clear_project_button(self):
        main, page = self.boot(); base = len(page.overlay)
        clear_btn = [b for b in self.made['ElevatedButton'] if b.text == 'Xóa dự án đã nạp…'][0]
        clear_btn.on_click(None); dlg = page.overlay[-1]; dlg.actions[1].on_click(None)  # Hủy: không xóa gì
        self.assertTrue(main.ED.status()['apk']); self.assertTrue(main.ED.loaded); self.assertEqual(len(page.overlay), base)
        clear_btn.on_click(None); page.overlay[-1].actions[0].on_click(None)  # Xóa dự án
        self.assertFalse(main.ED.status()['apk']); self.assertFalse(main.ED.loaded); self.assertEqual(len(page.overlay), base)
        self.assertEqual([l.controls for l in self.lists() if getattr(l, 'expand', False)][0], [])


for cls, keep in ((Core, ('test_nothing_deletes_inputs_automatically', 'test_clear_project_is_explicit_and_safe', 'test_log')),
                  (UI, ('test_transfer_search_filters', 'test_dialogs_and_buttons_do_not_leak', 'test_clear_project_button'))):
    for name in [n for n in dir(tce.T) if n.startswith('test_')]:
        if name not in keep: setattr(cls, name, None)
del cls, keep, name  # tránh bị unittest thu thập lớp lần nữa qua biến vòng lặp
if __name__ == '__main__': unittest.main()
