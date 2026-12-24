"""core_editor · Điều phối chỉnh sửa DLS25 hoàn toàn cục bộ (không root, không ADB, không server).

Luồng: import_files() (APK + dữ liệu game đã xuất qua Files/ZArchiver) → load() → chỉnh sửa (nháp)
→ apply(): sao lưu, dựng APK mới đã ký v2/v3 (+ tệp dữ liệu riêng để đặt lại nếu có thể) → export_to().
Mọi đường dẫn đều do giao diện truyền vào; module không biết gì về Android/SAF (UI copy content:// ra tệp trước).
"""
import copy
import datetime
import functools
import hashlib
import io
import json
import os
import re
import shutil
import tarfile
import tempfile
import threading
import time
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
APPEARANCE_FIELDS = ('country', 'face', 'hair', 'hair_color', 'beard', 'body', 'socks')
LOG_MAX = 200 * 1024
MUTATE_WAIT = 60  # giây: thao tác sửa nháp chờ khóa thay vì báo lỗi ngay
HEAVY_TASKS = {'import_files', 'import_as', 'load', 'restore', 'apply', 'export_to', 'clear_project', 'clear_cache', 'discard'}
FREE_AGENT = p50.FREE_AGENT
SORTS = ('none', 'ovr_desc', 'ovr_asc', 'price_desc', 'price_asc', 'name_asc', 'name_desc', 'pos_asc', 'pos_desc')


def page_window(current, total, around=2):
    """Số trang cần hiện: [1, None, 4, 5, 6, None, 20] (None = dấu …)."""
    keep = sorted({1, total} | set(range(max(1, current - around), min(total, current + around) + 1)))
    out = []
    for n in keep:
        if out and n - out[-1] > 1:
            out.append(None)
        out.append(n)
    return out


def _run_locked(self, fn, args, kwargs):
    prev, name, t0 = self.current_task, fn.__name__, time.monotonic()
    self.current_task = name
    heavy = name in HEAVY_TASKS
    try:
        if heavy:
            self.log('Bắt đầu: ' + name)
        result = fn(self, *args, **kwargs)
        dt = time.monotonic() - t0
        if heavy or dt > 1.0:
            self.log('Xong: %s (%.1f giây)' % (name, dt))
        return result
    except Exception as e:
        self.log(f'{name}: {e}', 'ERROR')
        raise
    finally:
        self.current_task = prev


def _exclusive(fn):
    """Tác vụ nặng (nhập/nạp/áp dụng/xuất/xóa): chỉ một lúc một việc; việc thứ hai bị từ chối ngay."""
    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        if not self._lock.acquire(blocking=False):
            raise ValueError('Đang chạy "%s", vui lòng đợi xong rồi thử lại.' % (self.current_task or 'tác vụ khác'))
        try:
            return _run_locked(self, fn, args, kwargs)
        finally:
            self._lock.release()
    return wrapper


def _mutating(fn):
    """Sửa nháp (cầu thủ/đội/chuyển nhượng...): nếu đang có việc khác thì CHỜ (tối đa MUTATE_WAIT giây) rồi mới chạy."""
    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        if not self._lock.acquire(timeout=MUTATE_WAIT):
            raise ValueError('Đang chạy "%s" quá lâu, vui lòng thử lại sau khi nó xong.' % (self.current_task or 'tác vụ khác'))
        try:
            return _run_locked(self, fn, args, kwargs)
        finally:
            self._lock.release()
    return wrapper


_INSTANCE = {}


def get_editor(workdir, temp_dirs=()):
    """Editor dùng chung cho cả tiến trình: không mất trạng thái khi giao diện kết nối lại."""
    key = os.path.abspath(workdir)
    if key not in _INSTANCE:
        _INSTANCE[key] = Editor(workdir, temp_dirs=temp_dirs)
    return _INSTANCE[key]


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
    def __init__(self, workdir, keystore_password=b'android', temp_dirs=()):
        self._lock = threading.RLock()
        self.current_task, self.fingerprint = None, None
        self.temp_dirs = [os.path.abspath(d) for d in temp_dirs if d]
        self.work = os.path.abspath(workdir)
        self.links_path = os.path.join(self.work, 'card_links.json')
        self.log_path, self._log_lock = os.path.join(self.work, 'app.log'), threading.Lock()
        self.inputs = os.path.join(self.work, 'inputs')
        self.backups = os.path.join(self.work, 'backups')
        self.outputs = os.path.join(self.work, 'out')
        for d in (self.inputs, os.path.join(self.inputs, 'avatars'), self.backups, self.outputs):
            os.makedirs(d, exist_ok=True)
        self.password = keystore_password
        self.options = dict.fromkeys(OPTIONS, False)
        self.card_groups = self._read_links()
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
            try:
                self._check(kind, tmp, name)
            except ValueError:
                raise
            except Exception as e:  # zlib/struct/zip/json hỏng -> báo lỗi rõ ràng
                raise ValueError('Tệp không hợp lệ hoặc bị hỏng: ' + name) from e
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

    @_exclusive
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

    @_exclusive
    def import_as(self, kind, path):
        """Nhập MỘT tệp với loại chỉ định (kể cả khi tên tệp không chuẩn, ví dụ 'players (1).dat')."""
        if kind not in ('apk', 'profile', 'players', 'teams', 'links', 'keystore', 'avatar'):
            raise ValueError('Loại tệp không hợp lệ.')
        name = os.path.basename(path)
        if kind == 'avatar' and not AVATAR_RE.fullmatch(name):
            raise ValueError('Tên ảnh phải có dạng <ID>_<phiên bản>.webp')
        with open(path, 'rb') as f:
            return self._store(kind, name, f, os.path.getsize(path))

    def files_status(self):
        """Trạng thái từng tệp đầu vào để giao diện hiển thị."""
        rows = []
        for kind, label in (('apk', 'APK game'), ('profile', 'profile.json'), ('players', 'players.dat'), ('teams', 'teams.dat'),
                            ('links', 'teamplayerlinks.dat'), ('keystore', 'debug.keystore')):
            path = self._target(kind, PRIVATE_NAMES.get(kind, ''))
            ok = os.path.exists(path)
            rows.append({'kind': kind, 'label': label, 'present': ok, 'size': os.path.getsize(path) if ok else 0})
        avatars = os.listdir(os.path.join(self.inputs, 'avatars'))
        rows.append({'kind': 'avatar', 'label': 'Ảnh .webp', 'present': bool(avatars), 'size': len(avatars)})
        return rows

    def _fingerprint(self):
        out = []
        for root, _, files in os.walk(self.inputs):
            for f in sorted(files):
                if not f.endswith('.part'):
                    st = os.stat(os.path.join(root, f))
                    out.append((os.path.relpath(os.path.join(root, f), self.inputs), st.st_size, st.st_mtime_ns))
        return tuple(sorted(out))

    def needs_reload(self):
        """True nếu chưa nạp, hoặc tệp đầu vào trên ổ đĩa đã đổi kể từ lần nạp cuối."""
        return not self.loaded or self.fingerprint != self._fingerprint()

    @_exclusive
    def restore(self):
        """Tự nạp lại từ inputs/ (sau khi app khởi động lại / kết nối lại). None nếu không có gì để khôi phục."""
        if not self.needs_reload():
            return None
        st = self.status()
        if not st['apk'] or st['mode'] == 'partial':
            return None
        return self.load()

    # ------------------------------------------------------------------ cache
    @staticmethod
    def _tree_size(path):
        total = 0
        for root, _, files in os.walk(path):
            for f in files:
                try:
                    total += os.path.getsize(os.path.join(root, f))
                except OSError:
                    pass
        return total

    def _safe_temp_dirs(self):
        """Thư mục tạm hợp lệ: không chứa, không nằm trong, và không trùng inputs/ hay thư mục làm việc."""
        real = os.path.realpath
        keep = [real(self.inputs), real(self.work), real(self.outputs), real(self.backups)]
        safe = []
        for d in self.temp_dirs:
            r = real(d)
            if os.path.isdir(r) and len(r.split(os.sep)) > 2 and all(
                    r != k and not k.startswith(r + os.sep) and not r.startswith(k + os.sep) for k in keep):
                safe.append(r)
        return safe

    def _part_files(self):
        return [os.path.join(self.inputs, f) for f in os.listdir(self.inputs) if f.endswith('.part')]

    def cache_info(self):
        return {'temp': sum(self._tree_size(d) for d in self._safe_temp_dirs()) + sum(os.path.getsize(f) for f in self._part_files() if os.path.exists(f)),
                'outputs': self._tree_size(self.outputs), 'backups': self._tree_size(self.backups), 'inputs': self._tree_size(self.inputs)}

    @staticmethod
    def _empty_dir(path):
        freed = 0
        for entry in os.scandir(path):
            try:
                if entry.is_dir(follow_symlinks=False):
                    freed += Editor._tree_size(entry.path)
                    shutil.rmtree(entry.path)
                else:
                    freed += entry.stat().st_size
                    os.remove(entry.path)
            except OSError:
                pass
        return freed

    @_exclusive
    def clear_cache(self, outputs=False, backups=False, temp=True):
        """Xóa tệp tạm / bản xuất cũ / sao lưu. KHÔNG BAO GIỜ đụng tới inputs/."""
        freed = 0
        if temp:
            for d in self._safe_temp_dirs():
                freed += self._empty_dir(d)
            for f in self._part_files():
                try:
                    freed += os.path.getsize(f)
                    os.remove(f)
                except OSError:
                    pass
        if outputs:
            freed += self._empty_dir(self.outputs)
        if backups:
            freed += self._empty_dir(self.backups)
        return freed

    def _unload(self):
        """Giải phóng bộ nhớ dữ liệu đã nạp."""
        for name in ('apk', 'catalog', 'team_catalog', 'config', 'text_pak', 'fe_pak', 'profile', 'raw', 'offsets', 'players_blob', 'teams_blob',
                     'links_blob', 'native_teams', 'abbreviations', 'logos', '_index', '_last_query'):
            setattr(self, name, None)
        self.loaded, self.fingerprint = False, None
        self._clear_drafts()

    @_exclusive
    def clear_project(self, include_outputs=False, include_backups=False, force=False):
        """Xóa dự án đã nạp (toàn bộ inputs/). CHỈ chạy khi người dùng chủ động gọi; không hàm nào tự gọi nó.
        Có nháp chưa áp dụng thì từ chối, trừ khi force=True. Liên kết thẻ (card_links.json) được giữ nguyên."""
        if os.path.realpath(self.inputs) != os.path.realpath(os.path.join(self.work, 'inputs')):
            raise ValueError('Thư mục dữ liệu nhập không an toàn, đã hủy.')
        if self.loaded and not force:
            pend = {k: v for k, v in self.pending().items() if v and k != 'options'}
            if pend:
                raise ValueError('Còn thay đổi chưa áp dụng (%s). Hãy áp dụng hoặc xác nhận bỏ qua.' % ', '.join(f'{k}: {v}' for k, v in pend.items()))
        freed = self._empty_dir(self.inputs)
        os.makedirs(os.path.join(self.inputs, 'avatars'), exist_ok=True)
        if include_outputs:
            freed += self._empty_dir(self.outputs)
        if include_backups:
            freed += self._empty_dir(self.backups)
        self._unload()
        return freed

    def clean_temp(self):
        """Dọn tạm khi thoát app. Bỏ qua nếu đang có tác vụ chạy; không bao giờ lỗi, không đụng inputs/."""
        if not self._lock.acquire(blocking=False):
            return 0
        try:
            return self.clear_cache(temp=True)
        except Exception:
            return 0
        finally:
            self._lock.release()

    # ------------------------------------------------------------------ nhật ký
    def log(self, message, level='INFO'):
        line = '%s [%s] %s\n' % (datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'), level, str(message).replace('\n', ' | '))
        with self._log_lock:
            try:
                if os.path.exists(self.log_path) and os.path.getsize(self.log_path) > LOG_MAX:  # giữ nửa cuối khi quá lớn
                    with open(self.log_path, 'rb') as f:
                        f.seek(-LOG_MAX // 2, 2)
                        tail = f.read()
                    with open(self.log_path, 'wb') as f:
                        f.write(tail[tail.find(b'\n') + 1:])
                with open(self.log_path, 'a', encoding='utf-8') as f:
                    f.write(line)
            except OSError:
                pass

    def read_log(self, max_lines=300):
        try:
            with open(self.log_path, encoding='utf-8', errors='replace') as f:
                return f.read().splitlines()[-max_lines:]
        except OSError:
            return []

    def clear_log(self):
        with self._log_lock:
            try:
                open(self.log_path, 'w').close()
            except OSError:
                pass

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
        self.hidden_drafts, self.deletions, self.created, self.avatar_removals = {}, set(), set(), set()
        self.lib_transfers = 0  # số lần chuyển nhượng cần vá thư viện game
        self.my_team_moves = 0  # số lần chuyển người vào/ra ĐỘI CỦA BẠN

    def _read_input(self, kind):
        with open(self._target(kind, PRIVATE_NAMES.get(kind, '')), 'rb') as f:
            return f.read()

    @_exclusive
    def load(self):
        self.loaded = False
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
        self._build_index()
        self.loaded_manager = copy.deepcopy(self.profile['Prf']['DrT']['Man'])  # mốc để biết lần này có đổi đội hình của bạn không
        self.loaded_pending = bool(self.profile.get(p50.PENDING))
        self._clear_drafts()
        self.fingerprint = self._fingerprint()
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

    def _build_index(self):
        """Chỉ mục tên/ID/đội/OVR/giá/vị trí để tìm kiếm tức thời (dựng khi nạp, dựng lại sau chuyển nhượng)."""
        names, national = self.team_names(), set(self.team_catalog.get('national_ids', ()))
        owned = set(self.profile['Prf']['DrT']['Man']['LU'])
        rows = []
        for key, item in self.catalog['players'].items():
            pid = int(key)
            if pid not in self.offsets:
                continue
            name = p40.player_name(self.raw, self.offsets, pid)
            teams = [names.get(str(t), f'Đội ID {t}') for t in item.get('native_teams', []) if t not in national]
            team = ', '.join(teams) or 'Chưa xác định CLB'
            ira = item['profile'].get('IRa')
            ovr = ira / 100 if ira is not None else float(item.get('rating', 0))
            pos = item.get('position', self.raw[self.offsets[pid] + 146])
            group = item.get('position_group', 2)
            draft = self.player_edits.get(pid)
            if draft:  # danh sách hiển thị theo bản nháp (tên, vị trí, OVR, giá)
                try:
                    pos = int(str(draft['position']).split(' - ')[0])
                    ovr = p40.rating_preview(pos, [int(v) // 10 for v in draft['current']], self.catalog) / 100
                    name, group = f"{draft['first'].strip()} {draft['last'].strip()}".strip(), p40.POSITIONS[pos][1]
                except (KeyError, ValueError):
                    pass
            nname = p40.search_text(name)
            rows.append({'pid': pid, 'name': name, 'team': team, 'pos': pos, 'abbr': p40.POSITIONS.get(pos, (str(pos),))[0].split(' ')[0],
                         'ovr': int(ovr), 'ovr_f': ovr, 'price': p40.player_value(int(ovr), group, self.config),
                         'owned': pid in owned, 'created': pid in self.created, 'hidden': self.hidden_drafts.get(pid, bool(item.get('hidden'))), 'deleted': pid in self.deletions, 'nname': nname, 'hay': nname + ' ' + p40.search_text(team) + ' ' + key})
        rows.sort(key=lambda r: r['pid'])
        self._index, self._index_dirty, self._last_query = rows, False, None

    def query_players(self, query='', owned_only=False, sort='none', page=1, per_page=100):
        """Tìm + sắp xếp + phân trang. Trả {'rows', 'total', 'page', 'pages'}; page được kẹp vào [1, pages]."""
        self._need()
        if sort not in SORTS:
            raise ValueError('Kiểu sắp xếp không hợp lệ.')
        if getattr(self, '_index', None) is None or getattr(self, '_index_dirty', True):
            self._build_index()
        key = (query or '', bool(owned_only), sort)
        if self._last_query and self._last_query[0] == key:
            rows = self._last_query[1]
        else:
            words = p40.search_text(query or '').split()
            rows = [r for r in self._index if (not owned_only or r['owned']) and all(w in r['hay'] for w in words)]
            if sort == 'ovr_desc':
                rows = sorted(rows, key=lambda r: (-r['ovr_f'], r['pid']))
            elif sort == 'ovr_asc':
                rows = sorted(rows, key=lambda r: (r['ovr_f'], r['pid']))
            elif sort == 'price_desc':
                rows = sorted(rows, key=lambda r: (-r['price'], r['pid']))
            elif sort == 'price_asc':
                rows = sorted(rows, key=lambda r: (r['price'], r['pid']))
            elif sort in ('name_asc', 'name_desc'):
                rows = sorted(rows, key=lambda r: (r['nname'], r['pid']), reverse=sort == 'name_desc')
            elif sort in ('pos_asc', 'pos_desc'):
                rows = sorted(rows, key=lambda r: (r['pos'], r['nname'], r['pid']), reverse=sort == 'pos_desc')
            self._last_query = (key, rows)
        per_page = max(1, int(per_page))
        pages = max(1, -(-len(rows) // per_page))
        page = min(max(1, int(page)), pages)
        return {'rows': rows[(page - 1) * per_page:page * per_page], 'total': len(rows), 'page': page, 'pages': pages}

    def list_players(self, query='', owned_only=False):
        self._need()
        return p40.list_players(self.raw, self.offsets, self.catalog, self.profile, query, owned_only,
                                self.team_names(), tuple(self.team_catalog.get('national_ids', ())))

    def player_form(self, pid, countries=None):
        """Form cầu thủ; nếu đã có bản nháp thì hiển thị giá trị của bản nháp (không hiện lại dữ liệu gốc)."""
        self._need()
        form = p40.read_player_form(self.raw, self.offsets, self.catalog, self.profile, pid, countries)
        draft = self.player_edits.get(pid)
        if draft:
            for key in form:
                if key != 'avatar' and key in draft:
                    form[key] = draft[key]
        return form

    def team_roster(self, tid):
        self._need()
        return p50.read_tables(self.teams_blob, self.links_blob)[tid]

    def logo_preview(self, tid):
        """PIL RGBA của logo hiện có (gói gốc, chưa tính bản nháp)."""
        self._need()
        return p65_logo.decode_texture(self.logos[tid])

    # ------------------------------------------------------------------ chỉnh sửa (nháp)
    @_mutating
    def edit_player(self, pid, values):
        self._need()
        if pid in self.deletions:
            raise ValueError('Cầu thủ đang chờ xóa.')
        values = dict(values)
        if 'commentary' in values:
            self.commentary[pid] = values.pop('commentary')
        avatar = values.get('avatar')
        if avatar == p40.AVATAR_REMOVE:
            self.avatars.pop(pid, None)
            self.avatar_removals.add(pid)
        elif avatar:
            self.avatars[pid] = p60.prepare_avatar(io.BytesIO(avatar) if isinstance(avatar, (bytes, bytearray)) else avatar)
            self.avatar_removals.discard(pid)
            values['avatar'] = 'webp'
        try:
            p40.prepare(self.profile, self.catalog, self.raw, self.offsets, pid, values)  # kiểm tra, ném lỗi sớm
        except KeyError as e:
            raise ValueError('Thiếu trường dữ liệu cầu thủ: %s (hãy bắt đầu từ player_form).' % e) from None
        self.player_edits[pid] = values
        self._index_dirty = True

    @_mutating
    def create_player(self, template_pid, new_pid=None, first='Cầu thủ', last='Mới'):
        """Tạo cầu thủ mới bằng cách nhân bản cầu thủ mẫu (xuất hiện ngay trong danh sách, chưa thuộc CLB nào)."""
        self._need()
        if template_pid in self.deletions:
            raise ValueError('Cầu thủ mẫu đang chờ xóa.')
        new_pid = int(new_pid) if new_pid else p40.next_free_pid(self.offsets, self.catalog)
        self.raw, self.offsets, self.catalog = p40.create_record(self.raw, self.offsets, self.catalog, template_pid, new_pid, first, last)
        self.created.add(new_pid)
        self._index_dirty = True
        return new_pid

    def preview(self, position, shown_stats):
        """Xem trước khi tạo/sửa: OVR, giá tự tính và độ hiếm từ vị trí + 10 chỉ số hiển thị (0-100, theo thứ tự STATS)."""
        self._need()
        ira = p40.rating_preview(position, shown_stats, self.catalog)
        group = p40.POSITIONS[position][1] if position in p40.POSITIONS else 2
        return {'ovr': ira / 100, 'rating': ira // 100, 'price': p40.player_value(ira // 100, group, self.config),
                'rarity': p40.rarity_for(ira // 100), 'group': group}

    def ovr_for_price(self, price, position):
        """Game tính giá từ OVR nên không đặt giá riêng được: gợi ý OVR nguyên gần mức giá mong muốn."""
        self._need()
        group = p40.POSITIONS[position][1] if position in p40.POSITIONS else 2
        rating = p40.ovr_for_price(price, group, self.config)
        return {'rating': rating, 'price': p40.player_value(rating, group, self.config)}

    @_mutating
    def create_player_full(self, template_pid=None, values=None, new_pid=None, first='Cầu thủ', last='Mới', club=None, link_with=None):
        """Tạo cầu thủ hoàn chỉnh trong MỘT bước: nhân bản mẫu -> áp form -> (tùy chọn) vào CLB -> (tùy chọn) liên kết thẻ.
        Lỗi ở bất kỳ bước nào thì hoàn tác sạch (không để lại cầu thủ nửa vời)."""
        self._need()
        if template_pid is None:  # không chọn mẫu: dùng nền trung tính theo nhóm vị trí
            pos = int(str((values or {}).get('position', '')).split(' - ')[0] or -1) if (values or {}).get('position') else None
            template_pid = self.default_template(p40.POSITIONS[pos][1] if pos in p40.POSITIONS else None)
        if link_with is not None and str(link_with) not in self.catalog['players']:
            raise ValueError('Cầu thủ cần liên kết không tồn tại.')
        pid = self.create_player(template_pid, new_pid, first, last)
        try:
            if values:
                form = self.player_form(pid)
                form.update({k: v for k, v in values.items() if k in form})
                self.edit_player(pid, form)
            if club is not None:
                self.transfer(pid, None, club)
        except Exception:
            self.raw, self.offsets, self.catalog = p40.delete_records(self.raw, self.offsets, self.catalog, [pid])
            self.created.discard(pid)
            self.player_edits.pop(pid, None)
            self.avatars.pop(pid, None)
            self._index_dirty = True
            raise
        if link_with is not None:
            self.link_cards([pid, link_with])
        return pid

    def default_template(self, group=None):
        """Bản ghi nền trung tính dùng khi người dùng không chọn mẫu: cầu thủ thường, không đặc biệt, không ẩn/nghỉ, có sẵn."""
        self._need()
        ok = [int(k) for k, v in self.catalog['players'].items()
              if int(k) in self.offsets and not v.get('custom_player') and not v.get('special_type') and not v.get('rarity') and v.get('available', True)
              and not v.get('hidden') and not v.get('retired') and int(k) not in self.deletions and (group is None or v.get('position_group') == group)]
        if not ok:
            raise ValueError('Không tìm thấy bản ghi nền phù hợp.')
        return min(ok)

    def avatar_state(self, pid):
        """Trạng thái ảnh đại diện: cờ ảnh trong bản ghi, ảnh do bạn nạp (override), ảnh đã bị tắt, và nháp đang chờ."""
        self._need()
        settings = (self.config.get('Common') or {}).get('PlayerPhotos') or {}
        return {'flag': bool(self.raw[self.offsets[pid] + 176] & 0x40), 'override': any(i.get('ID') == pid for i in settings.get('PhotoOverrides', [])),
                'disabled': pid in settings.get('DisabledPlayers', []), 'pending': 'remove' if pid in self.avatar_removals else 'set' if pid in self.avatars else None}

    def next_pid(self):
        self._need()
        return p40.next_free_pid(self.offsets, self.catalog)

    def appearance(self, pid, countries=None):
        """Quốc tịch + ngoại hình (mã dạng form và hex byte) của một cầu thủ, để tra cứu / copy sang cầu thủ khác."""
        self._need()
        form = self.player_form(pid, countries)
        return {'pid': pid, 'name': self.catalog['players'][str(pid)]['name'], 'fields': {k: form[k] for k in APPEARANCE_FIELDS},
                'hex': p40.appearance_hex(self.raw, self.offsets[pid])}

    # ------------------------------------------------------------------ liên kết thẻ cùng cầu thủ (dữ liệu của tool, game không biết)
    def _read_links(self):
        try:
            with open(self.links_path, encoding='utf-8') as f:
                groups = [sorted({int(x) for x in g}) for g in json.load(f)]
            return [g for g in groups if len(g) >= 2]
        except (OSError, ValueError, TypeError):
            return []

    def _save_links(self):
        fd, tmp = tempfile.mkstemp(dir=self.work, suffix='.part')
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(self.card_groups, f)
        os.replace(tmp, self.links_path)

    def linked_cards(self, pid):
        return next((sorted(set(g) - {pid}) for g in self.card_groups if pid in g), [])

    def suggest_links(self, pid):
        """Gợi ý: cầu thủ khác có cùng tên (không dấu), chưa nằm trong nhóm của pid."""
        self._need()
        if getattr(self, '_index', None) is None or self._index_dirty:
            self._build_index()
        me = next((r for r in self._index if r['pid'] == pid), None)
        skip = set(self.linked_cards(pid)) | {pid}
        return [r for r in self._index if me and r['nname'] == me['nname'] and r['pid'] not in skip]

    @_mutating
    def link_cards(self, pids):
        pids = {int(p) for p in pids}
        unknown = [p for p in pids if str(p) not in self.catalog['players']]
        if len(pids) < 2 or unknown:
            raise ValueError('Cần ít nhất 2 cầu thủ hợp lệ để liên kết.' + (f' Không có ID: {unknown}' if unknown else ''))
        merged = set(pids)
        for g in self.card_groups:
            if merged & set(g):
                merged |= set(g)
        self.card_groups = [g for g in self.card_groups if not merged & set(g)] + [sorted(merged)]
        self._save_links()

    @_mutating
    def unlink_card(self, pid):
        self.card_groups = [g for g in ([x for x in grp if x != pid] for grp in self.card_groups) if len(g) >= 2]
        self._save_links()

    def link_conflicts(self):
        """Nhóm thẻ cùng cầu thủ đang cùng nằm trong một đội (đội CLB hoặc đội của bạn)."""
        self._need()
        names, found = self.team_names(), []
        places = {names.get(str(t), f'Đội ID {t}'): {r['pid'] for r in team['players']} for t, team in self.native_teams.items()}
        places['đội của bạn'] = set(self.profile['Prf']['DrT']['Man']['LU'])
        for g in self.card_groups:
            for place, members in places.items():
                both = sorted(set(g) & members)
                if len(both) >= 2:
                    found.append({'where': place, 'pids': both})
        return found

    def _guard_links(self, pid, destination):
        members = ({r['pid'] for r in self.native_teams[destination]['players']} if destination in self.native_teams
                   else set(self.profile['Prf']['DrT']['Man']['LU']) if destination == p50.MY_TEAM else set())
        clash = sorted(set(self.linked_cards(pid)) & members)
        if clash:
            raise ValueError('Không thể chuyển: cùng cầu thủ (thẻ khác, ID %s) đã ở đội này.' % ', '.join(map(str, clash)))

    def player_flags(self, pid):
        self._need()
        item = self.catalog['players'].get(str(pid))
        if item is None:
            raise ValueError('Cầu thủ không tồn tại.')
        return {'hidden': self.hidden_drafts.get(pid, bool(item.get('hidden'))), 'deleted': pid in self.deletions}

    @_mutating
    def set_hidden(self, pid, hidden):
        """Ẩn / bật lại cầu thủ (đặt cờ hidden trong catalog; dữ liệu giữ nguyên, bật lại được)."""
        flags = self.player_flags(pid)
        if flags['deleted']:
            raise ValueError('Cầu thủ đang chờ xóa; hãy hoàn tác xóa trước.')
        if bool(hidden) == bool(self.catalog['players'][str(pid)].get('hidden')):
            self.hidden_drafts.pop(pid, None)
        else:
            self.hidden_drafts[pid] = bool(hidden)
        self._index_dirty = True

    def _references(self, pid):
        """Nơi cầu thủ đang được dùng (đội hình CLB / đội của tôi) -> không cho xóa hẳn."""
        names = self.team_names()
        where = [names.get(str(t), f'Đội ID {t}') for t, team in self.native_teams.items() if any(r['pid'] == pid for r in team['players'])]
        man = self.profile['Prf']['DrT']['Man']
        if pid in man['LU'] or pid in man.get('Ro', []) or any(c['PID'] == pid for c in self.profile['Prf']['PrPs']['PrPl']):
            where.append('đội của bạn')
        return where

    @_mutating
    def delete_player(self, pid):
        """Đánh dấu xóa hẳn (thực hiện khi áp dụng). Bị chặn nếu cầu thủ còn trong đội hình nào."""
        flags = self.player_flags(pid)
        refs = self._references(pid)
        if refs:
            raise ValueError('Không thể xóa: cầu thủ đang thuộc %s. Hãy chuyển đi trước, hoặc dùng "Ẩn".' % ', '.join(refs[:4]))
        self.deletions.add(pid)
        self.hidden_drafts.pop(pid, None)
        self.avatars.pop(pid, None)
        self.avatar_removals.discard(pid)
        self.player_edits.pop(pid, None)
        self._index_dirty = True

    @_mutating
    def cancel_delete(self, pid):
        self.deletions.discard(pid)
        self._index_dirty = True

    @_mutating
    def edit_team(self, tid, name=None, abbreviation=None, logo=None):
        self._need()
        if tid not in self.native_teams and str(tid) not in self.team_catalog.get('names', {}):
            raise ValueError('Đội không tồn tại.')
        entry = self.team_edits.setdefault(tid, {})
        if name is not None:
            p60.rename_team_text(self.text_pak, tid, name)
            entry['name'] = name
            self._index_dirty = True
        if abbreviation is not None:
            p60.rename_team_text(self.text_pak, tid, abbreviation, abbreviated=True)
            entry['abbreviation'] = abbreviation
        if logo is not None:
            if tid not in self.logos:
                raise ValueError('Đội này chưa có logo gốc để thay thế.')
            p65_logo.prepare_image(logo)
            entry['logo'] = logo if isinstance(logo, bytes) else open(logo, 'rb').read()

    @_mutating
    def swap_lineup(self, tid, first_pid, second_pid):
        self._need()
        self.links_blob = p50.swap_lineup(self.teams_blob, self.links_blob, tid, first_pid, second_pid)
        self.lineup_teams.add(tid)
        self.native_teams = p50.read_tables(self.teams_blob, self.links_blob)

    @_mutating
    def set_formation(self, tid, code):
        self._need()
        self.teams_blob, self.links_blob = p50.change_formation(self.teams_blob, self.links_blob, tid, code)
        self.lineup_teams.add(tid)
        self.native_teams = p50.read_tables(self.teams_blob, self.links_blob)

    @_mutating
    def transfer(self, pid, source, destination, source_replacement=None, target_starter=None):
        self._need()
        if pid in self.deletions:
            raise ValueError('Cầu thủ đang chờ xóa.')
        self._guard_links(pid, destination)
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
        if p50.MY_TEAM in (source, destination):
            self.my_team_moves += 1
        if destination != p50.FREE_AGENT or source == p50.MY_TEAM:  # thả cầu thủ CLB ra tự do thì không đụng tới thư viện
            self.lib_transfers += 1
        self._index_dirty = True

    def set_option(self, name, enabled):
        if name not in OPTIONS:
            raise ValueError('Tùy chọn không tồn tại.')
        self.options[name] = bool(enabled)

    def pending(self):
        return {'players': len(self.player_edits), 'teams': len(self.team_edits), 'lineups': len(self.lineup_teams),
                'transfers': self.transfers, 'hidden': len(self.hidden_drafts), 'deleted': len(self.deletions), 'created': len(self.created), 'options': [k for k, v in self.options.items() if v]}

    @_exclusive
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

    def _photo_assets(self, z, config, new_images, removals=()):
        """Dựng tài sản ảnh. removals: cầu thủ bị xóa ảnh -> bỏ ảnh thay thế, thêm vào DisabledPlayers (game dùng ảnh in-game).
        Trả (tài sản mới, ảnh riêng, danh sách tệp ảnh cũ cần gỡ khỏi APK)."""
        bundle = json.loads(z.read(PHOTO_BUNDLE))
        known = {e['filename']: e for e in bundle['data']}
        config = copy.deepcopy(config)
        settings = config['Common']['PlayerPhotos']
        dropped = []
        if removals:
            kept = []
            for item in settings.get('PhotoOverrides', []):
                (dropped.append(f"{item['ID']}_{item['Version']}.webp") if item['ID'] in removals else kept.append(item))
            settings['PhotoOverrides'] = kept
            disabled = settings.setdefault('DisabledPlayers', [])
            disabled.extend(p for p in sorted(removals) if p not in disabled)
        if new_images:  # nạp ảnh mới cho cầu thủ từng bị tắt ảnh -> bật lại
            settings['DisabledPlayers'] = [p for p in settings.get('DisabledPlayers', []) if p not in new_images]
        local = set(os.listdir(os.path.join(self.inputs, 'avatars')))
        new_config, paths = p60.photo_override_plan(config, new_images, lambda p: p.rsplit('/', 1)[1] not in known and p.rsplit('/', 1)[1] not in local)  # True = đường dẫn còn trống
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
        assets, private, remove = {}, {}, []
        bundle['data'] = [e for e in bundle['data'] if e['filename'] not in dropped]
        for name in dropped:
            if name in known:
                remove.append('assets/' + known[name]['asset'])
        for item in new_config['Common']['PlayerPhotos'].get('PhotoOverrides', []):
            filename = f"{item['ID']}_{item['Version']}.webp"
            data = read_photo(filename)
            if data[:4] != b'RIFF' or data[8:12] != b'WEBP':
                raise ValueError('WebP không hợp lệ: ' + filename)
            asset = 'droicer/export-photos/' + filename
            assets['assets/' + asset] = data
            bundle['data'] = [e for e in bundle['data'] if e['filename'] != filename]
            bundle['data'].append({'filename': filename, 'asset': asset, 'bytes': len(data), 'sha256': _sha(data)})
            private[filename] = data
        assets[PHOTO_BUNDLE] = _dumps(bundle)
        assets[CONFIG] = _dumps(new_config)
        return assets, private, [r for r in remove if r not in assets]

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

    @_exclusive
    def apply(self, name=None):
        """Dựng APK mới + dữ liệu riêng. Không bao giờ ghi đè đầu vào. Trả về dict đường dẫn/thông tin."""
        self._need()
        pend = self.pending()
        if not any(pend[k] for k in ('players', 'teams', 'lineups', 'transfers', 'options', 'hidden', 'deleted', 'created')):
            raise ValueError('Chưa có thay đổi nào để áp dụng.')
        edits = {pid: dict(v) for pid, v in self.player_edits.items()}
        raw, offsets, base_catalog = self.raw, self.offsets, self.catalog
        if self.hidden_drafts or self.deletions:
            base_catalog = copy.deepcopy(self.catalog)
            for pid, flag in self.hidden_drafts.items():
                if flag:
                    base_catalog['players'][str(pid)]['hidden'] = True
                else:
                    base_catalog['players'][str(pid)].pop('hidden', None)
            if self.deletions:
                raw, offsets, base_catalog = p40.delete_records(raw, offsets, base_catalog, self.deletions)
        new_profile, new_catalog, new_players = p40.prepare_batch(self.profile, base_catalog, raw, offsets, edits)
        if self.lineup_teams:
            self._validate_clubs(new_profile, new_catalog, self.lineup_teams)
        rep, private, remove_assets, notes = {CATALOG: _dumps(new_catalog), PLAYERS: new_players}, {}, [], []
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
            if self.lib_transfers:
                native = p60.owned_patch_library(native if native is not None else z.read(LIB))
            if self.options['career']:
                native = p60.career_patch_library(native if native is not None else z.read(LIB))
            if native is not None:
                rep[LIB] = native
            if self.options['difficulty']:
                rep[CONFIG] = p60.difficulty_patch_config(rep.get(CONFIG) or z.read(CONFIG))
            self._prepare_roster_dex(z, rep, new_profile, edits, notes)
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
            removals = {pid for pid, v in edits.items() if v.get('avatar') == p40.AVATAR_REMOVE}
            if self.avatars or removals:
                config = json.loads(rep[CONFIG]) if CONFIG in rep else self.config
                assets, photos, dropped = self._photo_assets(z, config, self.avatars, removals)
                rep.update(assets)
                private.update(photos)
                remove_assets.extend(dropped)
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
            base_stamp, n = stamp, 1
            while os.path.exists(os.path.join(self.backups, stamp)) or os.path.exists(os.path.join(self.outputs, stamp)):
                n += 1
                stamp = f'{base_stamp}_{n}'  # hai lần áp dụng trong cùng một giây vẫn ra thư mục khác nhau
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
        p20.rewrite_apk(self.apk, apk_out, rep, key, remove=tuple(remove_assets))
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
        if self.deletions:
            self.card_groups = [g for g in ([x for x in grp if x not in self.deletions] for grp in self.card_groups) if len(g) >= 2]
            self._save_links()
        if self.card_groups:
            shutil.copy2(self.links_path, os.path.join(out_dir, 'card_links.json'))
        return {'apk': apk_out, 'dir': out_dir, 'backup': backup, 'private': sorted(private), 'warning': warning,
                'link_warnings': self.link_conflicts(), 'notes': notes,
                'cert_sha256': info['cert_sha256']}

    # ------------------------------------------------------------------ bản vá theo phiên bản game
    @staticmethod
    def _registry():
        """assets/patches/registry.json (tùy chọn): thêm bản vá đồng bộ đội hình cho bản game khác mà không cần sửa code.
        {"roster": [{"original": "<sha256 DEX gốc>", "payload": "tên_tệp.dex", "patched": "<sha256 DEX đã vá>"}]}"""
        try:
            with open(p60._asset('patches', 'registry.json'), encoding='utf-8') as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _read_payload(self, entry):
        data = open(p60._asset('patches', os.path.basename(entry['payload'])), 'rb').read()
        if entry.get('patched') and hashlib.sha256(data).hexdigest() != entry['patched']:
            raise ValueError('Bản vá trong registry.json bị hỏng hoặc sai mã kiểm tra.')
        return data

    def _prepare_roster_dex(self, z, rep, new_profile, edits, notes):
        """Vá đồng bộ đội hình cho DEX nếu hồ sơ cần (tìm ở mọi classes*.dex, kể cả bản vá khai báo trong registry.json)."""
        if not new_profile.get(p50.PENDING):
            return
        roster = self._registry().get('roster', [])
        by_orig = {e['original']: e for e in roster if e.get('original') and e.get('payload')}
        patched_ok = {e['patched'] for e in roster if e.get('patched')}
        known = {p60.DEX_ORIGINAL, p60.DEX_LEGACY, p60.DEX_PATCHED}
        dex_target, dex, seen = ROSTER_DEX, z.read(ROSTER_DEX), []
        for n in sorted(x for x in z.namelist() if re.fullmatch(r'classes[0-9]*\.dex', x)):
            data = dex if n == ROSTER_DEX else z.read(n)
            h = hashlib.sha256(data).hexdigest()
            seen.append(f'{n}:{h[:8]}')
            if h in by_orig:
                rep[n] = self._read_payload(by_orig[h])
                return
            if h in patched_ok:
                return
            if h in known:
                dex_target, dex = n, data
                break
        try:
            rep[dex_target] = p60.roster_patch_dex(dex)
        except ValueError as e:
            digest = hashlib.sha256(dex).hexdigest()[:12] + ' | các DEX: ' + ', '.join(seen)
            owned = {c['PID'] for c in self.profile['Prf']['PrPs']['PrPl']} | set(self.loaded_manager.get('LU', []))
            if self.my_team_moves or any(pid in owned for pid in edits):  # bạn thật sự đụng tới đội/cầu thủ của mình
                raise ValueError(f'{e} (classes5.dex: {digest}). Lần này bạn đã đổi đội hình hoặc cầu thủ trong đội của mình nên bắt buộc phải có bản vá này.') from None
            # Không đụng tới đội của mình: phần "đồng bộ" chỉ là chỉnh tự động hồ sơ có sẵn -> giữ nguyên hồ sơ đội hình như game đã lưu
            new_profile['Prf']['DrT']['Man'] = copy.deepcopy(self.loaded_manager)
            if self.loaded_pending:
                new_profile[p50.PENDING] = True
            else:
                new_profile.pop(p50.PENDING, None)
            notes.append(f'Bỏ qua đồng bộ đội hình: mã game (classes5.dex: {digest}) khác phiên bản đã kiểm tra; vì lần này bạn không đổi đội hình hay cầu thủ trong đội của mình nên hồ sơ đội hình được giữ nguyên.')

    @_exclusive
    def compat_report(self):
        """Báo cáo tương thích của bản game đang nạp: chức năng nào dùng được, chức năng nào cần bản vá riêng."""
        self._need()
        roster = self._registry().get('roster', [])
        known = {p60.DEX_ORIGINAL: 'bản gốc đã kiểm tra', p60.DEX_LEGACY: 'bản gốc đã kiểm tra (cũ)', p60.DEX_PATCHED: 'ĐÃ có bản vá đồng bộ đội hình'}
        known.update({e['original']: 'có bản vá riêng (registry.json)' for e in roster if e.get('original')})
        known.update({e['patched']: 'ĐÃ có bản vá riêng (registry.json)' for e in roster if e.get('patched')})
        lines, roster_ok, stamina_ok = ['✓ Sửa dữ liệu cầu thủ/đội/ảnh: dùng được với mọi bản game (dữ liệu lấy và ghi lại ngay trong APK của bạn).'], False, False
        with zipfile.ZipFile(self.apk) as z:
            for n in sorted(x for x in z.namelist() if re.fullmatch(r'classes[0-9]*\.dex', x)):
                data = z.read(n)
                h = hashlib.sha256(data).hexdigest()
                state = known.get(h)
                roster_ok = roster_ok or bool(state)
                try:
                    p60.stamina_patch_dex(data)
                    stamina_ok = True
                except Exception:
                    pass
                if state or n == ROSTER_DEX:
                    lines.append(f'{n}: {h[:8]} → {state or "KHÔNG nhận diện"}')
            lib = z.read(LIB)
        lines.insert(1, ('✓' if roster_ok else '✗') + ' Vá đồng bộ đội hình (cần khi đổi đội/cầu thủ của BẠN): ' + ('có' if roster_ok else 'KHÔNG có cho bản game này'))
        for label, fn in (('Vá cầu thủ trùng đội (chuyển nhượng)', p60.owned_patch_library), ('Vá sự nghiệp', p60.career_patch_library)):
            try:
                fn(lib)
                lines.append(f'✓ {label}: có')
            except Exception as e:
                lines.append(f'✗ {label}: KHÔNG có cho bản game này ({str(e)[:70]})')
        lines.append(('✓' if stamina_ok else '✗') + ' Vá thể lực: ' + ('có' if stamina_ok else 'KHÔNG có cho bản game này'))
        self.log('Tương thích: ' + ' | '.join(lines))
        return lines

    def latest_result(self):
        """Bản dựng APK mới nhất còn trong thư mục out/ (kể cả từ phiên trước), hoặc None."""
        try:
            names = sorted((d for d in os.listdir(self.outputs) if os.path.isdir(os.path.join(self.outputs, d))), reverse=True)
        except OSError:
            return None
        for d in names:
            path = os.path.join(self.outputs, d)
            apks = sorted(f for f in os.listdir(path) if f.endswith('.apk'))
            if apks:
                pdir = os.path.join(path, 'private')
                return {'apk': os.path.join(path, apks[0]), 'dir': path, 'backup': None, 'warning': None, 'link_warnings': [], 'notes': [], 'cert_sha256': None,
                        'private': sorted(os.listdir(pdir)) if os.path.isdir(pdir) else []}
        return None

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

    @_exclusive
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
