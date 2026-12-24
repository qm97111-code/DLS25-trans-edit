"""DLS25 Editor (Android, Flet). Giao diện mỏng: toàn bộ logic nằm ở core_editor.py."""
import atexit
import os
import threading

import flet as ft

from core_editor import get_editor, page_window
from modules import p40_player_db as p40
from modules import p50_transfers_sync as p50
from modules import p70_image as p70

TASK = {'busy': False}
DATA = os.getenv('FLET_APP_STORAGE_DATA') or os.path.join(os.path.expanduser('~'), '.dls25_editor')
DOWNLOAD = '/storage/emulated/0/Download'
SELECTS = {
    'foot': p40.foot_options,  # chỉ Trái / Phải / Hai chân
    'position': p40.position_options,  # 3 mã trung vệ gộp thành một 'CB · Trung vệ'
    'socks': lambda: [f'{k} - {v}' for k, v in p40.SOCKS.items()],
    'body': lambda: [f'{k} - {v}' for k, v in p40.BODY_TYPES.items()],
    'card_type': lambda: [f'{k} - {v}' for k, v in p40.CARD_TYPES.items()],
    'hair_color': lambda: [f'{i} - {v}' for i, v in enumerate(p40.HAIR_COLORS)],
    'beard': lambda: [f'{i} - {v}' for i, v in enumerate(p40.BEARD_STYLES)],
}
LABELS = {'first': 'Tên', 'last': 'Họ', 'nickname': 'Tên trong game', 'country': 'Quốc gia (mã)', 'height': 'Chiều cao',
          'foot': 'Chân thuận', 'position': 'Vị trí', 'socks': 'Tất', 'body': 'Thân hình', 'face': 'Mặt (mã)',
          'hair': 'Kiểu tóc (mã)', 'hair_color': 'Màu tóc', 'beard': 'Râu', 'card_type': 'Loại thẻ', 'card_year': 'Năm Special'}
MY_TEAM = p50.MY_TEAM
FREE_AGENT = p50.FREE_AGENT
PENDING_LABELS = {'players': 'Cầu thủ đã sửa', 'teams': 'Đội đã sửa', 'lineups': 'Đội hình đã đổi', 'transfers': 'Chuyển nhượng', 'hidden': 'Cầu thủ đã ẩn / bật lại',
                  'deleted': 'Cầu thủ sẽ xóa', 'created': 'Cầu thủ tạo mới'}
PAGE_SIZE = 100
RARITY = ('Thường', 'Hiếm', 'Huyền thoại')
SORT_OPTIONS = [('none', 'Không sắp xếp'), ('ovr_desc', 'OVR cao → thấp'), ('ovr_asc', 'OVR thấp → cao'), ('price_desc', 'Giá cao → thấp'),
                ('price_asc', 'Giá thấp → cao'), ('name_asc', 'Tên A → Z'), ('name_desc', 'Tên Z → A'),
                ('pos_asc', 'Vị trí: GK → tiền đạo'), ('pos_desc', 'Vị trí: tiền đạo → GK')]
TEMP = os.getenv('FLET_APP_STORAGE_TEMP')
ED = get_editor(DATA, temp_dirs=[TEMP] if TEMP else [])  # dùng chung cho mọi phiên giao diện
atexit.register(ED.clean_temp)  # chỉ dọn tệp tạm, không bao giờ đụng inputs/


def fmt_size(n):
    for unit in ('B', 'KB', 'MB', 'GB'):
        if n < 1024 or unit == 'GB':
            return ('%d %s' % (n, unit)) if unit == 'B' else '%.1f %s' % (n, unit)
        n /= 1024


def main(page: ft.Page):
    page.title = 'DLS25 Editor'
    page.theme_mode = ft.ThemeMode.DARK
    page.padding = 8
    ed = ED
    buttons = []
    progress, progress_text = ft.ProgressBar(visible=False), ft.Text('', size=12)
    page.on_disconnect = lambda e: ED.clean_temp()
    ctx = {'purpose': None, 'result': None, 'callback': None}
    picker = ft.FilePicker()
    page.overlay.append(picker)

    snack = ft.SnackBar(ft.Text(''))  # MỘT thanh thông báo dùng lại (tạo mới mỗi lần làm overlay phình ra gây chậm)
    page.overlay.append(snack)

    def say(text):
        snack.content.value = str(text)
        snack.open = True
        page.update()

    def _drop(dlg):
        try:
            page.overlay.remove(dlg)
        except ValueError:
            pass

    def open_dialog(dlg):
        dlg.on_dismiss = lambda e, d=dlg: _drop(d)
        page.open(dlg)

    def close_dialog(dlg):
        try:
            page.close(dlg)
        finally:
            _drop(dlg)  # gỡ khỏi overlay để không tích tụ sau mỗi lần mở
        page.update()

    def fail(e):
        ED.log('Giao diện: %s' % e, 'ERROR')
        dlg = ft.AlertDialog(title=ft.Text('Có lỗi'), content=ft.Text(str(e)), actions=[ft.TextButton('Đóng', on_click=lambda _: close_dialog(dlg))])
        open_dialog(dlg)

    def safe(fn):  # lỗi trong luồng/handler giao diện phải hiện ra, không được nuốt im lặng
        def wrapper(*a, **k):
            try:
                return fn(*a, **k)
            except Exception as e:
                fail(e)
        return wrapper

    def refresh(*controls):  # cập nhật cục bộ; lỗi thì cập nhật cả trang
        try:
            for c in controls:
                c.update()
        except Exception:
            page.update()

    def debounced(fn, delay=0.2):  # chờ người dùng ngừng gõ rồi mới lọc
        state = {'timer': None}

        def handler(_=None):
            if state['timer']:
                state['timer'].cancel()
            state['timer'] = threading.Timer(delay, fn)
            state['timer'].start()
        return handler

    def dbtn(text, on_click=None):  # nút trong hộp thoại: không đăng ký vào danh sách khóa nút
        return ft.ElevatedButton(text=text, on_click=on_click)

    def btn(text, on_click=None):
        b = ft.ElevatedButton(text=text, on_click=on_click)
        buttons.append(b)
        return b

    def set_busy(flag, label=''):
        for b in buttons + slot_buttons:
            b.disabled = flag
        progress.visible, progress_text.value = flag, (label if flag else '')
        try:
            page.update()
        except Exception:
            pass

    def bg(work, done=None, label='Đang xử lý...'):
        if TASK['busy'] or ED.current_task:
            return say('Đang xử lý tác vụ trước, vui lòng đợi.')
        TASK['busy'] = True
        set_busy(True, label)

        def run():
            err, result = None, None
            try:
                result = work()
            except Exception as e:  # hiển thị lỗi cho người dùng, không làm sập app
                err = e
            TASK['busy'] = False
            set_busy(False)
            if err:
                return fail(err)
            if done:
                try:
                    done(result)
                except Exception as e:
                    return fail(e)
            try:
                page.update()
            except Exception:
                pass
        threading.Thread(target=run, daemon=True).start()

    def on_pick(e: ft.FilePickerResultEvent):
        cb = ctx['callback']
        if cb:
            cb([f.path for f in (e.files or []) if f.path] if e.files is not None else [], e.path)
    picker.on_result = on_pick

    def pick(callback, directory=False, images=False, single=False):
        ctx['callback'] = callback
        if directory:
            picker.get_directory_path()
        else:
            picker.pick_files(allow_multiple=not (images or single), file_type=ft.FilePickerFileType.IMAGE if images else ft.FilePickerFileType.ANY)

    # ---------------------------------------------------------------- Nhập
    status = ft.Text('Chưa nạp dữ liệu.')
    report = ft.Column()

    slot_rows, slot_buttons = ft.Column(), []

    def refresh_status():
        st = ed.status()
        state = 'Chưa nạp' if not ed.loaded else 'CẦN NẠP LẠI (tệp đã đổi)' if ed.needs_reload() else 'Đã nạp'
        status.value = 'Chế độ: %s · %s' % ({'full': 'đủ dữ liệu', 'apk': 'chỉ APK', 'partial': 'THIẾU tệp'}[st['mode']], state)

    def refresh_slots():
        rows = []
        slot_buttons.clear()
        for r in ed.files_status():
            info = ('%d ảnh' % r['size']) if r['kind'] == 'avatar' else fmt_size(r['size'])
            b = ft.ElevatedButton(text='Chọn', on_click=lambda _, k=r['kind']: pick(lambda paths, _d: do_import_as(k, paths), single=True))
            slot_buttons.append(b)
            rows.append(ft.Row([ft.Text(('✓ ' if r['present'] else '✗ ') + r['label'] + (' · ' + info if r['present'] else ''), size=13, expand=True), b]))
        slot_rows.controls = rows
        refresh_status()

    def drop_cache_copy(paths):
        for p in paths:  # bản sao tạm do bộ chọn tệp tạo ra: xóa để đỡ tốn bộ nhớ
            if '/cache/' in p.replace('\\', '/') and os.path.isfile(p):
                try:
                    os.remove(p)
                except OSError:
                    pass

    def do_import_as(kind, paths):
        if not paths:
            return

        def work():
            try:
                return ed.import_as(kind, paths[0])
            finally:
                drop_cache_copy(paths)
        bg(work, lambda _: (say('Đã nhập tệp.'), refresh_slots()), 'Đang nhập tệp...')

    def do_import(paths, _):
        if not paths:
            return

        def work():
            try:
                return ed.import_files(paths)
            finally:
                drop_cache_copy(paths)

        def done(rows):
            report.controls = [ft.Text(('✓ ' if not err else '✗ ') + f'{name} → {kind or "bỏ qua"}' + (f': {err}' if err else ''), size=12) for name, kind, err in rows]
            refresh_slots()
        bg(work, done, 'Đang nhập tệp...')

    def do_compat():
        if not ed.loaded:
            return say('Hãy nạp dữ liệu trước.')
        bg(ed.compat_report, lambda lines: (setattr(report, 'controls', [ft.Text(l, size=12, selectable=True) for l in lines]), page.update()), 'Đang kiểm tra bản game...')

    def do_load(_):
        def done(info):
            say('Đã nạp: %(players)d cầu thủ, %(teams)d đội, %(owned)d trong đội bạn.' % info)
            status.value = 'Đã nạp (%s): %d cầu thủ · %d đội' % (info['mode'], info['players'], info['teams'])
            fill_players(); fill_teams(); fill_transfer(); fill_templates(); refresh_slots()
        bg(ed.load, done, 'Đang tải dữ liệu...')

    tab_import = ft.Column([
        ft.Text('Chọn từng tệp (nút "Chọn" ở mỗi dòng) hoặc nhiều tệp/zip/tar cùng lúc. Có thể nhập nối tiếp nhiều lần.', size=13),
        slot_rows, btn('Chọn nhiều tệp / zip…', on_click=lambda _: pick(do_import)),
        btn('Nạp dữ liệu', on_click=do_load), status, report,
        btn('Kiểm tra tương thích bản game', on_click=lambda _: do_compat()),
        ft.Text('Lưu ra Download cần bật "Quyền truy cập mọi tệp" cho app trong Cài đặt Android.', size=12, italic=True)], scroll=ft.ScrollMode.AUTO, expand=True)

    # ---------------------------------------------------------------- Cầu thủ
    q_player, owned_only = ft.TextField(label='Tìm cầu thủ (tên/ID/đội)', expand=True), ft.Switch(label='Đội tôi')
    sort_dd = ft.Dropdown(label='Sắp xếp', value='none', options=[ft.dropdown.Option(key=k, text=t) for k, t in SORT_OPTIONS])
    player_list, pager, count_text = ft.ListView(expand=True), ft.Row(scroll=ft.ScrollMode.AUTO), ft.Text('', size=12)
    pstate, debounce = {'page': 1}, {'timer': None}

    @safe
    def fill_players(_=None, reset=True):
        if not ed.loaded:
            return
        if reset:
            pstate['page'] = 1
        res = ed.query_players(q_player.value or '', owned_only.value, sort_dd.value or 'none', pstate['page'], PAGE_SIZE)
        pstate['page'] = res['page']
        player_list.controls = [ft.ListTile(title=ft.Text(r['name'], size=13), subtitle=ft.Text(f"{r['team']} · ID {r['pid']} · {r['abbr']}" + (' · SẼ XÓA' if r['deleted'] else ' · ẨN' if r['hidden'] else ' · MỚI' if r['created'] else ''), size=11),
                                            trailing=ft.Text(f"OVR {r['ovr']}\n{r['price']:,}", size=11, text_align=ft.TextAlign.RIGHT),
                                            on_click=lambda _, p=r['pid']: open_player(p)) for r in res['rows']]
        count_text.value = f"{res['total']:,} cầu thủ · trang {res['page']}/{res['pages']}"
        cur, total = res['page'], res['pages']
        controls = [ft.TextButton(text='‹ Trước', disabled=cur <= 1, on_click=lambda _: go_page(cur - 1))]
        for n in page_window(cur, total):
            controls.append(ft.Text('…') if n is None else ft.Text(f'[{n}]', weight=ft.FontWeight.BOLD) if n == cur
                            else ft.TextButton(text=str(n), on_click=lambda _, n=n: go_page(n)))
        controls.append(ft.TextButton(text='Sau ›', disabled=cur >= total, on_click=lambda _: go_page(cur + 1)))
        pager.controls = controls
        refresh(player_list, pager, count_text)

    def go_page(n):
        pstate['page'] = n
        fill_players(reset=False)

    def search_changed(_=None):  # chống giật: chờ 200ms sau lần gõ cuối rồi mới lọc
        if debounce['timer']:
            debounce['timer'].cancel()
        debounce['timer'] = threading.Timer(0.2, fill_players)
        debounce['timer'].start()
    q_player.on_change, owned_only.on_change, sort_dd.on_change = search_changed, fill_players, fill_players

    def open_appearance(fields, only=None):
        q, res = ft.TextField(label='Tìm cầu thủ mẫu (vd: Ronaldo)'), ft.ListView(height=180)
        info, state = ft.Text('', size=12, selectable=True), {'ref': None}

        def choose(pid_):
            a = ed.appearance(pid_)
            state['ref'] = a
            info.value = f"{a['name']} (ID {a['pid']})\n" + '\n'.join(f'{LABELS[k]}: {v}' for k, v in a['fields'].items()) + '\nHex: ' + a['hex']
            page.update()

        def search(_=None):
            res.controls = [ft.ListTile(title=ft.Text(f"{r['name']} · {r['team']} · {r['pid']}", size=12), on_click=lambda _, p=r['pid']: choose(p))
                            for r in ed.query_players(q.value or '', per_page=20)['rows']]
            page.update()

        def copy_all(_):
            if not state['ref']:
                return say('Hãy chọn cầu thủ mẫu trước.')
            for k, v in state['ref']['fields'].items():
                if only is None or k in only:
                    fields[k].value = v
            close_dialog(dlg)
            say('Đã copy ngoại hình vào form — nhớ bấm "Áp dụng".')
            page.update()
        q.on_change = search
        dlg = ft.AlertDialog(modal=True, title=ft.Text('Tra mã quốc tịch' if only == ('country',) else 'Mẫu ngoại hình'), content=ft.Column([q, res, info], scroll=ft.ScrollMode.AUTO, height=420, width=340),
                             actions=[ft.TextButton('Dùng mã quốc tịch này' if only == ('country',) else 'Copy sang form', on_click=copy_all), ft.TextButton('Đóng', on_click=lambda _: close_dialog(dlg))])
        open_dialog(dlg)
        search()

    def open_links(pid_):
        sugg = ed.suggest_links(pid_)
        checks = {r['pid']: ft.Checkbox(label=f"{r['name']} · {r['team']} · {r['pid']}", value=False) for r in sugg}
        manual = ft.TextField(label='Hoặc nhập ID cầu thủ cần liên kết')
        now = ed.linked_cards(pid_)
        current = ft.Text('Đang liên kết: ' + (', '.join(f"{ed.catalog['players'][str(p)]['name']} ({p})" for p in now) or 'chưa có'), size=12)

        def link(_):
            try:
                ids = [p for p, c in checks.items() if c.value] + ([int(manual.value)] if (manual.value or '').strip() else [])
                ed.link_cards([pid_] + ids)
            except Exception as e:
                return fail(e)
            close_dialog(dlg)
            say('Đã liên kết thẻ cùng cầu thủ.')

        def unlink(_):
            ed.unlink_card(pid_)
            close_dialog(dlg)
            say('Đã gỡ khỏi nhóm liên kết.')
        dlg = ft.AlertDialog(modal=True, title=ft.Text(f'Liên kết thẻ · {pid_}'),
                             content=ft.Column([current, ft.Text('Gợi ý (cùng tên):', size=12), *checks.values(), manual], scroll=ft.ScrollMode.AUTO, height=360, width=340),
                             actions=[ft.TextButton('Liên kết', on_click=link), ft.TextButton('Gỡ liên kết', on_click=unlink), ft.TextButton('Đóng', on_click=lambda _: close_dialog(dlg))])
        open_dialog(dlg)

    def open_image_editor(path, on_done):
        try:
            work = p70.load_working(path)
        except Exception as e:
            return fail(e)
        mode = ft.Dropdown(label='Kiểu cắt', value='center', options=[ft.dropdown.Option(key='center', text='Cắt vuông ở giữa'),
                                                                     ft.dropdown.Option(key='top', text='Ưu tiên phần trên (khuôn mặt)'),
                                                                     ft.dropdown.Option(key='fit', text='Giữ nguyên tỉ lệ (viền trong suốt)')])
        zoom, dx, dy = ft.Slider(min=1, max=4, value=1, divisions=30), ft.Slider(min=-1, max=1, value=0, divisions=40), ft.Slider(min=-1, max=1, value=0, divisions=40)
        img = ft.Image(src_base64=p70.preview_b64(p70.fit_square(work)), width=200, height=200)

        def current():
            return p70.fit_square(work, mode.value or 'center', zoom.value, dx.value, dy.value)

        @safe
        def render(_=None):
            img.src_base64 = p70.preview_b64(current())
            refresh(img)
        for c in (mode, zoom, dx, dy):
            c.on_change = render

        def use(_):
            png = p70.to_png(current())
            close_dialog(dlg)
            on_done(png)
        dlg = ft.AlertDialog(modal=True, title=ft.Text('Chỉnh ảnh 256×256'),
                             content=ft.Column([img, mode, ft.Text('Phóng to', size=12), zoom, ft.Text('Dịch ngang', size=12), dx, ft.Text('Dịch dọc', size=12), dy],
                                               scroll=ft.ScrollMode.AUTO, height=460, width=340),
                             actions=[ft.TextButton('Dùng ảnh này', on_click=use), ft.TextButton('Hủy', on_click=lambda _: close_dialog(dlg))])
        open_dialog(dlg)

    def avatar_controls(initial, allow_remove=True):
        """Khối ảnh đại diện: Chọn ảnh (có chỉnh), Xóa ảnh (về ảnh in-game), Bỏ chọn. ctl['bytes'] = PNG 256x256; ctl['remove'] = xóa."""
        ctl, label = {'bytes': None, 'remove': False}, ft.Text(initial, size=12)

        def reset(text=None):
            ctl['bytes'], ctl['remove'] = None, False
            label.value = text or initial
            refresh(label)

        def got_image(png):
            ctl['bytes'], ctl['remove'] = png, False
            label.value = 'Ảnh mới đã chỉnh 256×256 (nhớ bấm Áp dụng)'
            refresh(label)

        def remove(_):
            ctl['bytes'], ctl['remove'] = None, True
            label.value = 'Sẽ XÓA ảnh → game dùng ảnh ngoại hình in-game (nhớ bấm Áp dụng)'
            refresh(label)
        buttons_row = [dbtn('Chọn ảnh…', lambda _: pick(lambda paths, _d: open_image_editor(paths[0], got_image) if paths else None, images=True))]
        if allow_remove:
            buttons_row.append(dbtn('Xóa ảnh', remove))
        buttons_row.append(ft.TextButton('Bỏ chọn', on_click=lambda _: reset()))
        return ft.Column([label, ft.Row(buttons_row, wrap=True, spacing=6)]), ctl, reset

    def build_fields(form):
        fields, rows = {}, []
        for key, label in LABELS.items():
            if key in SELECTS:
                options = SELECTS[key]()
                shown = form[key]
                if key == 'foot' and p40.FOOT_LABEL.get(int(shown.split(' - ')[0])) == 'Hai chân':
                    shown = '3 - Hai chân'  # mã 2 và 3 cùng hiển thị "Hai chân"; không đổi nếu bạn không chọn lại
                if key == 'position' and int(shown.split(' - ')[0]) in p40.CB_CODES:
                    shown = '5 - ' + p40.POSITIONS[5][0]  # cả 3 mã CB hiển thị là một; giữ mã gốc nếu bạn không đổi
                if shown not in options:
                    options.append(shown)
                fields[key] = ft.Dropdown(label=label, value=shown, options=[ft.dropdown.Option(o) for o in options])
            else:
                fields[key] = ft.TextField(label=label, value=str(form[key]))
            rows.append(fields[key])
        hex_box = ft.TextField(label='Mã hex ngoại hình (dán vào rồi bấm Áp dụng)', dense=True)

        def apply_hex(_):
            try:
                got = p40.appearance_from_hex(hex_box.value or '')
            except ValueError as e:
                return fail(e)
            for k, v in got.items():
                fields[k].value = v
            page.update()
            say('Đã điền mã hex vào form — nhớ bấm "Áp dụng".')
        rows.append(hex_box)
        rows.append(dbtn('Áp dụng mã hex', apply_hex))
        return fields, rows

    def open_player(pid):
        try:
            form = ed.player_form(pid)
        except Exception as e:
            return fail(e)
        fields, rows = build_fields(form)
        st_av = ed.avatar_state(pid)
        now = ('đã xóa (dùng ảnh in-game)' if st_av['disabled'] else 'ảnh do bạn nạp' if st_av['override'] else 'ảnh gốc của game (nếu có)')
        pend = {'remove': ' · đang chờ XÓA', 'set': ' · đang chờ ảnh mới'}.get(st_av['pending'], '')
        av_ctl_box, av, _reset_av = avatar_controls(f'Ảnh đại diện hiện tại: {now}{pend}')
        rows.append(av_ctl_box)
        stats = {}
        rows.append(ft.Text('Chỉ số cầu thủ (thang 0-100, như trong game)', weight=ft.FontWeight.BOLD))
        for index, abbr, label, shown in p40.stats_for_display(form['current']):  # một bộ chỉ số duy nhất (chỉ số hiện tại)
            stats[index] = ft.TextField(label=f'{abbr} · {label}', value=str(shown), dense=True)
            rows.append(stats[index])

        flags = ed.player_flags(pid)

        def toggle_hidden(_):
            try:
                ed.set_hidden(pid, not flags['hidden'])
            except Exception as e:
                return fail(e)
            close_dialog(dlg)
            fill_players(reset=False)
            say('Đã bật lại cầu thủ (nháp).' if flags['hidden'] else 'Đã ẩn cầu thủ (nháp).')

        def do_delete(_):
            close_dialog(confirm)
            try:
                ed.delete_player(pid)
            except Exception as e:
                return fail(e)
            close_dialog(dlg)
            fill_players(reset=False)
            say('Đã đánh dấu xóa cầu thủ (nháp, thực hiện khi áp dụng).')

        def undo_delete(_):
            ed.cancel_delete(pid)
            close_dialog(dlg)
            fill_players(reset=False)
            say('Đã hoàn tác xóa.')
        confirm = ft.AlertDialog(title=ft.Text('Xóa hẳn cầu thủ?'), content=ft.Text(f'Cầu thủ {pid} sẽ bị xóa khỏi dữ liệu khi bạn áp dụng. Muốn giữ dữ liệu để bật lại sau này, hãy dùng "Ẩn".'),
                                 actions=[ft.TextButton('Xóa hẳn', on_click=do_delete), ft.TextButton('Hủy', on_click=lambda _: close_dialog(confirm))])
        compact = ft.ButtonStyle(padding=ft.padding.symmetric(horizontal=4))
        if flags['deleted']:
            row1 = ft.Row([ft.OutlinedButton(text='Hoàn tác xóa', on_click=undo_delete, expand=True, style=compact)])
        else:
            row1 = ft.Row([ft.OutlinedButton(text='Bật lại' if flags['hidden'] else 'Ẩn', on_click=toggle_hidden, expand=True, style=compact),
                           ft.OutlinedButton(text='Xóa hẳn', on_click=lambda _: open_dialog(confirm), expand=True, style=compact)], spacing=6)
        row2 = ft.Row([ft.OutlinedButton(text='Mẫu ngoại hình', on_click=lambda _: open_appearance(fields), expand=True, style=compact),
                       ft.OutlinedButton(text='Liên kết thẻ', on_click=lambda _: open_links(pid), expand=True, style=compact)], spacing=6)
        rows.insert(0, ft.Column([row1, row2], spacing=4))
        linked = ed.linked_cards(pid)
        if linked:
            rows.insert(1, ft.Text('Cùng cầu thủ: ' + ', '.join(f"{ed.catalog['players'][str(p)]['name']} ({p})" for p in linked), size=12))

        if pid in ed.player_edits:
            rows.insert(0, ft.Text('Đang hiển thị bản đã áp dụng (chưa dựng APK).', size=12, italic=True))

        def save(_):
            values = dict(form)
            values.update({k: c.value for k, c in fields.items()})
            values['foot'] = p40.normalize_foot(values['foot'], form['foot'])
            values['position'] = p40.normalize_position(values['position'], form['position'])
            values['avatar'] = av['bytes'] if av['bytes'] else p40.AVATAR_REMOVE if av['remove'] else ''
            try:
                nb, nc = p40.stats_from_single([stats[k].value for k in range(10)], form['base'], form['current'])
                values['base'], values['current'] = [str(v) for v in nb], [str(v) for v in nc]
            except ValueError as e:
                return fail(e)
            bg(lambda: ed.edit_player(pid, values), lambda _: (close_dialog(dlg), fill_players(reset=False), say('Đã áp dụng cho cầu thủ %d (dùng nút "Sao lưu và dựng APK mới" để tạo APK).' % pid)), 'Đang áp dụng...')
        dlg = ft.AlertDialog(modal=True, title=ft.Text(f'Cầu thủ {pid}'), content=ft.Column(rows, scroll=ft.ScrollMode.AUTO, height=420, width=340),
                             actions=[ft.TextButton('Áp dụng', on_click=save), ft.TextButton('Hủy', on_click=lambda _: close_dialog(dlg))])
        open_dialog(dlg)

    tab_players = ft.Column([ft.Row([q_player, owned_only]), sort_dd, count_text, pager, player_list], expand=True)

    # ---------------------------------------------------------------- Đội
    q_team, team_list = ft.TextField(label='Tìm đội'), ft.ListView(expand=True)

    def team_rows():
        names = ed.team_names()
        ids = set(map(int, names)) | set(ed.native_teams)
        term = p40.search_text(q_team.value or '')
        return sorted(((names.get(str(t), f'Đội ID {t}'), t) for t in ids if term in p40.search_text(names.get(str(t), f'Đội ID {t}')) or term in str(t)))

    @safe
    def fill_teams(_=None):
        if ed.loaded:
            team_list.controls = [ft.ListTile(title=ft.Text(f'{n} · {t}', size=13), on_click=lambda _, t=t: open_team(t)) for n, t in team_rows()[:200]]
            refresh(team_list)
    q_team.on_change = debounced(fill_teams)

    def pname(pid):
        return ed.catalog['players'].get(str(pid), {}).get('name', str(pid))

    def open_team(tid):
        names = ed.team_names()
        name = ft.TextField(label='Tên đội', value=names.get(str(tid), ''))
        abbr = ft.TextField(label='Tên viết tắt', value=ed.abbreviations.get(str(tid), ''))
        logo = {'bytes': None}
        logo_text = ft.Text('Logo: giữ nguyên' if tid in ed.logos else 'Đội này chưa có logo gốc', size=12)

        def pick_logo(paths, _):
            if paths:
                logo['bytes'] = open(paths[0], 'rb').read()
                logo_text.value = 'Logo mới: ' + os.path.basename(paths[0])
                page.update()
        controls = [name, abbr, dbtn('Chọn logo…', on_click=lambda _: pick(pick_logo, images=True)), logo_text]
        team = ed.native_teams.get(tid)
        if team and len(team['players']) >= 11:
            codes = sorted(p50.formation_patterns(ed.native_teams))
            form = ft.Dropdown(label='Sơ đồ', value=str(team['formation']) if team['formation'] in codes else None,
                               options=[ft.dropdown.Option(key=str(c), text=f'{c} - {p50.formation_name(c)}') for c in codes])
            starters = ft.Dropdown(label='Đá chính', options=[ft.dropdown.Option(key=str(r['pid']), text=pname(r['pid'])) for r in team['players'][:11]])
            subs = ft.Dropdown(label='Dự bị', options=[ft.dropdown.Option(key=str(r['pid']), text=pname(r['pid'])) for r in team['players'][11:]])

            def apply_formation(_):
                try:
                    ed.set_formation(tid, int(form.value))
                    say('Đã lưu nháp sơ đồ.')
                except Exception as e:
                    fail(e)

            def swap(_):
                try:
                    ed.swap_lineup(tid, int(starters.value), int(subs.value))
                    say('Đã lưu nháp đổi người. Mở lại đội để xem.')
                except Exception as e:
                    fail(e)
            controls += [form, dbtn('Áp dụng sơ đồ', on_click=apply_formation), starters, subs, dbtn('Đổi chỗ', on_click=swap)]

        def save(_):
            try:
                ed.edit_team(tid, name=name.value if name.value != names.get(str(tid), '') else None,
                             abbreviation=abbr.value if abbr.value != ed.abbreviations.get(str(tid), '') else None, logo=logo['bytes'])
            except Exception as e:
                return fail(e)
            close_dialog(dlg)
            fill_teams()
            say('Đã lưu nháp đội.')
        dlg = ft.AlertDialog(modal=True, title=ft.Text(f'Đội {tid}'), content=ft.Column(controls, scroll=ft.ScrollMode.AUTO, height=420, width=340),
                             actions=[ft.TextButton('Lưu nháp', on_click=save), ft.TextButton('Đóng', on_click=lambda _: close_dialog(dlg))])
        open_dialog(dlg)

    tab_teams = ft.Column([q_team, team_list], expand=True)

    # ---------------------------------------------------------------- Tạo cầu thủ
    def player_picker(label):
        q, res, chosen, st = ft.TextField(label=label), ft.ListView(height=140), ft.Text('Chưa chọn', size=12), {'pid': None, 'on_pick': None}

        def pick_it(pid_):
            st['pid'] = pid_
            chosen.value = f"{ed.catalog['players'][str(pid_)]['name']} (ID {pid_})"
            refresh(chosen)
            if st['on_pick']:
                st['on_pick'](pid_)

        @safe
        def search(_=None):
            if not ed.loaded:
                return
            res.controls = [ft.ListTile(title=ft.Text(f"{r['name']} · {r['team']} · {r['pid']}", size=12), on_click=lambda _, p=r['pid']: pick_it(p))
                            for r in ed.query_players(q.value or '', per_page=15)['rows']]
            refresh(res)

        def clear(_=None):
            st['pid'] = None
            chosen.value = 'Chưa chọn'
            refresh(chosen)
        q.on_change = debounced(search)
        return ft.Column([q, res, ft.Row([chosen, ft.TextButton('Bỏ chọn', on_click=clear)])]), st, search, res

    link_ctl, link_state, link_search, link_res = player_picker('Liên kết với cầu thủ khác (bỏ trống = độc lập)')
    c_form, c_ctx = ft.Column(), {'fields': {}, 'stats': {}, 'base': None, 'form': None}
    c_club = ft.Dropdown(label='CLB (bỏ trống = cầu thủ tự do)')
    c_id = ft.TextField(label='ID mới (trống = tự gợi ý từ 30000)', width=260)
    c_preview, c_price_goal, c_price_hint = ft.Text('', size=13, weight=ft.FontWeight.BOLD), ft.TextField(label='Giá mong muốn (xu) - tùy chọn', width=260), ft.Text('', size=12)
    c_av_box, c_av, c_av_reset = avatar_controls('Chưa chọn ảnh (bỏ trống = dùng ảnh in-game)', allow_remove=False)

    def read_position():
        try:
            return int(str(c_ctx['fields']['position'].value).split(' - ')[0])
        except (KeyError, ValueError):
            return None

    def shown_stats():
        try:
            return [int(c_ctx['stats'][i].value) for i in range(10)]
        except (KeyError, ValueError):
            return None

    @safe
    def update_preview(_=None):
        pos, st = read_position(), shown_stats()
        if pos is None or st is None or any(not 0 <= v <= 100 for v in st):
            c_preview.value = 'OVR: hãy nhập chỉ số hợp lệ (0-100)'
            return refresh(c_preview)
        p = ed.preview(pos, st)
        c_preview.value = f"OVR {p['ovr']:.2f} (hiển thị {p['rating']}) · {RARITY[p['rarity']]} · Giá tự tính {p['price']:,} xu"
        goal = (c_price_goal.value or '').strip()
        if goal.isdigit():
            h = ed.ovr_for_price(int(goal), pos)
            c_price_hint.value = f"Game tính giá từ OVR nên không đặt giá riêng được. Để giá ≈ {int(goal):,} cần OVR ≈ {h['rating']} (giá thực {h['price']:,})."
        else:
            c_price_hint.value = 'Bỏ trống giá: game tự tính từ OVR.'
        refresh(c_preview, c_price_hint)
    c_price_goal.on_change = update_preview

    c_tail = ft.Column(visible=False)

    @safe
    def build_create_form(_=None):
        if not ed.loaded:
            return
        donor = ed.default_template()  # bản ghi nền trung tính; người dùng không phải chọn mẫu
        form = ed.player_form(donor)
        fields, rows = build_fields(form)
        fields['first'].value, fields['last'].value, fields['nickname'].value = 'Cầu thủ', 'Mới', ''
        fields['height'].value, fields['foot'].value, fields['card_year'].value = '180', '1 - Phải', ''
        fields['card_type'].value = SELECTS['card_type']()[0]
        for key in ('hair', 'face'):
            fields[key].value = '0'
        for key in ('hair_color', 'beard', 'body', 'socks'):
            fields[key].value = SELECTS[key]()[0]
        fields['position'].on_change = update_preview
        stats, stat_rows = {}, [ft.Text('Chỉ số thành phần (0-100, theo game)', weight=ft.FontWeight.BOLD)]
        for index, abbr, label, _shown in p40.stats_for_display(form['base']):
            stats[index] = ft.TextField(label=f'{abbr} · {label}', value='60', dense=True, on_change=update_preview)
            stat_rows.append(stats[index])
        c_ctx.update({'fields': fields, 'stats': stats, 'base': [int(v) for v in form['base']], 'form': form})
        c_av_reset()
        c_form.controls = [ft.Text('Điền thông tin cầu thủ mới. Ngoại hình: chọn các tùy chọn bên dưới (tóc, râu...), hoặc lấy từ cầu thủ có sẵn bằng '
                                   '"Copy ngoại hình" / dán mã hex — tất cả đều tùy chọn.', size=12), *rows,
                           ft.Row([ft.OutlinedButton(text='Tra mã quốc tịch', on_click=lambda _: open_appearance(fields, only=('country',)), expand=True),
                                   ft.OutlinedButton(text='Copy ngoại hình', on_click=lambda _: open_appearance(fields), expand=True)], spacing=6),
                           *stat_rows]
        c_tail.visible = True
        update_preview()
        page.update()

    @safe
    def do_create(_=None):
        if not c_ctx['form']:
            return say('Hãy nạp dữ liệu trước.')
        st = shown_stats()
        if st is None or any(not 0 <= v <= 100 for v in st):
            return fail('Chỉ số phải là số nguyên từ 0 đến 100.')
        values = {k: c.value for k, c in c_ctx['fields'].items()}
        values['foot'] = p40.normalize_foot(values['foot'], c_ctx['form']['foot'])
        values['position'] = p40.normalize_position(values['position'], c_ctx['form']['position'])
        values['base'] = values['current'] = [str(v) for v in p40.stats_from_display(st, c_ctx['base'])]
        values['avatar'] = c_av['bytes'] or ''
        club = int(c_club.value) if (c_club.value or 'none') != 'none' else None
        new_id = int(c_id.value) if (c_id.value or '').strip() else None
        link = link_state['pid']
        bg(lambda: ed.create_player_full(None, values, new_pid=new_id, first=values['first'], last=values['last'], club=club, link_with=link),
           lambda pid_: (say(f'Đã tạo cầu thủ ID {pid_} (nháp, thử nghiệm).'), fill_players(), open_player(pid_)), 'Đang tạo cầu thủ...')

    c_tail.controls = [c_preview, c_price_goal, c_price_hint,
                       c_av_box,
                       c_club, link_ctl, c_id, btn('Tạo cầu thủ', on_click=do_create)]

    def fill_club_options():
        c_club.options = [ft.dropdown.Option(key='none', text='Cầu thủ tự do (không CLB)')] + [ft.dropdown.Option(key=str(t), text=n) for n, t in all_teams()]
        if not c_club.value:
            c_club.value = 'none'

    @safe
    def fill_templates(_=None):  # sau khi nạp: dựng danh sách chọn mẫu / liên kết / CLB
        if ed.loaded:
            build_create_form()
            link_search()
            fill_club_options()
            page.update()
    tab_create = ft.Column([ft.Text('Tạo cầu thủ mới (ID từ 30000, thử nghiệm: game có thể không nhận ID mới). '
                                    'Bỏ trống CLB = cầu thủ tự do; bỏ trống liên kết = cầu thủ độc lập.', size=12), c_form, c_tail],
                           scroll=ft.ScrollMode.AUTO, expand=True)

    # ---------------------------------------------------------------- Chuyển nhượng
    t_query, t_results, t_pid = ft.TextField(label='Tìm cầu thủ'), ft.ListView(height=160), ft.TextField(label='ID cầu thủ', width=140)
    t_src = ft.Dropdown(label='Từ (để trống = tự nhận)')
    t_dst = ft.Dropdown(label='Đến')

    def all_teams():
        names = ed.team_names()
        return sorted((names.get(str(t), f'Đội ID {t}'), t) for t in set(map(int, names)) | set(ed.native_teams))

    def fill_transfer_options():  # dựng một lần khi nạp, không dựng lại mỗi lần gõ
        teams = all_teams()
        t_src.options = [ft.dropdown.Option(key=str(MY_TEAM), text='Đội của tôi')] + [ft.dropdown.Option(key=str(t), text=n) for n, t in teams]
        t_dst.options = [ft.dropdown.Option(key=str(FREE_AGENT), text='Cầu thủ tự do (rút khỏi CLB/đội, không vào đội nào)'), ft.dropdown.Option(key=str(MY_TEAM), text='Đội của tôi')] + [ft.dropdown.Option(key=str(t), text=n) for n, t in teams]

    @safe
    def fill_transfer_results(_=None):
        if not ed.loaded:
            return
        rows = ed.query_players(t_query.value or '', per_page=30)['rows']
        t_results.controls = [ft.ListTile(title=ft.Text(f"{r['name']} · {r['team']} · {r['pid']}", size=12),
                                          on_click=lambda _, p=r['pid']: (setattr(t_pid, 'value', str(p)), refresh(t_pid))) for r in rows]
        refresh(t_results)

    @safe
    def fill_transfer(_=None):  # sau khi nạp dữ liệu / đổi tên đội
        if ed.loaded:
            fill_transfer_options()
            fill_transfer_results()
            page.update()
    t_query.on_change = debounced(fill_transfer_results)

    def do_transfer(_):
        try:
            pid = int(t_pid.value)
            if t_src.value:
                source = int(t_src.value)
            elif pid in ed.profile['Prf']['DrT']['Man']['LU']:
                source = MY_TEAM
            else:
                source = next((t for t in ed.catalog['players'][str(pid)].get('native_teams', []) if any(r['pid'] == pid for r in ed.native_teams.get(t, {'players': []})['players'])), None)
            ed.transfer(pid, source, int(t_dst.value))
            say('Đã lưu nháp chuyển nhượng.')
        except Exception as e:
            fail(e)
    tab_transfer = ft.Column([t_query, t_results, ft.Row([t_pid]), t_src, t_dst, btn('Lưu nháp chuyển nhượng', on_click=do_transfer)], scroll=ft.ScrollMode.AUTO, expand=True)

    # ---------------------------------------------------------------- Áp dụng
    pending, outcome = ft.Text(), ft.Text(selectable=True)
    switches = {n: ft.Switch(label=l, on_change=lambda e, n=n: ed.set_option(n, e.control.value))
                for n, l in (('stamina', 'Vá thể lực'), ('career', 'Vá sự nghiệp'), ('difficulty', 'Chỉnh độ khó'))}

    def show_pending(_=None):
        if not ed.loaded:
            pending.value = 'Chưa nạp dữ liệu.'
        else:
            p = ed.pending()
            lines = [f'• {PENDING_LABELS[k]}: {p[k]}' for k in PENDING_LABELS if p.get(k)] + (['• Bản vá bật: ' + ', '.join(p['options'])] if p['options'] else [])
            pending.value = '\n'.join(lines) or 'Không có thay đổi nào đang chờ.'
        page.update()

    def show_outcome(res):
        warn = ''.join('\n⚠ Cùng cầu thủ ở 2 vị trí tại %s: ID %s' % (w['where'], ', '.join(map(str, w['pids']))) for w in res['link_warnings'])
        notes = ''.join('\nℹ ' + n for n in res.get('notes', []))
        outcome.value = 'Xong: %s\n%s%s%s' % (res['apk'], res['warning'] or '', warn, notes)

    def has_pending():
        p = ed.pending() if ed.loaded else {}
        return bool(any(v for k, v in p.items() if k != 'options') or p.get('options'))

    def do_apply(_):
        outcome.value = ''
        sig = str(ed.pending()) if ed.loaded else ''

        def done(res):
            ctx['result'], ctx['sig'] = res, sig
            show_outcome(res)
        bg(ed.apply, done, 'Đang dựng và ký APK...')

    def with_result(action):
        """Có APK mới thì dùng; chưa có (hoặc đã đổi thêm sau lần dựng) thì tự dựng APK từ các thay đổi đang chờ rồi mới làm tiếp."""
        sig = str(ed.pending()) if ed.loaded else ''
        if has_pending() and (not ctx['result'] or ctx.get('sig') != sig):
            say('Đang dựng APK từ các thay đổi đang chờ rồi sẽ lưu…')

            def built(res):
                ctx['result'], ctx['sig'] = res, sig
                show_outcome(res)
                action(res)
            return bg(ed.apply, built, 'Đang dựng và ký APK...')
        res = ctx['result'] or ed.latest_result()
        if not res:
            return say('Chưa có APK nào và chưa có thay đổi nào để dựng.')
        ctx['result'] = res
        action(res)

    def export(res, directory):
        bg(lambda: ed.export_to(res, directory), lambda files: say('Đã xuất %d tệp vào %s' % (len(files), directory)), 'Đang xuất dữ liệu...')

    def export_download(_):
        with_result(lambda res: export(res, os.path.join(DOWNLOAD, 'DLS25_Editor', os.path.basename(res['dir']))))

    def export_pick(_):
        with_result(lambda res: pick(lambda _p, path: export(res, path) if path else None, directory=True))

    def do_discard(_):
        bg(ed.discard, lambda _: (fill_players(), fill_teams(), say('Đã hủy mọi nháp.')), 'Đang hủy nháp...')

    cache_text = ft.Text('', size=12)
    log_text = ft.Text('', size=11, selectable=True)

    def refresh_cache(_=None):
        info = ed.cache_info()
        cache_text.value = 'Dự án đã nạp: %s · Tạm: %s · Bản xuất: %s · Sao lưu: %s' % (fmt_size(info['inputs']), fmt_size(info['temp']), fmt_size(info['outputs']), fmt_size(info['backups']))
        page.update()

    def clear(kind):
        bg(lambda: ed.clear_cache(outputs=kind == 'outputs', backups=kind == 'backups', temp=kind == 'temp'),
           lambda freed: (say('Đã giải phóng %s' % fmt_size(freed)), refresh_cache()), 'Đang dọn cache...')

    def confirm_clear(kind, label):
        dlg = ft.AlertDialog(title=ft.Text('Xóa ' + label + '?'), content=ft.Text('Thao tác này không hoàn tác được. Tệp đã nạp (inputs) không bị ảnh hưởng.'),
                             actions=[ft.TextButton('Xóa', on_click=lambda _: (close_dialog(dlg), clear(kind))), ft.TextButton('Hủy', on_click=lambda _: close_dialog(dlg))])
        open_dialog(dlg)

    def refresh_log(_=None):
        lines = ED.read_log(300)
        log_text.value = '\n'.join(reversed(lines)) or '(Nhật ký trống)'
        refresh(log_text)

    def clear_log_ui(_):
        ED.clear_log()
        refresh_log()
    tab_log = ft.Column([ft.Row([dbtn('Làm mới', refresh_log), dbtn('Xóa nhật ký', clear_log_ui)]), ft.Column([log_text], scroll=ft.ScrollMode.AUTO, expand=True)], expand=True)

    def reset_views():
        for c in (player_list, team_list, t_results, link_res, c_form):
            c.controls = []
        c_tail.visible, c_ctx['form'] = False, None
        pager.controls, count_text.value = [], ''
        t_src.options, t_dst.options = [], []
        refresh_slots()
        refresh_cache()
        page.update()

    def open_clear_project(_):
        pend = {k: v for k, v in ed.pending().items() if v and k != 'options'} if ed.loaded else {}
        cb_out = ft.Checkbox(label='Xóa cả bản xuất (APK đã dựng)', value=False)
        cb_bak = ft.Checkbox(label='Xóa cả sao lưu', value=False)
        warn = ft.Text('⚠ Có thay đổi chưa áp dụng sẽ MẤT: ' + ', '.join(f'{k} {v}' for k, v in pend.items()), size=12, color='red') if pend else ft.Text('')

        def go(_):
            close_dialog(dlg)
            bg(lambda: ed.clear_project(cb_out.value, cb_bak.value, force=True),
               lambda freed: (reset_views(), say('Đã xóa dự án đã nạp, giải phóng %s.' % fmt_size(freed))), 'Đang xóa dự án đã nạp...')
        dlg = ft.AlertDialog(modal=True, title=ft.Text('Xóa dự án đã nạp?'),
                             content=ft.Column([ft.Text('Xóa APK, profile, players/teams.dat, ảnh và keystore đã nạp vào app (tệp gốc trên điện thoại không bị ảnh hưởng). '
                                                        'Sau đó phải nạp lại để làm việc. Không hoàn tác.', size=13), warn, cb_out, cb_bak], width=340),
                             actions=[ft.TextButton('Xóa dự án', on_click=go), ft.TextButton('Hủy', on_click=lambda _: close_dialog(dlg))])
        open_dialog(dlg)

    tab_apply = ft.Column([btn('Xem thay đổi chờ', on_click=show_pending), pending, *switches.values(),
                           btn('Sao lưu và dựng APK mới', on_click=do_apply), outcome,
                           btn('Lưu vào Download', on_click=export_download), btn('Chọn thư mục lưu…', on_click=export_pick),
                           btn('Bỏ tất cả nháp', on_click=do_discard), ft.Divider(), cache_text, btn('Làm mới dung lượng', on_click=refresh_cache),
                           btn('Xóa tệp tạm', on_click=lambda _: clear('temp')), btn('Xóa bản xuất cũ', on_click=lambda _: confirm_clear('outputs', 'bản xuất cũ')),
                           btn('Xóa sao lưu', on_click=lambda _: confirm_clear('backups', 'sao lưu')),
                           ft.Divider(), btn('Xóa dự án đã nạp…', on_click=open_clear_project)], scroll=ft.ScrollMode.AUTO, expand=True)

    refresh_slots()
    page.data = {'buttons': buttons, 'slot_buttons': slot_buttons}
    page.add(ft.Column([ft.Row([progress_text, progress]), ft.Tabs(expand=True, tabs=[
        ft.Tab(text='Nhập', content=tab_import), ft.Tab(text='Cầu thủ', content=tab_players), ft.Tab(text='Tạo cầu thủ', content=tab_create), ft.Tab(text='Đội', content=tab_teams),
        ft.Tab(text='Chuyển nhượng', content=tab_transfer), ft.Tab(text='Áp dụng', content=tab_apply), ft.Tab(text='Nhật ký', content=tab_log)],
                                         on_change=lambda e: refresh_log() if getattr(e.control, 'selected_index', None) == 6 else None)], expand=True))

    def after_restore(info):
        if info:
            say('Đã khôi phục dữ liệu đã nạp.')
        refresh_slots(); fill_players(); fill_teams(); fill_transfer(); fill_templates(); refresh_cache()
    st = ed.status()
    if st['apk'] and st['mode'] != 'partial' and ed.needs_reload():
        bg(ed.restore, after_restore, 'Đang khôi phục dữ liệu...')
    else:
        after_restore(None)


if __name__ == '__main__':
    ft.app(target=main)
