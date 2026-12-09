"""DLS25 Editor (Android, Flet). Giao diện mỏng: toàn bộ logic nằm ở core_editor.py."""
import atexit
import os
import threading

import flet as ft

from core_editor import get_editor, page_window
from modules import p40_player_db as p40
from modules import p50_transfers_sync as p50

TASK = {'busy': False}
DATA = os.getenv('FLET_APP_STORAGE_DATA') or os.path.join(os.path.expanduser('~'), '.dls25_editor')
DOWNLOAD = '/storage/emulated/0/Download'
SELECTS = {
    'foot': p40.foot_options,  # chỉ Trái / Phải / Hai chân
    'position': lambda: [f'{k} - {v[0]}' for k, v in p40.POSITIONS.items()],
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
PAGE_SIZE = 100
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

    def say(text):
        page.open(ft.SnackBar(ft.Text(str(text))))

    def fail(e):
        dlg = ft.AlertDialog(title=ft.Text('Có lỗi'), content=ft.Text(str(e)), actions=[ft.TextButton('Đóng', on_click=lambda _: page.close(dlg))])
        page.open(dlg)

    def btn(text, on_click=None):
        b = ft.ElevatedButton(text=text, on_click=on_click)
        buttons.append(b)
        return b

    def set_busy(flag, label=''):
        for b in buttons:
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
                done(result)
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

    slot_rows = ft.Column()

    def refresh_status():
        st = ed.status()
        state = 'Chưa nạp' if not ed.loaded else 'CẦN NẠP LẠI (tệp đã đổi)' if ed.needs_reload() else 'Đã nạp'
        status.value = 'Chế độ: %s · %s' % ({'full': 'đủ dữ liệu', 'apk': 'chỉ APK', 'partial': 'THIẾU tệp'}[st['mode']], state)

    def refresh_slots():
        rows = []
        for r in ed.files_status():
            info = ('%d ảnh' % r['size']) if r['kind'] == 'avatar' else fmt_size(r['size'])
            rows.append(ft.Row([ft.Text(('✓ ' if r['present'] else '✗ ') + r['label'] + (' · ' + info if r['present'] else ''), size=13, expand=True),
                                btn('Chọn', on_click=lambda _, k=r['kind']: pick(lambda paths, _d: do_import_as(k, paths), single=True))]))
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
        ft.Text('Lưu ra Download cần bật "Quyền truy cập mọi tệp" cho app trong Cài đặt Android.', size=12, italic=True)], scroll=ft.ScrollMode.AUTO, expand=True)

    # ---------------------------------------------------------------- Cầu thủ
    q_player, owned_only = ft.TextField(label='Tìm cầu thủ (tên/ID/đội)', expand=True), ft.Switch(label='Đội tôi')
    sort_dd = ft.Dropdown(label='Sắp xếp', value='none', options=[ft.dropdown.Option(key=k, text=t) for k, t in SORT_OPTIONS])
    player_list, pager, count_text = ft.ListView(expand=True), ft.Row(scroll=ft.ScrollMode.AUTO), ft.Text('', size=12)
    pstate, debounce = {'page': 1}, {'timer': None}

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
        page.update()

    def go_page(n):
        pstate['page'] = n
        fill_players(reset=False)

    def search_changed(_=None):  # chống giật: chờ 200ms sau lần gõ cuối rồi mới lọc
        if debounce['timer']:
            debounce['timer'].cancel()
        debounce['timer'] = threading.Timer(0.2, fill_players)
        debounce['timer'].start()
    q_player.on_change, owned_only.on_change, sort_dd.on_change = search_changed, fill_players, fill_players

    def open_appearance(fields):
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
                fields[k].value = v
            page.close(dlg)
            say('Đã copy ngoại hình vào form — nhớ bấm "Lưu nháp".')
            page.update()
        q.on_change = search
        dlg = ft.AlertDialog(modal=True, title=ft.Text('Mẫu ngoại hình'), content=ft.Column([q, res, info], scroll=ft.ScrollMode.AUTO, height=420, width=340),
                             actions=[ft.TextButton('Copy sang form', on_click=copy_all), ft.TextButton('Đóng', on_click=lambda _: page.close(dlg))])
        page.open(dlg)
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
            page.close(dlg)
            say('Đã liên kết thẻ cùng cầu thủ.')

        def unlink(_):
            ed.unlink_card(pid_)
            page.close(dlg)
            say('Đã gỡ khỏi nhóm liên kết.')
        dlg = ft.AlertDialog(modal=True, title=ft.Text(f'Liên kết thẻ · {pid_}'),
                             content=ft.Column([current, ft.Text('Gợi ý (cùng tên):', size=12), *checks.values(), manual], scroll=ft.ScrollMode.AUTO, height=360, width=340),
                             actions=[ft.TextButton('Liên kết', on_click=link), ft.TextButton('Gỡ liên kết', on_click=unlink), ft.TextButton('Đóng', on_click=lambda _: page.close(dlg))])
        page.open(dlg)

    def open_player(pid):
        try:
            form = ed.player_form(pid)
        except Exception as e:
            return fail(e)
        fields, rows = {}, []
        for key, label in LABELS.items():
            if key in SELECTS:
                options = SELECTS[key]()
                shown = form[key]
                if key == 'foot' and p40.FOOT_LABEL.get(int(shown.split(' - ')[0])) == 'Hai chân':
                    shown = '3 - Hai chân'  # mã 2 và 3 cùng hiển thị "Hai chân"; không đổi nếu bạn không chọn lại
                if shown not in options:
                    options.append(shown)
                fields[key] = ft.Dropdown(label=label, value=shown, options=[ft.dropdown.Option(o) for o in options])
            else:
                fields[key] = ft.TextField(label=label, value=str(form[key]))
            rows.append(fields[key])
        avatar = ft.Text(form.get('avatar') or 'Chưa chọn ảnh', size=12)
        rows.append(btn('Chọn ảnh đại diện…', on_click=lambda _: pick(lambda paths, _d: (avatar.__setattr__('value', paths[0]) if paths else None, page.update()), images=True)))
        rows.append(avatar)
        stats = {'base': {}, 'current': {}}
        for name in stats:
            rows.append(ft.Text('Chỉ số gốc' if name == 'base' else 'Chỉ số hiện tại', weight=ft.FontWeight.BOLD))
            for index, abbr, label, shown in p40.stats_for_display(form[name]):  # đúng thứ tự & thang 0-100 như trong game
                tf = ft.TextField(label=f'{abbr} · {label}', value=str(shown), dense=True)
                stats[name][index] = tf
                rows.append(tf)

        flags = ed.player_flags(pid)

        def toggle_hidden(_):
            try:
                ed.set_hidden(pid, not flags['hidden'])
            except Exception as e:
                return fail(e)
            page.close(dlg)
            fill_players(reset=False)
            say('Đã bật lại cầu thủ (nháp).' if flags['hidden'] else 'Đã ẩn cầu thủ (nháp).')

        def do_delete(_):
            page.close(confirm)
            try:
                ed.delete_player(pid)
            except Exception as e:
                return fail(e)
            page.close(dlg)
            fill_players(reset=False)
            say('Đã đánh dấu xóa cầu thủ (nháp, thực hiện khi áp dụng).')

        def undo_delete(_):
            ed.cancel_delete(pid)
            page.close(dlg)
            fill_players(reset=False)
            say('Đã hoàn tác xóa.')
        confirm = ft.AlertDialog(title=ft.Text('Xóa hẳn cầu thủ?'), content=ft.Text(f'Cầu thủ {pid} sẽ bị xóa khỏi dữ liệu khi bạn áp dụng. Muốn giữ dữ liệu để bật lại sau này, hãy dùng "Ẩn".'),
                                 actions=[ft.TextButton('Xóa hẳn', on_click=do_delete), ft.TextButton('Hủy', on_click=lambda _: page.close(confirm))])
        if flags['deleted']:
            rows.insert(0, ft.OutlinedButton(text='Hoàn tác xóa', on_click=undo_delete))
        else:
            rows.insert(0, ft.Row([ft.OutlinedButton(text='Bật lại' if flags['hidden'] else 'Ẩn khỏi game', on_click=toggle_hidden),
                                   ft.OutlinedButton(text='Xóa hẳn', on_click=lambda _: page.open(confirm))]))

        rows.insert(1, ft.Row([ft.OutlinedButton(text='Mẫu ngoại hình…', on_click=lambda _: open_appearance(fields)),
                               ft.OutlinedButton(text='Thẻ liên kết…', on_click=lambda _: open_links(pid))]))
        linked = ed.linked_cards(pid)
        if linked:
            rows.insert(2, ft.Text('Cùng cầu thủ: ' + ', '.join(f"{ed.catalog['players'][str(p)]['name']} ({p})" for p in linked), size=12))

        def save(_):
            values = dict(form)
            values.update({k: c.value for k, c in fields.items()})
            values['foot'] = p40.normalize_foot(values['foot'], form['foot'])
            values['avatar'] = avatar.value if avatar.value and avatar.value != 'Chưa chọn ảnh' else form.get('avatar', '')
            try:
                for name in stats:
                    values[name] = [str(v) for v in p40.stats_from_display([stats[name][k].value for k in range(10)], form[name])]
            except ValueError as e:
                return fail(e)
            try:
                ed.edit_player(pid, values)
            except Exception as e:
                return fail(e)
            page.close(dlg)
            say('Đã lưu nháp cầu thủ %d.' % pid)
        dlg = ft.AlertDialog(modal=True, title=ft.Text(f'Cầu thủ {pid}'), content=ft.Column(rows, scroll=ft.ScrollMode.AUTO, height=420, width=340),
                             actions=[ft.TextButton('Lưu nháp', on_click=save), ft.TextButton('Hủy', on_click=lambda _: page.close(dlg))])
        page.open(dlg)

    tab_players = ft.Column([ft.Row([q_player, owned_only]), sort_dd, count_text, pager, player_list], expand=True)

    # ---------------------------------------------------------------- Đội
    q_team, team_list = ft.TextField(label='Tìm đội'), ft.ListView(expand=True)

    def team_rows():
        names = ed.team_names()
        ids = set(map(int, names)) | set(ed.native_teams)
        term = p40.search_text(q_team.value or '')
        return sorted(((names.get(str(t), f'Đội ID {t}'), t) for t in ids if term in p40.search_text(names.get(str(t), f'Đội ID {t}')) or term in str(t)))

    def fill_teams(_=None):
        if ed.loaded:
            team_list.controls = [ft.ListTile(title=ft.Text(f'{n} · {t}', size=13), on_click=lambda _, t=t: open_team(t)) for n, t in team_rows()[:200]]
            page.update()
    q_team.on_change = fill_teams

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
        controls = [name, abbr, btn('Chọn logo…', on_click=lambda _: pick(pick_logo, images=True)), logo_text]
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
            controls += [form, btn('Áp dụng sơ đồ', on_click=apply_formation), starters, subs, btn('Đổi chỗ', on_click=swap)]

        def save(_):
            try:
                ed.edit_team(tid, name=name.value if name.value != names.get(str(tid), '') else None,
                             abbreviation=abbr.value if abbr.value != ed.abbreviations.get(str(tid), '') else None, logo=logo['bytes'])
            except Exception as e:
                return fail(e)
            page.close(dlg)
            fill_teams()
            say('Đã lưu nháp đội.')
        dlg = ft.AlertDialog(modal=True, title=ft.Text(f'Đội {tid}'), content=ft.Column(controls, scroll=ft.ScrollMode.AUTO, height=420, width=340),
                             actions=[ft.TextButton('Lưu nháp', on_click=save), ft.TextButton('Đóng', on_click=lambda _: page.close(dlg))])
        page.open(dlg)

    tab_teams = ft.Column([q_team, team_list], expand=True)

    # ---------------------------------------------------------------- Tạo cầu thủ
    c_query, c_results, c_state = ft.TextField(label='Tìm cầu thủ mẫu để nhân bản'), ft.ListView(height=200), {'pid': None}
    c_chosen = ft.Text('Chưa chọn cầu thủ mẫu', size=12)
    c_id = ft.TextField(label='ID mới (trống = tự gợi ý)', width=220)
    c_first, c_last = ft.TextField(label='Tên', value='Cầu thủ'), ft.TextField(label='Họ', value='Mới')

    def choose_template(pid_):
        c_state['pid'] = pid_
        c_chosen.value = f"Mẫu: {ed.catalog['players'][str(pid_)]['name']} (ID {pid_}) · ID trống gần nhất: {ed.next_pid()}"
        page.update()

    def fill_templates(_=None):
        if not ed.loaded:
            return
        c_results.controls = [ft.ListTile(title=ft.Text(f"{r['name']} · {r['team']} · {r['pid']}", size=12), on_click=lambda _, p=r['pid']: choose_template(p))
                              for r in ed.query_players(c_query.value or '', per_page=20)['rows']]
        page.update()
    c_query.on_change = fill_templates

    def do_create(_):
        if not c_state['pid']:
            return say('Hãy chọn cầu thủ mẫu trước.')
        try:
            pid_ = ed.create_player(c_state['pid'], int(c_id.value) if (c_id.value or '').strip() else None, c_first.value, c_last.value)
        except Exception as e:
            return fail(e)
        say(f'Đã tạo cầu thủ ID {pid_} (nháp, thử nghiệm). Chỉnh tiếp trong form.')
        fill_players()
        open_player(pid_)
    tab_create = ft.Column([ft.Text('Nhân bản một cầu thủ mẫu thành cầu thủ mới (chưa thuộc CLB nào; cần chuyển nhượng để vào đội). Tính năng thử nghiệm: game có thể không nhận ID mới.', size=12),
                            c_query, c_results, c_chosen, c_id, c_first, c_last, btn('Tạo cầu thủ', on_click=do_create)], scroll=ft.ScrollMode.AUTO, expand=True)

    # ---------------------------------------------------------------- Chuyển nhượng
    t_query, t_results, t_pid = ft.TextField(label='Tìm cầu thủ'), ft.ListView(height=160), ft.TextField(label='ID cầu thủ', width=140)
    t_src = ft.Dropdown(label='Từ (để trống = tự nhận)')
    t_dst = ft.Dropdown(label='Đến')

    def fill_transfer(_=None):
        if not ed.loaded:
            return
        opts = [ft.dropdown.Option(key=str(MY_TEAM), text='Đội của tôi')] + [ft.dropdown.Option(key=str(t), text=n) for n, t in team_rows()[:300]]
        t_src.options, t_dst.options = opts, opts
        rows = ed.query_players(t_query.value or '', per_page=30)['rows']
        t_results.controls = [ft.ListTile(title=ft.Text(f"{r['name']} · {r['team']} · {r['pid']}", size=12), on_click=lambda _, p=r['pid']: (setattr(t_pid, 'value', str(p)), page.update())) for r in rows]
        page.update()
    t_query.on_change = fill_transfer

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
        pending.value = str(ed.pending()) if ed.loaded else 'Chưa nạp dữ liệu.'
        page.update()

    def do_apply(_):
        outcome.value = ''

        def done(res):
            ctx['result'] = res
            warn = ''.join('\n⚠ Cùng cầu thủ ở 2 vị trí tại %s: ID %s' % (w['where'], ', '.join(map(str, w['pids']))) for w in res['link_warnings'])
            outcome.value = 'Xong: %s\n%s%s' % (res['apk'], res['warning'] or '', warn)
        bg(ed.apply, done, 'Đang dựng và ký APK...')

    def export(directory):
        bg(lambda: ed.export_to(ctx['result'], directory), lambda files: say('Đã xuất %d tệp vào %s' % (len(files), directory)), 'Đang xuất dữ liệu...')

    def export_download(_):
        if not ctx['result']:
            return say('Hãy áp dụng trước.')
        export(os.path.join(DOWNLOAD, 'DLS25_Editor', os.path.basename(ctx['result']['dir'])))

    def export_pick(_):
        if not ctx['result']:
            return say('Hãy áp dụng trước.')
        pick(lambda _p, path: export(path) if path else None, directory=True)

    def do_discard(_):
        bg(ed.discard, lambda _: (fill_players(), fill_teams(), say('Đã hủy mọi nháp.')), 'Đang hủy nháp...')

    cache_text = ft.Text('', size=12)

    def refresh_cache(_=None):
        info = ed.cache_info()
        cache_text.value = 'Tạm: %s · Bản xuất: %s · Sao lưu: %s (tệp đã nạp KHÔNG bị xóa)' % (fmt_size(info['temp']), fmt_size(info['outputs']), fmt_size(info['backups']))
        page.update()

    def clear(kind):
        bg(lambda: ed.clear_cache(outputs=kind == 'outputs', backups=kind == 'backups', temp=kind == 'temp'),
           lambda freed: (say('Đã giải phóng %s' % fmt_size(freed)), refresh_cache()), 'Đang dọn cache...')

    def confirm_clear(kind, label):
        dlg = ft.AlertDialog(title=ft.Text('Xóa ' + label + '?'), content=ft.Text('Thao tác này không hoàn tác được. Tệp đã nạp (inputs) không bị ảnh hưởng.'),
                             actions=[ft.TextButton('Xóa', on_click=lambda _: (page.close(dlg), clear(kind))), ft.TextButton('Hủy', on_click=lambda _: page.close(dlg))])
        page.open(dlg)

    tab_apply = ft.Column([btn('Xem thay đổi chờ', on_click=show_pending), pending, *switches.values(),
                           btn('Sao lưu và dựng APK mới', on_click=do_apply), outcome,
                           btn('Lưu vào Download', on_click=export_download), btn('Chọn thư mục lưu…', on_click=export_pick),
                           btn('Bỏ tất cả nháp', on_click=do_discard), ft.Divider(), cache_text, btn('Làm mới dung lượng', on_click=refresh_cache),
                           btn('Xóa tệp tạm', on_click=lambda _: clear('temp')), btn('Xóa bản xuất cũ', on_click=lambda _: confirm_clear('outputs', 'bản xuất cũ')),
                           btn('Xóa sao lưu', on_click=lambda _: confirm_clear('backups', 'sao lưu'))], scroll=ft.ScrollMode.AUTO, expand=True)

    refresh_slots()
    page.add(ft.Column([ft.Row([progress_text, progress]), ft.Tabs(expand=True, tabs=[
        ft.Tab(text='Nhập', content=tab_import), ft.Tab(text='Cầu thủ', content=tab_players), ft.Tab(text='Tạo cầu thủ', content=tab_create), ft.Tab(text='Đội', content=tab_teams),
        ft.Tab(text='Chuyển nhượng', content=tab_transfer), ft.Tab(text='Áp dụng', content=tab_apply)])], expand=True))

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
