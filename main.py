"""DLS25 Editor (Android, Flet). Giao diện mỏng: toàn bộ logic nằm ở core_editor.py."""
import os
import threading

import flet as ft

from core_editor import Editor
from modules import p40_player_db as p40
from modules import p50_transfers_sync as p50

DATA = os.getenv('FLET_APP_STORAGE_DATA') or os.path.join(os.path.expanduser('~'), '.dls25_editor')
DOWNLOAD = '/storage/emulated/0/Download'
SELECTS = {
    'foot': lambda: [f'{k} - {v}' for k, v in p40.FEET.items()],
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


def main(page: ft.Page):
    page.title = 'DLS25 Editor'
    page.theme_mode = ft.ThemeMode.DARK
    page.padding = 8
    ed = Editor(DATA)
    ctx = {'purpose': None, 'result': None, 'callback': None}
    picker = ft.FilePicker()
    page.overlay.append(picker)

    def say(text):
        page.open(ft.SnackBar(ft.Text(str(text))))

    def fail(e):
        dlg = ft.AlertDialog(title=ft.Text('Có lỗi'), content=ft.Text(str(e)), actions=[ft.TextButton('Đóng', on_click=lambda _: page.close(dlg))])
        page.open(dlg)

    def bg(work, done=None):
        def run():
            try:
                result = work()
            except Exception as e:  # hiển thị lỗi cho người dùng, không làm sập app
                fail(e)
                return
            if done:
                done(result)
            page.update()
        threading.Thread(target=run, daemon=True).start()

    def on_pick(e: ft.FilePickerResultEvent):
        cb = ctx['callback']
        if cb:
            cb([f.path for f in (e.files or []) if f.path] if e.files is not None else [], e.path)
    picker.on_result = on_pick

    def pick(callback, directory=False, images=False):
        ctx['callback'] = callback
        if directory:
            picker.get_directory_path()
        else:
            picker.pick_files(allow_multiple=not images, file_type=ft.FilePickerFileType.IMAGE if images else ft.FilePickerFileType.ANY)

    # ---------------------------------------------------------------- Nhập
    status = ft.Text('Chưa nạp dữ liệu.')
    report = ft.Column()

    def refresh_status():
        st = ed.status()
        status.value = 'APK: %s · Dữ liệu riêng: %s · keystore: %s · Chế độ: %s' % (
            'có' if st['apk'] else 'chưa', 'đủ' if st['mode'] == 'full' else 'chưa' if st['mode'] == 'apk' else 'THIẾU', 'riêng' if st['keystore'] else 'mặc định', st['mode'])

    def do_import(paths, _):
        if not paths:
            return

        def work():
            rows = ed.import_files(paths)
            for p in paths:  # bản sao tạm do bộ chọn tệp tạo ra: xóa để đỡ tốn bộ nhớ
                if '/cache/' in p.replace('\\', '/') and os.path.isfile(p):
                    try:
                        os.remove(p)
                    except OSError:
                        pass
            return rows

        def done(rows):
            report.controls = [ft.Text(('✓ ' if not err else '✗ ') + f'{name} → {kind or "bỏ qua"}' + (f': {err}' if err else ''), size=12) for name, kind, err in rows]
            refresh_status()
        bg(work, done)

    def do_load(_):
        def done(info):
            say('Đã nạp: %(players)d cầu thủ, %(teams)d đội, %(owned)d trong đội bạn.' % info)
            status.value = 'Đã nạp (%s): %d cầu thủ · %d đội' % (info['mode'], info['players'], info['teams'])
            fill_players(); fill_teams(); fill_transfer()
        bg(ed.load, done)

    tab_import = ft.Column([
        ft.Text('1. Chọn APK game + (tùy chọn) 4 tệp dữ liệu profile.json, players.dat, teams.dat, teamplayerlinks.dat '
                '(hoặc tệp zip/tar chứa chúng) và debug.keystore.', size=13),
        ft.ElevatedButton(text='Chọn tệp…', on_click=lambda _: pick(do_import)),
        ft.ElevatedButton(text='2. Nạp dữ liệu', on_click=do_load), status, report,
        ft.Text('Lưu ra Download cần bật "Quyền truy cập mọi tệp" cho app trong Cài đặt Android.', size=12, italic=True)], scroll=ft.ScrollMode.AUTO, expand=True)

    # ---------------------------------------------------------------- Cầu thủ
    q_player, owned_only, player_list = ft.TextField(label='Tìm cầu thủ (tên/ID/đội)', expand=True), ft.Switch(label='Đội tôi'), ft.ListView(expand=True)

    def fill_players(_=None):
        if not ed.loaded:
            return
        rows = ed.list_players(q_player.value or '', owned_only.value)[:150]
        player_list.controls = [ft.ListTile(title=ft.Text(label, size=13), on_click=lambda _, p=pid: open_player(p)) for pid, label in rows]
        page.update()
    q_player.on_change, owned_only.on_change = fill_players, fill_players

    def open_player(pid):
        try:
            form = ed.player_form(pid)
        except Exception as e:
            return fail(e)
        fields, rows = {}, []
        for key, label in LABELS.items():
            if key in SELECTS:
                options = SELECTS[key]()
                if form[key] not in options:
                    options.append(form[key])
                fields[key] = ft.Dropdown(label=label, value=form[key], options=[ft.dropdown.Option(o) for o in options])
            else:
                fields[key] = ft.TextField(label=label, value=str(form[key]))
            rows.append(fields[key])
        avatar = ft.Text(form.get('avatar') or 'Chưa chọn ảnh', size=12)
        rows.append(ft.ElevatedButton(text='Chọn ảnh đại diện…', on_click=lambda _: pick(lambda paths, _d: (avatar.__setattr__('value', paths[0]) if paths else None, page.update()), images=True)))
        rows.append(avatar)
        stats = {}
        for name in ('base', 'current'):
            stats[name] = []
            rows.append(ft.Text('Chỉ số gốc' if name == 'base' else 'Chỉ số hiện tại', weight=ft.FontWeight.BOLD))
            for i, value in enumerate(form[name]):
                tf = ft.TextField(label=p40.STATS[p40.STAT_DISPLAY_ORDER[i]], value=str(value), dense=True)
                stats[name].append(tf)
                rows.append(tf)

        def save(_):
            values = dict(form)
            values.update({k: c.value for k, c in fields.items()})
            values['avatar'] = avatar.value if avatar.value and avatar.value != 'Chưa chọn ảnh' else form.get('avatar', '')
            for name in stats:
                values[name] = [c.value for c in stats[name]]
            try:
                ed.edit_player(pid, values)
            except Exception as e:
                return fail(e)
            page.close(dlg)
            say('Đã lưu nháp cầu thủ %d.' % pid)
        dlg = ft.AlertDialog(modal=True, title=ft.Text(f'Cầu thủ {pid}'), content=ft.Column(rows, scroll=ft.ScrollMode.AUTO, height=420, width=340),
                             actions=[ft.TextButton('Lưu nháp', on_click=save), ft.TextButton('Hủy', on_click=lambda _: page.close(dlg))])
        page.open(dlg)

    tab_players = ft.Column([ft.Row([q_player, owned_only]), player_list], expand=True)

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
        controls = [name, abbr, ft.ElevatedButton(text='Chọn logo…', on_click=lambda _: pick(pick_logo, images=True)), logo_text]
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
            controls += [form, ft.ElevatedButton(text='Áp dụng sơ đồ', on_click=apply_formation), starters, subs, ft.ElevatedButton(text='Đổi chỗ', on_click=swap)]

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

    # ---------------------------------------------------------------- Chuyển nhượng
    t_query, t_results, t_pid = ft.TextField(label='Tìm cầu thủ'), ft.ListView(height=160), ft.TextField(label='ID cầu thủ', width=140)
    t_src = ft.Dropdown(label='Từ (để trống = tự nhận)')
    t_dst = ft.Dropdown(label='Đến')

    def fill_transfer(_=None):
        if not ed.loaded:
            return
        opts = [ft.dropdown.Option(key=str(MY_TEAM), text='Đội của tôi')] + [ft.dropdown.Option(key=str(t), text=n) for n, t in team_rows()[:300]]
        t_src.options, t_dst.options = opts, opts
        rows = ed.list_players(t_query.value or '')[:30]
        t_results.controls = [ft.ListTile(title=ft.Text(label, size=12), on_click=lambda _, p=pid: (setattr(t_pid, 'value', str(p)), page.update())) for pid, label in rows]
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
    tab_transfer = ft.Column([t_query, t_results, ft.Row([t_pid]), t_src, t_dst, ft.ElevatedButton(text='Lưu nháp chuyển nhượng', on_click=do_transfer)], scroll=ft.ScrollMode.AUTO, expand=True)

    # ---------------------------------------------------------------- Áp dụng
    pending, outcome = ft.Text(), ft.Text(selectable=True)
    ring = ft.ProgressRing(visible=False)
    switches = {n: ft.Switch(label=l, on_change=lambda e, n=n: ed.set_option(n, e.control.value))
                for n, l in (('stamina', 'Vá thể lực'), ('career', 'Vá sự nghiệp'), ('difficulty', 'Chỉnh độ khó'))}

    def show_pending(_=None):
        pending.value = str(ed.pending()) if ed.loaded else 'Chưa nạp dữ liệu.'
        page.update()

    def do_apply(_):
        ring.visible, outcome.value = True, ''
        page.update()

        def done(res):
            ctx['result'] = res
            ring.visible = False
            outcome.value = 'Xong: %s\n%s' % (res['apk'], res['warning'] or '')
        bg(ed.apply, done)

    def export(directory):
        try:
            files = ed.export_to(ctx['result'], directory)
            say('Đã xuất %d tệp vào %s' % (len(files), directory))
        except Exception as e:
            fail(e)

    def export_download(_):
        if not ctx['result']:
            return say('Hãy áp dụng trước.')
        export(os.path.join(DOWNLOAD, 'DLS25_Editor', os.path.basename(ctx['result']['dir'])))

    def export_pick(_):
        if not ctx['result']:
            return say('Hãy áp dụng trước.')
        pick(lambda _p, path: export(path) if path else None, directory=True)

    def do_discard(_):
        bg(ed.discard, lambda _: (fill_players(), fill_teams(), say('Đã hủy mọi nháp.')))

    tab_apply = ft.Column([ft.ElevatedButton(text='Xem thay đổi chờ', on_click=show_pending), pending, *switches.values(),
                           ft.ElevatedButton(text='Sao lưu và dựng APK mới', on_click=do_apply), ring, outcome,
                           ft.ElevatedButton(text='Lưu vào Download', on_click=export_download), ft.ElevatedButton(text='Chọn thư mục lưu…', on_click=export_pick),
                           ft.ElevatedButton(text='Bỏ tất cả nháp', on_click=do_discard)], scroll=ft.ScrollMode.AUTO, expand=True)

    refresh_status()
    page.add(ft.Tabs(expand=True, tabs=[ft.Tab(text='Nhập', content=tab_import), ft.Tab(text='Cầu thủ', content=tab_players),
                                        ft.Tab(text='Đội', content=tab_teams), ft.Tab(text='Chuyển nhượng', content=tab_transfer),
                                        ft.Tab(text='Áp dụng', content=tab_apply)]))


if __name__ == '__main__':
    ft.app(target=main)
