"""Chạy main(page) với flet giả: bắt lỗi tên/cú pháp lúc dựng giao diện và kiểm tra tự khôi phục khi kết nối lại."""
import os, shutil, sys, tempfile, threading, unittest
from unittest import mock
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_core_editor as tce


class Inline:  # chạy "luồng nền" ngay tại chỗ để test xác định
    def __init__(self, target=None, daemon=None): self.t = target
    def start(self): self.t()


class T(tce.T):
    def test_main_builds_and_restores_on_reconnect(self):
        import types
        fake = mock.MagicMock()
        fake.TextField = lambda *a, **k: types.SimpleNamespace(value=k.get('value', ''))
        fake.Switch = lambda *a, **k: types.SimpleNamespace(value=False)
        fake.Dropdown = lambda *a, **k: types.SimpleNamespace(value=k.get('value'), options=[])
        with mock.patch.dict(sys.modules, {'flet': fake}):
            sys.modules.pop('main', None)
            with mock.patch.dict(os.environ, {'FLET_APP_STORAGE_DATA': os.path.join(self.tmp, 'work'), 'FLET_APP_STORAGE_TEMP': ''}):
                import main
                self.addCleanup(sys.modules.pop, 'main', None)
                self.ed.import_files([self.src])  # tệp đã nằm trong inputs/ của thư mục làm việc
                with mock.patch.object(main.threading, 'Thread', Inline):
                    page1 = mock.MagicMock(); main.main(page1)           # phiên 1: tự khôi phục
                    self.assertTrue(main.ED.loaded)
                    n = len(main.ED.list_players(''))
                    page2 = mock.MagicMock(); main.main(page2)           # kết nối lại: không mất dữ liệu
                    self.assertTrue(main.ED.loaded); self.assertEqual(len(main.ED.list_players('')), n)
                    page2.add.assert_called()
                    self.assertFalse(main.TASK['busy'])
                    self.assertIs(main.ED, main.get_editor(os.path.join(self.tmp, 'work')))


for name in [n for n in dir(tce.T) if n.startswith('test_')]:
    setattr(T, name, None)  # không chạy lại các test của lớp cha
T.test_main_builds_and_restores_on_reconnect = T.__dict__['test_main_builds_and_restores_on_reconnect']
if __name__ == '__main__': unittest.main()
