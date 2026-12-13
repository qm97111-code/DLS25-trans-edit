"""p40 · Dữ liệu cầu thủ DLS25 (players.dat + catalog26.json + profile.json).

Thuần Python, không tkinter/ADB. Mọi hàm nhận bytes/dict qua tham số.

Bố cục players.dat (zlib): header '<III' = (134300, 10, count), sau đó count bản ghi 200 byte.
Offset trong bản ghi: 0 tên(32) · 32 họ(48) · 80 tên ngắn(32) · 112 PID(H) · 116 quốc gia(H)
118 tóc(H) · 120 màu tóc(H) · 122 khuôn mặt(H) · 125 râu(B) · 142 chiều cao(H) · 146/147 vị trí(B)
151 chân thuận(B) · 152.. 10 chỉ số gốc(H, thứ tự NATIVE_ORDER) · 173 tất(2 bit thấp)
174 năm thẻ(H) · 176 cờ(I: 0x10/0x20 thân hình, 0x40 avatar, CARD_FLAG_MASK thẻ) · 186 kiểu thẻ(H)
"""
import copy
import struct
import unicodedata
import zlib

RECORD_SIZE = 200
TABLE_VERSION, TABLE_KIND = 134300, 10

STATS = ('Sức mạnh', 'Thể lực', 'Tốc độ', 'Tăng tốc', 'Kiểm soát', 'Chuyền', 'Sút', 'Tắc bóng', 'Phản xạ', 'Bắt bóng')
STAT_DISPLAY_ORDER = (2, 3, 1, 0, 4, 5, 6, 7, 8, 9)
NATIVE_ORDER = (3, 2, 1, 0, 7, 4, 6, 5, 8, 9)
FEET = {0: 'Trái', 1: 'Phải', 2: 'Hai chân, ưu tiên trái', 3: 'Hai chân, ưu tiên phải'}
FOOT_LABEL = {0: 'Trái', 1: 'Phải', 2: 'Hai chân', 3: 'Hai chân'}  # hiển thị: chỉ Phải / Trái / Hai chân
FOOT_CHOICES = {0: 'Trái', 1: 'Phải', 3: 'Hai chân'}  # lựa chọn khi sửa (3 = hai chân, ưu tiên phải); mã 2 cũ vẫn đọc/ghi được


CB_CODES = (3, 4, 5)  # 3 trung vệ lệch trái, 4 giữa, 5 lệch phải: giao diện chỉ hiện một "CB · Trung vệ"


def position_options():
    return [f'{k} - {v[0]}' for k, v in POSITIONS.items() if k not in (3, 4)]  # mã 5 đại diện cho CB


def normalize_position(selected, original):
    """Người dùng chọn 'CB' mà cầu thủ vốn là CB mã 3/4/5 -> giữ nguyên mã gốc (không đổi ngầm sang mã khác)."""
    sel, org = _code(selected, 'Vị trí'), _code(original, 'Vị trí')
    return original if sel in CB_CODES and org in CB_CODES else selected


def foot_options():
    return [f'{k} - {v}' for k, v in FOOT_CHOICES.items()]


def normalize_foot(selected, original):
    """Người dùng chọn 'Hai chân' mà cầu thủ vốn là mã 2 hoặc 3 -> giữ nguyên mã gốc (không đổi ngầm 2 thành 3)."""
    sel, org = _code(selected, 'Chân thuận'), _code(original, 'Chân thuận')
    return original if FOOT_LABEL.get(sel) == FOOT_LABEL.get(org) == 'Hai chân' else selected

SOCKS = {0: 'Dài', 1: 'Ngắn', 2: 'Kiểu 2 (chưa xác minh)', 3: 'Kiểu 3 (chưa xác minh)'}
BODY_TYPES = {0: 'Bình thường', 1: 'Gầy', 2: 'Đậm / chắc'}
CARD_TYPES = {0: 'Thường', 1: 'Special xám', 2: 'Special tím', 3: 'Special xanh'}
CARD_FLAGS = {0: 0, 1: 0x800, 2: 0x8000, 3: 0x10000}
CARD_FLAG_MASK = 0x18800
CARD_STYLES = {0: 'normal', 1: 'classic', 2: 'season_special', 3: 'modern_classic'}
HAIR_COLORS = ('Đen', 'Nâu sáng', 'Nâu đậm', 'Vàng', 'Vàng đậm', 'Hung', 'Xám', 'Vàng rất sáng', 'Xanh dương', 'Đỏ', 'Hồng', 'Xanh lá', 'Hung sáng')
BEARD_STYLES = ('Không râu', 'Ria mép', 'Râu dê', 'Râu quai hàm', 'Râu mỏ neo', 'Râu đầy', 'Râu mai', 'Râu lún phún', 'Ria mép và quai hàm', 'Ria mép và râu mai', 'Râu dê kiểu 2', 'Râu dê kiểu 3')
POSITIONS = {0: ('GK · Thủ môn', 0), 1: ('LB · Hậu vệ trái', 1), 2: ('RB · Hậu vệ phải', 1), 3: ('CB · Trung vệ', 1), 4: ('CB · Trung vệ', 1), 5: ('CB · Trung vệ', 1), 6: ('LWB · Hậu vệ biên trái', 1), 7: ('RWB · Hậu vệ biên phải', 2), 8: ('DM · Tiền vệ phòng ngự', 2), 11: ('CM · Tiền vệ trung tâm', 2), 16: ('RM · Tiền vệ phải', 2), 17: ('LM · Tiền vệ trái', 2), 18: ('AM · Tiền vệ tấn công', 2), 19: ('CF · Tiền đạo cắm', 3), 20: ('LW · Tiền đạo cánh trái', 3), 21: ('RW · Tiền đạo cánh phải', 3), 22: ('SS · Hộ công', 3)}


# ── Tiện ích chung ──────────────────────────────────────────────────────────

def parse_integer(value, field):
    text = str(value).strip()
    if not text:
        raise ValueError(f'{field}: đang để trống. Hãy nhập số nguyên hoặc chọn một giá trị trong danh sách.')
    try:
        return int(text)
    except ValueError:
        raise ValueError(f'{field}: giá trị {text!r} không hợp lệ. Hãy nhập số nguyên (ví dụ: 0, 100), không dùng chữ hoặc số thập phân.') from None


def _code(value, field):
    """Lấy mã số từ chuỗi dạng '12 - Tên' hoặc số thuần."""
    return parse_integer(str(value).split(' - ', 1)[0], field)


def error_message(error):
    detail = str(error).strip()
    if isinstance(error, ValueError) and 'invalid literal for int() with base 10:' in detail:
        return ('Có giá trị cần là số nguyên nhưng đang để trống hoặc chứa ký tự không hợp lệ. '
                'Hãy kiểm tra các ô nhập số và ô chọn trước khi thử lại.\n\nChi tiết kỹ thuật: ' + detail)
    return detail or f'Thao tác thất bại ({type(error).__name__}).'


def search_text(value):
    normalized = unicodedata.normalize('NFD', value.casefold().replace('đ', 'd'))
    return ''.join(char for char in normalized if not unicodedata.combining(char))


def body_type(flags):
    return 2 if flags & 0x20 else 1 if flags & 0x10 else 0


# ── players.dat ─────────────────────────────────────────────────────────────

def parse_table(blob):
    """Giải nén players.dat → (bytearray, {pid: offset})."""
    raw = bytearray(zlib.decompress(blob))
    if len(raw) < 12:
        raise ValueError('Dữ liệu cầu thủ bị thiếu.')
    version, kind, count = struct.unpack_from('<III', raw)
    if version != TABLE_VERSION or kind != TABLE_KIND or len(raw) != 12 + count * RECORD_SIZE:
        raise ValueError('Định dạng players.dat không được hỗ trợ.')
    offsets = {}
    for i in range(count):
        off = 12 + i * RECORD_SIZE
        pid = struct.unpack_from('<H', raw, off + 112)[0]
        if pid in offsets:
            raise ValueError('ID cầu thủ trùng trong dữ liệu gốc.')
        offsets[pid] = off
    return raw, offsets


def delete_records(raw, offsets, catalog, pids):
    """Xóa hẳn cầu thủ khỏi bảng + catalog. Trả (raw mới, offsets mới, catalog mới); không sửa đầu vào."""
    pids = {int(p) for p in pids}
    missing = sorted(p for p in pids if p not in offsets)
    if missing:
        raise ValueError('Không tìm thấy cầu thủ ID %s.' % ', '.join(map(str, missing)))
    keep = [bytes(raw[off:off + RECORD_SIZE]) for pid, off in sorted(offsets.items(), key=lambda kv: kv[1]) if pid not in pids]
    new = bytearray(raw[:12])
    struct.pack_into('<I', new, 8, len(keep))
    for rec in keep:
        new += rec
    new_offsets = {struct.unpack_from('<H', rec, 112)[0]: 12 + i * RECORD_SIZE for i, rec in enumerate(keep)}
    cat = dict(catalog)
    cat['players'] = {k: v for k, v in catalog['players'].items() if int(k) not in pids}
    return new, new_offsets, cat


CUSTOM_ID_START = 30000  # vùng ID cầu thủ tự tạo trong catalog thật (custom_player, custom_captain_id)


def rarity_for(rating):
    """Độ hiếm theo OVR nguyên (đúng với 12.442/12.442 cầu thủ trong catalog): <70 -> 0, 70-79 -> 1, >=80 -> 2."""
    return 2 if rating >= 80 else 1 if rating >= 70 else 0


def next_free_pid(offsets, catalog):
    used = set(offsets) | {int(k) for k in catalog['players']}
    return max(CUSTOM_ID_START, max(used) + 1) if used else CUSTOM_ID_START


def rating_preview(position, shown_stats, catalog):
    """OVR (đơn vị 1/100, như IRa) từ 10 chỉ số hiển thị 0-100 theo thứ tự STATS và vị trí."""
    group = POSITIONS[position][1] if position in POSITIONS else 2
    return calculate_rating([int(v) * 10 for v in shown_stats], group, catalog)


def ovr_for_price(price, position_group, config):
    """OVR nguyên gần nhất cho mức giá mong muốn (game tính giá từ OVR + nhóm vị trí, không lưu giá riêng)."""
    return min(range(40, 101), key=lambda r: abs(player_value(r, position_group, config) - price))


def create_record(raw, offsets, catalog, template_pid, new_pid, first='Cầu thủ', last='Mới'):
    """Nhân bản cầu thủ mẫu thành cầu thủ MỚI (ID mới, tên mới, chưa thuộc CLB nào).
    Trả (raw mới, offsets mới, catalog mới); không sửa đầu vào."""
    if template_pid not in offsets or str(template_pid) not in catalog['players']:
        raise ValueError('Không tìm thấy cầu thủ mẫu.')
    if not 1 <= new_pid <= 0xFFFF:
        raise ValueError('ID cầu thủ phải từ 1 đến 65535.')
    if new_pid in offsets or str(new_pid) in catalog['players']:
        raise ValueError(f'ID {new_pid} đã tồn tại.')
    first, last = first.strip(), last.strip()
    if not first or not last:
        raise ValueError('Tên và họ không được để trống.')
    record = bytearray(raw[offsets[template_pid]:offsets[template_pid] + RECORD_SIZE])
    struct.pack_into('<H', record, 112, new_pid)
    set_name(record, 0, 32, first)
    set_name(record, 32, 48, last)
    set_name(record, 80, 32, '', allow_empty=True)
    new = bytearray(raw)
    struct.pack_into('<I', new, 8, len(offsets) + 1)
    new_offsets = dict(offsets)
    new_offsets[new_pid] = len(new)
    new += record
    cat = dict(catalog)
    cat['players'] = dict(catalog['players'])
    item = copy.deepcopy(catalog['players'][str(template_pid)])
    card_type, year = struct.unpack_from('<H', record, 186)[0], struct.unpack_from('<H', record, 174)[0]
    item.update({'name': f'{first} {last}', 'native_teams': [], 'available': True, 'hidden': False, 'retired': False})
    item['profile']['PID'] = new_pid
    item['rarity'] = rarity_for(item['rating'])
    item['custom_player'] = {'height_cm': struct.unpack_from('<H', record, 142)[0], 'weight_kg': 70, 'card': CARD_TYPES.get(card_type, CARD_TYPES[0]),
                             'edition_year': year, 'native25_card_style': CARD_STYLES.get(card_type, 'normal'),
                             'native25_card_flag': CARD_FLAGS.get(card_type, 0), 'face_donor': template_pid}
    cat['players'][str(new_pid)] = item
    return new, new_offsets, cat


def appearance_from_hex(text):
    """Giải mã chuỗi hex ngoại hình (định dạng của appearance_hex, có thể kèm dấu cách / dấu |) thành các ô của form."""
    digits = ''.join(ch for ch in str(text) if ch in '0123456789abcdefABCDEF')
    if len(digits) != 38:
        raise ValueError('Mã hex ngoại hình phải đủ 38 ký tự hex (24 + 14), đang có %d.' % len(digits))
    a, b = bytes.fromhex(digits[:24]), bytes.fromhex(digits[24:])
    country, hair, color, face = struct.unpack_from('<4H', a); beard = a[9]
    socks, body = b[0] & 3, body_type(struct.unpack_from('<I', b, 3)[0])
    if socks not in SOCKS or body not in BODY_TYPES or not 0 <= face <= 12 or not 0 <= hair <= 31 or color >= len(HAIR_COLORS) or beard >= len(BEARD_STYLES):
        raise ValueError('Mã hex ngoại hình chứa giá trị không hợp lệ.')
    return {'country': str(country), 'face': f'{face} - Mẫu {face}', 'hair': f'{hair} - Kiểu {hair}', 'hair_color': f'{color} - {HAIR_COLORS[color]}',
            'beard': f'{beard} - {BEARD_STYLES[beard]}', 'body': f'{body} - {BODY_TYPES[body]}', 'socks': f'{socks} - {SOCKS[socks]}'}


def appearance_hex(raw, off):
    """Hex các byte ngoại hình: [+116..+128) quốc tịch/tóc/màu tóc/khuôn mặt/râu | [+173..+180) tất/thân hình."""
    return raw[off + 116:off + 128].hex() + ' | ' + raw[off + 173:off + 180].hex()


def build_table(raw):
    """Nén lại bảng cầu thủ để ghi players.dat."""
    return zlib.compress(bytes(raw), 9)


def read_name(raw, off, length):
    chars = struct.unpack_from('<' + 'H' * (length // 2), raw, off)
    end = next((i for i, c in enumerate(chars) if c == 0), len(chars))
    return raw[off:off + end * 2].decode('utf-16le')


def set_name(raw, off, size, value, allow_empty=False):
    if '\0' in value:
        raise ValueError('Tên không hợp lệ.')
    encoded = value.encode('utf-16le')
    if (not allow_empty and not value.strip()) or len(encoded) > size - 2:
        raise ValueError(f'Tên phải có nội dung và tối đa {size // 2 - 1} ký tự UTF-16.')
    raw[off:off + size] = encoded + bytes(size - len(encoded))


def native_stats(raw, off):
    """Đọc 10 chỉ số gốc từ bản ghi, trả về theo thứ tự STATS."""
    stats = [0] * 10
    for slot, index in enumerate(NATIVE_ORDER):
        stats[index] = struct.unpack_from('<H', raw, off + 152 + slot * 2)[0]
    return stats


AVATAR_REMOVE = '__xoa_anh__'  # giá trị đặc biệt của values['avatar']: xóa ảnh đại diện
STAT_ABBR = ('STR', 'STA', 'SPE', 'ACC', 'CON', 'PAS', 'SHO', 'TAC', 'GKR', 'GKH')  # cùng thứ tự với STATS / PSt
STAT_RAW_MAX = 1000  # thang file: 899 hiển thị là 89 (phần dư 9 là "đuôi" cần giữ nguyên)


def stat_to_raw(shown, original=None):
    """Chỉ số hiển thị 0..100 -> thang file. Không đổi so với bản gốc thì trả đúng giá trị gốc (giữ đuôi);
    đổi thì ghi shown*10 + đuôi gốc, kẹp tối đa STAT_RAW_MAX."""
    if isinstance(shown, str):
        shown = parse_integer(shown, 'Chỉ số')
    if not 0 <= shown <= 100:
        raise ValueError('Chỉ số phải từ 0 đến 100.')
    if original is not None and shown == original // 10:
        return original
    return min(STAT_RAW_MAX, shown * 10 + (original % 10 if original is not None else 0))


def stats_from_single(shown, base, current):
    """Một bộ chỉ số duy nhất trên giao diện (theo 'chỉ số hiện tại'): ô không đổi giữ nguyên cả gốc lẫn hiện tại;
    ô có đổi thì ghi cả hai (giữ phần dư đơn vị riêng của từng bên). Trả (base mới, current mới), đều thang file."""
    if not len(shown) == len(base) == len(current) == 10:
        raise ValueError('Cần đủ 10 chỉ số.')
    new_base, new_current = [], []
    for s, b, c in zip(shown, base, current):
        s, b, c = (parse_integer(s, 'Chỉ số') if isinstance(s, str) else s), int(b), int(c)
        if s == c // 10:
            new_base.append(b)
            new_current.append(c)
        else:
            new_base.append(stat_to_raw(s, b))
            new_current.append(stat_to_raw(s, c))
    return new_base, new_current


def stats_for_display(values):
    """values: 10 chỉ số theo thứ tự STATS/PSt (thang file). Trả [(index, 'SPE', 'Tốc độ', 67)] theo thứ tự hiển thị của game."""
    return [(i, STAT_ABBR[i], STATS[i], int(values[i]) // 10) for i in STAT_DISPLAY_ORDER]


def stats_from_display(shown, originals):
    """shown: 10 giá trị hiển thị theo thứ tự STATS/PSt (chuỗi hoặc số); originals: 10 giá trị gốc (thang file)."""
    if len(shown) != 10 or len(originals) != 10:
        raise ValueError('Cần đủ 10 chỉ số.')
    return [stat_to_raw(s, int(o)) for s, o in zip(shown, originals)]


def player_value(rating, position_group, config):
    """Giá cầu thủ (xu) theo OVR và nhóm vị trí (0 GK, 1 hậu vệ, 2 tiền vệ, 3 tiền đạo), tính từ Common.PlayerValues
    của config: nội suy mũ ExpFactor giữa Min/Max, làm tròn tới bội số của 5. Khớp 5/5 giá quan sát trong game."""
    pv = (config.get('Common') or {}).get('PlayerValues')
    if not pv:
        return 0
    n = ('Gk', 'Def', 'Mid', 'Att')[position_group if position_group in (0, 1, 2, 3) else 2]
    lo, hi, a, b = pv[n + 'MinRating'], pv[n + 'MaxRating'], pv[n + 'MinValue'], pv[n + 'MaxValue']
    t = max(0.0, min(1.0, (rating - lo) / (hi - lo))) if hi > lo else 0.0
    exp = pv.get('ExpFactorWhole', 2) + pv.get('ExpFactorTenths', 0) / 10
    return int((a + (b - a) * t ** exp) / 5 + 0.5) * 5


def player_name(raw, offsets, pid):
    off = offsets[pid]
    return (read_name(raw, off, 32) + ' ' + read_name(raw, off + 32, 48)).strip()


def calculate_rating(stats, position_group, catalog):
    if len(stats) != 10 or any(not 0 <= value <= 1000 for value in stats):
        raise ValueError('Cần 10 chỉ số từ 0 đến 1000 để tính OVR.')
    weights = catalog['rating_weights'][0 if position_group == 0 else 1]
    if len(weights) != 10:
        raise ValueError('Bộ trọng số OVR trong catalog không hợp lệ.')
    total = catalog['rating_bias'] + sum(value * weight for value, weight in zip(stats, weights))
    return max(0, min(9999, total // 10000))


# ── Ghi thay đổi ────────────────────────────────────────────────────────────

def set_card_type(item, table, off, card_type, year):
    old_type = struct.unpack_from('<H', table, off + 186)[0]
    old_year = struct.unpack_from('<H', table, off + 174)[0]
    if card_type == old_type and year == old_year:
        return
    if card_type not in CARD_TYPES:
        raise ValueError('Kiểu thẻ này chỉ được giữ nguyên, không thể chỉnh năm.')
    if card_type and not 1900 <= year <= 2100:
        raise ValueError('Năm thẻ Special cần từ 1900 đến 2100.')
    if not card_type and year:
        raise ValueError('Thẻ thường không dùng năm; hãy xóa năm.')
    if item.get('special_type', 0) != old_type:
        raise ValueError('Loại thẻ trong catalog và dữ liệu game không khớp.')
    flags = struct.unpack_from('<I', table, off + 176)[0]
    struct.pack_into('<I', table, off + 176, (flags & ~CARD_FLAG_MASK) | CARD_FLAGS[card_type])
    struct.pack_into('<H', table, off + 174, year)
    struct.pack_into('<H', table, off + 186, card_type)
    item['special_type'] = card_type
    if isinstance(item.get('custom_player'), dict):
        custom = item['custom_player']
        custom['edition_year'] = year
        custom['native25_card_flag'] = CARD_FLAGS[card_type]
        custom['native25_card_style'] = CARD_STYLES[card_type]
        custom['card'] = CARD_TYPES[card_type]


def apply_player(result, cat, table, offsets, pid, values):
    """Áp một bộ giá trị form vào profile (result), catalog (cat) và bảng (table)."""
    if pid not in offsets or str(pid) not in cat['players']:
        raise ValueError('Không tìm thấy cầu thủ trong danh mục.')
    matches = [p for p in result['Prf']['PrPs']['PrPl'] if p['PID'] == pid and 1 in p['PPt']]
    owned = pid in result['Prf']['DrT']['Man']['LU']
    if len(matches) != (1 if owned else 0):
        raise ValueError('Không xác định được duy nhất hồ sơ cầu thủ.')
    item = cat['players'][str(pid)]
    player = matches[0] if owned else copy.deepcopy(item['profile'])
    off = offsets[pid]
    first, last = values['first'].strip(), values['last'].strip()
    if first != read_name(table, off, 32):
        set_name(table, off, 32, first)
    if last != read_name(table, off + 32, 48):
        set_name(table, off + 32, 48, last)
    nickname = values['nickname'].strip()
    if nickname != read_name(table, off + 80, 32):
        set_name(table, off + 80, 32, nickname, allow_empty=True)
    country = _code(values['country'], 'Quốc gia')
    height = parse_integer(values['height'], 'Chiều cao (cm)')
    if not 0 <= country <= 255 or not 120 <= height <= 230:
        raise ValueError('Mã quốc gia phải từ 0–255 và chiều cao từ 120–230 cm.')
    struct.pack_into('<H', table, off + 116, country)
    struct.pack_into('<H', table, off + 142, height)
    if isinstance(item.get('custom_player'), dict):
        item['custom_player']['height_cm'] = height
    foot = _code(values['foot'], 'Chân thuận')
    if foot not in FEET:
        raise ValueError('Chân thuận không hợp lệ.')
    table[off + 151] = foot
    item['foot'] = foot
    socks = _code(values['socks'], 'Kiểu tất')
    if socks not in SOCKS:
        raise ValueError('Kiểu tất không hợp lệ.')
    table[off + 173] = (table[off + 173] & 0xfc) | socks
    body = _code(values['body'], 'Thân hình')
    if body not in BODY_TYPES:
        raise ValueError('Kiểu thân hình không hợp lệ.')
    flags = struct.unpack_from('<I', table, off + 176)[0]
    if body != body_type(flags):
        struct.pack_into('<I', table, off + 176, (flags & ~0x30) | (0, 0x10, 0x20)[body])
    if values.get('avatar') == AVATAR_REMOVE:
        table[off + 176] &= 0xBF  # bỏ cờ ảnh: game dùng ảnh ngoại hình in-game
    elif values.get('avatar'):
        table[off + 176] |= 0x40
    if 'card_type' in values:
        card_type = _code(values['card_type'], 'Kiểu thẻ')
        year_text = str(values.get('card_year', '')).strip()
        year = parse_integer(year_text, 'Năm thẻ Special') if year_text else 0
        set_card_type(item, table, off, card_type, year)
    face = _code(values['face'], 'Khuôn mặt')
    if face != struct.unpack_from('<H', table, off + 122)[0]:
        if not 0 <= face <= 12:
            raise ValueError('Mã khuôn mặt cần từ 0 đến 12.')
        struct.pack_into('<H', table, off + 122, face)
    hair = _code(values['hair'], 'Kiểu tóc')
    if hair != struct.unpack_from('<H', table, off + 118)[0]:
        if not 0 <= hair <= 31:
            raise ValueError('Mã kiểu tóc cần từ 0 đến 31.')
        struct.pack_into('<H', table, off + 118, hair)
    hair_color = _code(values['hair_color'], 'Màu tóc')
    if hair_color != struct.unpack_from('<H', table, off + 120)[0]:
        if not 0 <= hair_color < len(HAIR_COLORS):
            raise ValueError('Mã màu tóc không hợp lệ.')
        struct.pack_into('<H', table, off + 120, hair_color)
    beard = _code(values['beard'], 'Kiểu râu')
    if beard != table[off + 125]:
        if not 0 <= beard < len(BEARD_STYLES):
            raise ValueError('Mã kiểu râu không hợp lệ.')
        table[off + 125] = beard
    position = _code(values['position'], 'Vị trí')
    if position not in POSITIONS and position != table[off + 146]:
        raise ValueError('Vị trí cầu thủ không hợp lệ.')
    position_group = POSITIONS[position][1] if position in POSITIONS else item['position_group']
    if position != table[off + 146]:
        table[off + 146] = table[off + 147] = position
    base_changed = position_group != item['position_group']
    item['position'] = position
    item['position_group'] = position_group
    item['profile']['PGP'] = player['PGP'] = position_group
    base = [parse_integer(x, f'Chỉ số gốc - {STATS[i]}') for i, x in enumerate(values['base'])]
    current = [parse_integer(x, f'Chỉ số hiện tại - {STATS[i]}') for i, x in enumerate(values['current'])]
    boost = [parse_integer(x, f'FSt - {STATS[i]}') for i, x in enumerate(values['boost'])]
    if not all(0 <= x <= 1000 for x in base + current) or not all(-1000 <= x <= 1000 for x in boost):
        raise ValueError('Chỉ số gốc/hiện tại cần từ 0–1000; FSt từ -1000 đến 1000.')
    base_changed = base_changed or base != item['profile']['PSt']
    base_rating = calculate_rating(base, player['PGP'], cat) if owned or base_changed else item['profile']['IRa']
    for i, index in enumerate(NATIVE_ORDER):
        if base[index] != item['profile']['PSt'][index]:
            struct.pack_into('<H', table, off + 152 + i * 2, base[index])
    # IRa là OVR khởi điểm (trần huấn luyện); PSt của thẻ sở hữu mang phần nâng cấp.
    player['PSt'], player['FSt'], player['IRa'] = current, boost, base_rating
    item['name'] = first + ' ' + last
    item['profile']['PSt'] = base
    if owned or base_changed:
        item['rating'] = base_rating // 100
        if 'rarity' in item:
            item['rarity'] = rarity_for(item['rating'])
    item['profile']['IRa'] = base_rating
    if not owned and base_changed:
        for entry in result['Prf']['PrPs']['PrPl']:
            if entry['PID'] == pid and entry.get('PPt') == [4]:
                entry['PSt'], entry['IRa'], entry['PGP'] = base[:], base_rating, position_group


def prepare_batch(profile, catalog, raw, offsets, edits, sync=None):
    """Áp nhiều chỉnh sửa lên bản sao → (profile mới, catalog mới, players.dat đã nén).

    sync(result_profile, previous_manager) đồng bộ đội hình; mặc định dùng
    modules.p50_transfers_sync.synchronize.
    """
    if sync is None:
        from modules.p50_transfers_sync import synchronize as sync
    result, cat, table = copy.deepcopy(profile), copy.deepcopy(catalog), bytearray(raw)
    for pid, values in edits.items():
        try:
            apply_player(result, cat, table, offsets, pid, values)
        except ValueError as e:
            name = catalog['players'].get(str(pid), {}).get('name', 'Không rõ tên')
            raise ValueError(f'Cầu thủ {name} (ID {pid}):\n{error_message(e)}') from e
    sync(result, profile['Prf']['DrT']['Man'])
    return result, cat, build_table(table)


def prepare(profile, catalog, raw, offsets, pid, values, sync=None):
    return prepare_batch(profile, catalog, raw, offsets, {pid: values}, sync)


# ── Đọc cho giao diện ───────────────────────────────────────────────────────

def read_player_form(raw, offsets, catalog, profile, pid, countries=None):
    """Giá trị form hiện tại của cầu thủ (chuỗi) — đầu vào ngược của apply_player."""
    off = offsets[pid]
    item = catalog['players'][str(pid)]
    owned_card = next((x for x in profile['Prf']['PrPs']['PrPl'] if x['PID'] == pid and 1 in x['PPt']), None)
    card = owned_card or item['profile']
    country = struct.unpack_from('<H', raw, off + 116)[0]
    foot, position, socks = raw[off + 151], raw[off + 146], raw[off + 173] & 3
    body = body_type(struct.unpack_from('<I', raw, off + 176)[0])
    face = struct.unpack_from('<H', raw, off + 122)[0]
    hair = struct.unpack_from('<H', raw, off + 118)[0]
    color = struct.unpack_from('<H', raw, off + 120)[0]
    beard = raw[off + 125]
    card_type = struct.unpack_from('<H', raw, off + 186)[0]
    card_year = struct.unpack_from('<H', raw, off + 174)[0]
    countries = countries or {}
    values = {
        'first': read_name(raw, off, 32), 'last': read_name(raw, off + 32, 48), 'nickname': read_name(raw, off + 80, 32),
        'avatar': '',
        'country': f'{country} - {countries[country]}' if country in countries else str(country),
        'height': str(struct.unpack_from('<H', raw, off + 142)[0]),
        'foot': f'{foot} - {FOOT_LABEL[foot]}' if foot in FOOT_LABEL else str(foot),
        'position': f'{position} - {POSITIONS[position][0]}' if position in POSITIONS else str(position),
        'socks': f'{socks} - {SOCKS[socks]}', 'body': f'{body} - {BODY_TYPES[body]}',
        'face': f'{face} - Mẫu {face}', 'hair': f'{hair} - Kiểu {hair}',
        'hair_color': f'{color} - {HAIR_COLORS[color] if color < len(HAIR_COLORS) else "Mã hiện tại"}',
        'beard': f'{beard} - {BEARD_STYLES[beard] if beard < len(BEARD_STYLES) else "Mã hiện tại"}',
        'card_type': f'{card_type} - {CARD_TYPES.get(card_type, "Kiểu hiện tại (chỉ giữ nguyên)")}',
        'card_year': str(card_year) if card_year else '',
        'base': [str(v) for v in item['profile']['PSt']],
        'current': [str(v) for v in card['PSt']],
        'boost': [str(v) for v in card['FSt']],
    }
    return values


def list_players(raw, offsets, catalog, profile, query='', owned_only=False, team_names=None, national_ids=()):
    """Tìm cầu thủ theo tên/ID/CLB → danh sách (pid, nhãn) sắp theo tên."""
    term = search_text(query or '')
    owned = set(profile['Prf']['DrT']['Man']['LU'])
    team_names = team_names or {}
    national = set(national_ids)
    rows = []
    for key, item in catalog['players'].items():
        pid = int(key)
        if pid not in offsets or (owned_only and pid not in owned):
            continue
        name = player_name(raw, offsets, pid)
        teams = [team_names.get(str(t), f'Đội ID {t}') for t in item.get('native_teams', []) if t not in national]
        team = ', '.join(teams) if teams else 'Chưa xác định CLB'
        if term and term not in search_text(name) and term not in str(pid) and term not in search_text(team):
            continue
        rows.append((search_text(name), pid, f'{name}  ·  {team}  ·  {pid}'))
    rows.sort()
    return [(pid, label) for _, pid, label in rows]
