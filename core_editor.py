"""core_editor · Điều phối chỉnh sửa DLS25 hoàn toàn cục bộ (không root, không ADB, không server).

Luồng: import_files() (APK + dữ liệu game đã xuất qua Files/ZArchiver) → load() → chỉnh sửa (nháp)
→ apply(): sao lưu, dựng APK mới đã ký v2/v3 (+ tệp dữ liệu riêng để đặt lại nếu có thể) → export_to().
Mọi đường dẫn đều do giao diện truyền vào; module không biết gì về Android/SAF (UI copy content:// ra tệp trước).
"""
import copy
import datetime
import hashlib
import json
import os
import re
import shutil
import tarfile
import tempfile
import zipfile

from modules import p19_apk_key as p19
from modules import p20_apk as p20
from modules import p40_player_db as p40
from modules import p50_transfers_sync as p50
from modules import p60_patches_avatar as p60
from modules import p65_logo

ROOT = os.path.dirname(os.path.abspath(__file__))
CATALOG = 'assets/droicer/offline26/catalog26.json'
TEAMS = 'assets/droicer/offline26/team-catalog25.json'
CONFIG = 'assets/droicer/offline26/config26.json'
TEMPLATE = 'assets/droicer/offline26/profile-template26.json'
PLAYERS = 'assets/droicer/test-catalog26/players.dat'
NATIVE_TEAMS = 'assets/droicer/test-catalog26/teams.dat'
TEAM_LINKS = 'assets/droicer/test-catalog26/teamplayerlinks.dat'
PHOTO_BUNDLE = 'assets/droicer/bundle-index.json'
TEXT_PAK, FE_PAK, ROSTER_DEX = 'assets/data/text.pak', 'assets/data/fe.pak', 'classes5.dex'
LIB = p60.COMMENTARY_LIBRARY
PRIVATE_NAMES = {'profile': 'profile.json', 'players': 'players.dat', 'teams': 'teams.dat', 'links': 'teamplayerlinks.dat'}
AVATAR_RE = re.compile(r'[0-9]{1,5}_[1-9][0-9]{0,9}\.webp')
MAX_SMALL, MAX_APK = 300 << 20, 4 << 30
OPTIONS = ('stamina', 'career', 'difficulty')


def _dumps(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(',', ':')).encode()


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def classify(name, head=b''):
    """Đoán loại tệp theo tên (và vài byte đầu). Trả về None nếu không dùng."""
    base = name.replace('\\', '/').rsplit('/', 1)[-1]
    low = base.lower()
    if low == 'profile.json':
        return 'profile'
    for kind, fixed in PRIVATE_NAMES.items():
        if low == fixed:
            return kind
    if AVATAR_RE.fullmatch(base):
        return 'avatar'
    if low.endswith(('.keystore', '.jks', '.p12', '.pfx')):
        return 'keystore'
    if low.endswith('.apk'):
        return 'apk'
    return None


class Editor:
    def __init__(self, workdir, keystore_password=b'android'):
        self.work = os.path.abspath(workdir)
        self.inputs = os.path.join(self.work, 'inputs')
        self.backups = os.path.join(self.work, 'backups')
        self.outputs = os.path.join(self.work, 'out')
        for d in (self.inputs, os.path.join(self.inputs, 'avatars'), self.backups, self.outputs):
            os.makedirs(d, exist_ok=True)
        self.password = keystore_password
        self.options = dict.fromkeys(OPTIONS, False)
        self.loaded = False
        self._clear_drafts()

    # ------------------------------------------------------------------ nhập tệp
    def _target(self, kind, name):
        if kind == 'apk':
            return os.path.join(self.inputs, 'game.apk')
        if kind == 'keystore':
            return os.path.join(self.inputs, 'signing.keystore')
        if kind == 'avatar':
            return os.path.join(self.inputs, 'avatars', name.replace('\\', '/').rsplit('/', 1)[-1])
        return os.path.join(self.inputs, PRIVATE_NAMES[kind])

    def _store(self, kind, name, stream, size=None):
        limit = MAX_APK if kind == 'apk' else MAX_SMALL
        if size is not None and size > limit:
            raise ValueError('Tệp quá lớn: ' + name)
        dest = self._target(kind, name)
        fd, tmp = tempfile.mkstemp(dir=self.inputs, suffix='.part')
        try:
            written = 0
            with os.fdopen(fd, 'wb') as out:
                while True:
                    chunk = stream.read(1 << 20)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > limit:
                        raise ValueError('Tệp quá lớn: ' + name)
                    out.write(chunk)
            self._check(kind, tmp, name)
            os.replace(tmp, dest)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        self.loaded = False
        return dest

    def _check(self, kind, path, name):
        if kind == 'apk':
            with zipfile.ZipFile(path) as z:
                if 'AndroidManifest.xml' not in z.namelist() or CATALOG not in z.namelist():
                    raise ValueError('Không phải APK DLS25 được hỗ trợ: ' + name)
        elif kind == 'profile':
            with open(path, 'rb') as f:
                if 'Prf' not in json.loads(f.read()):
                    raise ValueError('profile.json không đúng định dạng.')
        elif kind == 'players':
            with open(path, 'rb') as f:
                p40.parse_table(f.read())
        elif kind in ('teams', 'links'):
            with open(path, 'rb') as f:
                import zlib
                zlib.decompress(f.read())
        elif kind == 'avatar':
            with open(path, 'rb') as f:
                head = f.read(12)
            if head[:4] != b'RIFF' or head[8:12] != b'WEBP':
                raise ValueError('Ảnh WebP không hợp lệ: ' + name)
        elif kind == 'keystore':
            with open(path, 'rb') as f:
                p19.load_keystore(f.read(), self.password)

    def import_files(self, paths):
        """Nhận tệp/thư mục/zip/tar (từ Files hoặc ZArchiver). Trả về [(tên, loại|None, lỗi|None)]."""
        report = []

        def one(name, kind, opener, size=None):
            try:
                with opener() as stream:
                    self._store(kind, name, stream, size)
                report.append((name, kind, None))
            except Exception as e:
                report.append((name, kind, str(e)))

        def visit(path, depth=0):
            if os.path.isdir(path):
                if depth < 4:
                    for entry in sorted(os.listdir(path)):
                        visit(os.path.join(path, entry), depth + 1)
                return
            kind = classify(path)
            if kind:
                return one(os.path.basename(path), kind, lambda: open(path, 'rb'), os.path.getsize(path))
            try:
                if zipfile.is_zipfile(path):
                    with zipfile.ZipFile(path) as z:
                        for info in z.infolist():
                            k = classify(info.filename)
                            if k and not info.is_dir():
                                one(info.filename, k, lambda i=info: z.open(i), info.file_size)
                elif tarfile.is_tarfile(path):
                    with tarfile.open(path) as t:
                        for m in t.getmembers():
                            k = classify(m.name)
                            if k and m.isfile():
                                one(m.name, k, lambda m=m: t.extractfile(m), m.size)
                else:
                    report.append((os.path.basename(path), None, 'Loại tệp không được dùng.'))
            except (zipfile.BadZipFile, tarfile.TarError, OSError) as e:
                report.append((os.path.basename(path), None, str(e)))
        for p in paths:
            visit(str(p))
        return report

    def status(self):
        have = {k: os.path.exists(self._target(k, v)) for k, v in PRIVATE_NAMES.items()}
        have['apk'] = os.path.exists(self._target('apk', ''))
        have['keystore'] = os.path.exists(self._target('keystore', ''))
        have['avatars'] = len(os.listdir(os.path.join(self.inputs, 'avatars')))
        private = [have[k] for k in PRIVATE_NAMES]
        have['mode'] = 'full' if all(private) else 'apk' if not any(private) else 'partial'
        return have

    # ------------------------------------------------------------------ nạp dữ liệu
    def _clear_drafts(self):
        self.player_edits, self.avatars, self.commentary = {}, {}, {}
        self.team_edits, self.lineup_teams, self.transfers = {}, set(), 0

    def _read_input(self, kind):
        with open(self._target(kind, PRIVATE_NAMES.get(kind, '')), 'rb') as f:
            return f.read()

    def load(self):
        st = self.status()
        if not st['apk']:
            raise ValueError('Chưa nhập APK game.')
        if st['mode'] == 'partial':
            missing = [PRIVATE_NAMES[k] for k in PRIVATE_NAMES if not st[k]]
            raise ValueError('Dữ liệu game nhập chưa đủ, còn thiếu: ' + ', '.join(missing) +
                             '. Hãy nhập đủ 4 tệp hoặc bỏ cả 4 để sửa trực tiếp dữ liệu trong APK.')
        self.apk = self._target('apk', '')
        with zipfile.ZipFile(self.apk) as z:
            self.catalog = json.loads(z.read(CATALOG))
            self.team_catalog = json.loads(z.read(TEAMS))
            self.config = json.loads(z.read(CONFIG))
            self.text_pak, self.fe_pak = z.read(TEXT_PAK), z.read(FE_PAK)
            if st['mode'] == 'full':
                self.profile = json.loads(self._read_input('profile'))
                players, teams, links = (self._read_input(k) for k in ('players', 'teams', 'links'))
            else:
                self.profile = json.loads(z.read(TEMPLATE))['PrD']
                players, teams, links = z.read(PLAYERS), z.read(NATIVE_TEAMS), z.read(TEAM_LINKS)
        self.mode, self.players_blob = st['mode'], players
        self.raw, self.offsets = p40.parse_table(players)
        self.teams_blob, self.links_blob = teams, links
        self.native_teams = p50.read_tables(teams, links)
        self.abbreviations = p60.team_abbreviations(self.text_pak)
        self.logos = p65_logo.logo_textures(self.fe_pak)
        self._clear_drafts()
        self.loaded = True
        return {'mode': self.mode, 'players': len(self.offsets), 'teams': len(self.native_teams),
                'owned': len(self.profile['Prf']['DrT']['Man']['LU'])}

    def _need(self):
        if not self.loaded:
            raise ValueError('Hãy nạp dữ liệu trước (load).')

    # ------------------------------------------------------------------ đọc cho giao diện
    def team_names(self):
        names = dict(self.team_catalog.get('names', {}))
        names.update({str(t): v['name'] for t, v in self.team_edits.items() if 'name' in v})
        return names

    def list_players(self, query='', owned_only=False):
        self._need()
        return p40.list_players(self.raw, self.offsets, self.catalog, self.profile, query, owned_only,
                                self.team_names(), tuple(self.team_catalog.get('national_ids', ())))

    def player_form(self, pid, countries=None):
        self._need()
        return p40.read_player_form(self.raw, self.offsets, self.catalog, self.profile, pid, countries)

    def team_roster(self, tid):
        self._need()
        return p50.read_tables(self.teams_blob, self.links_blob)[tid]

    def logo_preview(self, tid):
        """PIL RGBA của logo hiện có (gói gốc, chưa tính bản nháp)."""
        self._need()
        return p65_logo.decode_texture(self.logos[tid])

    # ------------------------------------------------------------------ chỉnh sửa (nháp)
    def edit_player(self, pid, values):
        self._need()
        values = dict(values)
        if 'commentary' in values:
            self.commentary[pid] = values.pop('commentary')
        avatar = values.get('avatar')
        if avatar:
            self.avatars[pid] = p60.prepare_avatar(avatar)
            values['avatar'] = 'webp'
        try:
            p40.prepare(self.profile, self.catalog, self.raw, self.offsets, pid, values)  # kiểm tra, ném lỗi sớm
        except KeyError as e:
            raise ValueError('Thiếu trường dữ liệu cầu thủ: %s (hãy bắt đầu từ player_form).' % e) from None
        self.player_edits[pid] = values

    def edit_team(self, tid, name=None, abbreviation=None, logo=None):
        self._need()
        if tid not in self.native_teams and str(tid) not in self.team_catalog.get('names', {}):
            raise ValueError('Đội không tồn tại.')
        entry = self.team_edits.setdefault(tid, {})
        if name is not None:
            p60.rename_team_text(self.text_pak, tid, name)
            entry['name'] = name
        if abbreviation is not None:
            p60.rename_team_text(self.text_pak, tid, abbreviation, abbreviated=True)
            entry['abbreviation'] = abbreviation
        if logo is not None:
            if tid not in self.logos:
                raise ValueError('Đội này chưa có logo gốc để thay thế.')
            p65_logo.prepare_image(logo)
            entry['logo'] = logo if isinstance(logo, bytes) else open(logo, 'rb').read()

    def swap_lineup(self, tid, first_pid, second_pid):
        self._need()
        self.links_blob = p50.swap_lineup(self.teams_blob, self.links_blob, tid, first_pid, second_pid)
        self.lineup_teams.add(tid)
        self.native_teams = p50.read_tables(self.teams_blob, self.links_blob)

    def set_formation(self, tid, code):
        self._need()
        self.teams_blob, self.links_blob = p50.change_formation(self.teams_blob, self.links_blob, tid, code)
        self.lineup_teams.add(tid)
        self.native_teams = p50.read_tables(self.teams_blob, self.links_blob)

    def transfer(self, pid, source, destination, source_replacement=None, target_starter=None):
        self._need()
        try:
            capacity = p50.squad_capacity(self.profile, self.config)
        except ValueError:
            capacity = 64
        prof, cat, teams, links, changed = p50.move(
            self.profile, self.catalog, self.teams_blob, self.links_blob, self.team_catalog, capacity, pid=pid,
            source=source, destination=destination, source_replacement=source_replacement, target_starter=target_starter)
        self.profile, self.catalog, self.teams_blob, self.links_blob = prof, cat, teams, links
        self.lineup_teams.update(changed)
        self.native_teams = p50.read_tables(teams, links)
        self.transfers += 1

    def set_option(self, name, enabled):
        if name not in OPTIONS:
            raise ValueError('Tùy chọn không tồn tại.')
        self.options[name] = bool(enabled)

    def pending(self):
        return {'players': len(self.player_edits), 'teams': len(self.team_edits), 'lineups': len(self.lineup_teams),
                'transfers': self.transfers, 'options': [k for k, v in self.options.items() if v]}

    def discard(self):
        self.load()

    # ------------------------------------------------------------------ áp dụng
    def _validate_clubs(self, profile, catalog, affected):
        lineup = profile['Prf']['DrT']['Man']['LU']
        if lineup:
            p50.validate(profile, catalog, self.teams_blob, self.links_blob, p50.squad_capacity(profile, self.config), sorted(affected))
            return
        tables = p50.read_tables(self.teams_blob, self.links_blob)
        for tid in affected:
            rows = tables[tid]['players']
            keepers = [r for r in rows[:11] if r['slot'] == 0]
            if len(rows) < 11 or len(keepers) != 1 or catalog['players'][str(keepers[0]['pid'])]['position_group'] != 0:
                raise ValueError(f'CLB {tid} thiếu đội hình hoặc thủ môn hợp lệ.')

    def _photo_assets(self, z, config, new_images):
        plan_cfg_bundle = json.loads(z.read(PHOTO_BUNDLE))
        known = {e['filename']: e for e in plan_cfg_bundle['data']}
        local = set(os.listdir(os.path.join(self.inputs, 'avatars')))
        new_config, paths = p60.photo_override_plan(config, new_images, lambda p: p.rsplit('/', 1)[1] in known or p.rsplit('/', 1)[1] in local)
        fresh = {paths[pid].rsplit('/', 1)[1]: data for pid, data in new_images.items()}

        def read_photo(name):
            if name in fresh:
                return fresh[name]
            p = os.path.join(self.inputs, 'avatars', name)
            if os.path.exists(p):
                return open(p, 'rb').read()
            if name in known:
                return z.read('assets/' + known[name]['asset'])
            raise ValueError('Thiếu ảnh avatar đã đặt trước đó: ' + name)
        assets, private = {}, {}
        for item in new_config['Common']['PlayerPhotos'].get('PhotoOverrides', []):
            filename = f"{item['ID']}_{item['Version']}.webp"
            data = read_photo(filename)
            if data[:4] != b'RIFF' or data[8:12] != b'WEBP':
                raise ValueError('WebP không hợp lệ: ' + filename)
            asset = 'droicer/export-photos/' + filename
            assets['assets/' + asset] = data
            plan_cfg_bundle['data'] = [e for e in plan_cfg_bundle['data'] if e['filename'] != filename]
            plan_cfg_bundle['data'].append({'filename': filename, 'asset': asset, 'bytes': len(data), 'sha256': _sha(data)})
            private[filename] = data
        assets[PHOTO_BUNDLE] = _dumps(plan_cfg_bundle)
        assets[CONFIG] = _dumps(new_config)
        return assets, private

    def _sanitized_state(self, profile):
        state = copy.deepcopy(profile)
        if not isinstance(state.get('metadata'), dict) or 'PrD' in state:
            raise ValueError('Hồ sơ game không thuộc định dạng offline được hỗ trợ.')
        lineup = state['Prf']['DrT']['Man']['LU']
        if not lineup or any(pid not in self.offsets for pid in lineup):
            raise ValueError('Đội hình sở hữu bị thiếu hoặc có ID không hợp lệ.')
        p50.synchronize(copy.deepcopy(state), state['Prf']['DrT']['Man'])
        state.pop('fresh_profile', None)
        state['local_credentials'] = False
        state['metadata'].pop('Tok', None)
        for k, v in (('UId', 0), ('LId', ''), ('GPa', ''), ('TId', '')):
            state['metadata'][k] = v
        return state

    def apply(self, name=None):
        """Dựng APK mới + dữ liệu riêng. Không bao giờ ghi đè đầu vào. Trả về dict đường dẫn/thông tin."""
        self._need()
        pend = self.pending()
        if not any(pend[k] for k in ('players', 'teams', 'lineups', 'transfers', 'options')):
            raise ValueError('Chưa có thay đổi nào để áp dụng.')
        edits = {pid: dict(v) for pid, v in self.player_edits.items()}
        new_profile, new_catalog, new_players = p40.prepare_batch(self.profile, self.catalog, self.raw, self.offsets, edits)
        if self.lineup_teams:
            self._validate_clubs(new_profile, new_catalog, self.lineup_teams)
        rep, private = {CATALOG: _dumps(new_catalog), PLAYERS: new_players}, {}
        with zipfile.ZipFile(self.apk) as z:
            teams_cat, text, fe, native = copy.deepcopy(self.team_catalog), self.text_pak, self.fe_pak, None
            for tid, v in self.team_edits.items():
                if 'name' in v:
                    text = p60.rename_team_text(text, tid, v['name'])
                    teams_cat['names'][str(tid)] = v['name']
                if 'abbreviation' in v:
                    text = p60.rename_team_text(text, tid, v['abbreviation'], abbreviated=True)
                if 'logo' in v:
                    fe = p65_logo.replace_team_logo(fe, tid, v['logo'])
            if text is not self.text_pak:
                rep[TEXT_PAK] = text
            if fe is not self.fe_pak:
                rep[FE_PAK] = fe
            if any('name' in v for v in self.team_edits.values()):
                rep[TEAMS] = _dumps(teams_cat)
            if self.lineup_teams or self.transfers:
                rep[NATIVE_TEAMS], rep[TEAM_LINKS] = self.teams_blob, self.links_blob
            # thư viện native: bình luận, cầu thủ trùng đội, sự nghiệp
            if self.commentary:
                from modules import p60_patches_avatar as _p
                lib = z.read(LIB)
                aliases, voices = _p.commentary_aliases(lib), _p.commentary_voices(lib)
                new_aliases = dict(aliases)
                for pid, choice in self.commentary.items():
                    if choice == _p.COMMENTARY_DEFAULT:
                        new_aliases.pop(pid, None)
                    elif choice in voices:
                        new_aliases[pid] = voices[choice]
                    else:
                        raise ValueError('Tên bình luận đã chọn không hợp lệ.')
                if new_aliases != aliases:
                    native = _p.commentary_patch_library(lib, new_aliases)
            if self.transfers:
                native = p60.owned_patch_library(native if native is not None else z.read(LIB))
            if self.options['career']:
                native = p60.career_patch_library(native if native is not None else z.read(LIB))
            if native is not None:
                rep[LIB] = native
            if self.options['difficulty']:
                rep[CONFIG] = p60.difficulty_patch_config(rep.get(CONFIG) or z.read(CONFIG))
            if new_profile.get(p50.PENDING):
                rep[ROSTER_DEX] = p60.roster_patch_dex(z.read(ROSTER_DEX))
            if self.options['stamina']:
                done = False
                for n in z.namelist():
                    if re.fullmatch(r'classes[0-9]*\.dex', n):
                        try:
                            rep[n] = p60.stamina_patch_dex(rep.get(n) or z.read(n))
                            done = True
                            break
                        except ValueError:
                            continue
                if not done:
                    raise ValueError('Không tìm thấy mã game phù hợp để vá thể lực (khác phiên bản).')
            if self.avatars:
                config = json.loads(rep[CONFIG]) if CONFIG in rep else self.config
                assets, photos = self._photo_assets(z, config, self.avatars)
                rep.update(assets)
                private.update(photos)
            # hồ sơ
            if self.mode == 'full':
                rep[TEMPLATE] = _dumps(self._sanitized_state(new_profile))
                private.update({'profile.json': _dumps(new_profile), 'players.dat': new_players,
                                'teams.dat': self.teams_blob, 'teamplayerlinks.dat': self.links_blob})
            elif new_profile != self.profile:
                seed = json.loads(z.read(TEMPLATE))
                seed['PrD'] = new_profile
                rep[TEMPLATE] = _dumps(seed)
            stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
            backup = os.path.join(self.backups, stamp)
            os.makedirs(backup)
            manifest = {'apk_sha256': self._hash_file(self.apk), 'mode': self.mode, 'pending': pend}
            for k, fixed in PRIVATE_NAMES.items():
                src = self._target(k, fixed)
                if os.path.exists(src):
                    shutil.copy2(src, backup)
            with open(os.path.join(backup, 'manifest.json'), 'w') as f:
                json.dump(manifest, f)
        out_dir = os.path.join(self.outputs, stamp)
        os.makedirs(out_dir)
        apk_out = os.path.join(out_dir, name or f'DLS25_edited_{stamp}.apk')
        key = self._key()
        p20.rewrite_apk(self.apk, apk_out, rep, key)
        info = p20.verify_apk(apk_out)
        warning = None
        try:
            if p20.verify_apk(self.apk)['cert_sha256'] != info['cert_sha256']:
                warning = 'Chữ ký khác bản game đang cài: phải gỡ game cũ (mất dữ liệu) trước khi cài, hoặc nhập đúng debug.keystore.'
        except ValueError:
            warning = 'Không đọc được chữ ký APK gốc; nếu cài đè báo lỗi, hãy gỡ game cũ hoặc nhập đúng debug.keystore.'
        if private:
            pdir = os.path.join(out_dir, 'private')
            os.makedirs(pdir)
            for fname, data in private.items():
                with open(os.path.join(pdir, fname), 'wb') as f:
                    f.write(data)
        return {'apk': apk_out, 'dir': out_dir, 'backup': backup, 'private': sorted(private), 'warning': warning,
                'cert_sha256': info['cert_sha256']}

    def _key(self):
        for path in (self._target('keystore', ''), p60._asset('signing', 'debug.keystore')):
            if os.path.exists(path):
                with open(path, 'rb') as f:
                    return p19.load_keystore(f.read(), self.password)
        raise ValueError('Chưa có debug.keystore để ký APK. Hãy nhập tệp debug.keystore.')

    @staticmethod
    def _hash_file(path):
        h = hashlib.sha256()
        with open(path, 'rb') as f:
            for chunk in iter(lambda: f.read(1 << 20), b''):
                h.update(chunk)
        return h.hexdigest()

    def export_to(self, result, dest_dir):
        """Chép kết quả apply() ra thư mục người dùng chọn (không ghi đè). Trả về danh sách tệp mới."""
        os.makedirs(dest_dir, exist_ok=True)
        copied = []
        for root, _, files in os.walk(result['dir']):
            for fname in files:
                rel = os.path.relpath(os.path.join(root, fname), result['dir'])
                dest = os.path.join(dest_dir, rel)
                if os.path.exists(dest):
                    raise ValueError('Tệp đã tồn tại, không ghi đè: ' + dest)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                shutil.copy2(os.path.join(root, fname), dest)
                copied.append(dest)
        return copied
