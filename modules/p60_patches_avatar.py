"""p60 · Bản vá game (DEX/ARM64/config), gói ảnh cầu thủ, tên bình luận, tên đội.

Gộp avatar_pack, commentary, owned_players_patch, stamina_patch, difficulty_patch,
career_difficulty_patch, roster_sync_patch, team_names. Mọi hàm nhận/trả bytes hoặc dict,
KHÔNG đọc đường dẫn cứng; zstd dùng modules.p10_zstd (không còn libzstd.dll).
Các bản vá khóa theo SHA-256/byte của đúng bản debug đã kiểm tra và từ chối bản khác.
"""
import copy
import hashlib
import json
import os
import struct
import zlib
from io import BytesIO

# Payload DEX đồng bộ đội hình: assets/patches/classes5.dex (tính theo thư mục dự án).
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _asset(*parts):
    """Tài nguyên tĩnh: assets/ (mặc định) -> FLET_ASSETS_DIR -> data/ (cũ)."""
    for base in (os.path.join(_ROOT, 'assets'), os.environ.get('FLET_ASSETS_DIR'), os.path.join(_ROOT, 'data')):
        if base and os.path.exists(os.path.join(base, *parts)):
            return os.path.join(base, *parts)
    return os.path.join(_ROOT, 'assets', *parts)


DEX_PAYLOAD = _asset('patches', 'classes5.dex')


def zstd(data, decompress=False, expected=0, level=3):
    """Cầu nối tới p10_zstd (thay libzstd.dll)."""
    from modules import p10_zstd as z
    try:
        if decompress:
            out = (getattr(z, 'zstd_decompress', None) or z.zstd_decompress_pure)(data, expected)
        else:
            fn = getattr(z, 'zstd_compress', None) or z.zstd_compress_pure
            try:
                out = fn(data, level)
            except TypeError:
                out = fn(data)
    except ValueError:
        raise
    except Exception as e:
        raise ValueError('Không giải mã hoặc nén được chỉ mục ảnh game.') from e
    if decompress and len(out) != expected:
        raise ValueError('Không giải mã hoặc nén được chỉ mục ảnh game.')
    return bytes(out)


# ── gói ảnh (.pak) ────────────────────────────────────────────────────────

PAK_MAGIC = 0x58504b01


def image_slots(blob, ids, nested=False):
    base = 104 if nested else 0
    magic, directories, count, string_size = struct.unpack_from('<4I', blob, base)
    if magic != PAK_MAGIC or directories != 1:
        raise ValueError('Định dạng gói ảnh không được hỗ trợ.')
    index = base + 36
    strings = index + count * 24
    if strings + string_size > len(blob):
        raise ValueError('Gói ảnh bị thiếu dữ liệu.')
    rows = [struct.unpack_from('<6I', blob, index + 24 * i) for i in range(count)]
    result = {}
    for i, row in enumerate(rows):
        name_offset, size, offset, flag, _, _ = row
        end = blob.find(b'\0', strings + name_offset, strings + string_size)
        if end < 0:
            raise ValueError('Tên ảnh trong gói không hợp lệ.')
        name = blob[strings + name_offset:end].decode('ascii')
        if not name.endswith('.webp') or not name[:-5].isdigit() or int(name[:-5]) not in ids:
            continue
        next_offset = rows[i + 1][2] if i + 1 < count else len(blob) - base
        capacity = next_offset - offset
        if flag or capacity < size or base + offset + capacity > len(blob):
            raise ValueError('Vùng ảnh trong gói không hợp lệ.')
        result[int(name[:-5])] = (index + 24 * i, base + offset, capacity)
    return result


def replace_existing(blob, images, nested=False, require_all=True):
    slots = image_slots(blob, set(images), nested)
    if require_all and set(slots) != set(images):
        raise ValueError('Cầu thủ chưa có ảnh WebP trong gói lớn; chưa thể tạo ảnh mới an toàn.')
    result = bytearray(blob)
    for pid, (record, start, capacity) in slots.items():
        data = images[pid]
        if len(data) > capacity:
            raise ValueError('Ảnh mới không vừa vùng ảnh hiện có.')
        struct.pack_into('<I', result, record + 4, len(data))
        result[start:start + capacity] = data + bytes(capacity - len(data))
    return bytes(result)


def patch_pack(blob, images, nested=False, level=3):
    base = 104 if nested else 0
    magic, directories, count, string_size = struct.unpack_from('<4I', blob, base)
    if magic != PAK_MAGIC or directories != 1:
        raise ValueError('Định dạng gói ảnh không được hỗ trợ.')
    directory = struct.unpack_from('<5I', blob, base + 16)
    if directory != (0, count, 0, 0, 0):
        raise ValueError('Chỉ mục thư mục ảnh không được hỗ trợ.')
    index = base + 36
    strings = index + count * 24
    if strings + string_size > len(blob):
        raise ValueError('Gói ảnh bị thiếu dữ liệu.')
    records = []
    for i in range(count):
        record = list(struct.unpack_from('<6I', blob, index + 24 * i))
        end = blob.find(b'\0', strings + record[0], strings + string_size)
        if end < 0:
            raise ValueError('Tên ảnh trong gói không hợp lệ.')
        name = blob[strings + record[0]:end].decode('ascii')
        length = record[5] if record[3] else record[1]
        start = base + record[2]
        if start < strings + string_size or start + length > len(blob):
            raise ValueError('Vị trí ảnh trong gói không hợp lệ.')
        records.append((name, record, blob[start:start + length]))
    replaced = {str(pid) for pid in images}
    records = [(name, r, data) for name, r, data in records if name not in {f'{pid}.{ext}' for pid in replaced for ext in ('webp', 'png')}]
    if nested:
        for i, (name, r, data) in enumerate(records):
            if name == 'playerphotos.json':
                if r[3] != 2:
                    raise ValueError('Định dạng danh sách ảnh không được hỗ trợ.')
                manifest = json.loads(zstd(data, True, r[1]))
                textures = manifest['TexSet Info']['Textures']
                textures[:] = sorted(set(textures) | replaced)
                raw = json.dumps(manifest, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
                data = zstd(raw, level=level)
                r[1], r[5] = len(raw), len(data)
                records[i] = (name, r, data)
                break
        else:
            raise ValueError('Gói ảnh thiếu danh sách ảnh.')
    for pid, data in images.items():
        records.append((f'{pid}.webp', [0, len(data), 0, 0, 0, 0], data))
    records.sort(key=lambda item: item[0])
    names = bytearray()
    for name, record, _ in records:
        record[0] = len(names)
        names.extend(name.encode('ascii') + b'\0')
    names.extend(b'\0' * (-len(names) % 4))
    offset = 36 + 24 * len(records) + len(names)
    content = bytearray()
    for _, record, data in records:
        record[2] = offset + len(content)
        content.extend(data)
        content.extend(b'\0' * (-len(content) % 4))
    result = bytearray(struct.pack('<4I5I', PAK_MAGIC, 1, len(records), len(names), 0, len(records), 0, 0, 0))
    for _, record, _ in records:
        result.extend(struct.pack('<6I', *record))
    result.extend(names)
    result.extend(content)
    if not nested:
        return bytes(result)
    prefix = bytearray(blob[:base])
    if struct.unpack_from('<4I', prefix) != (PAK_MAGIC, 2, 1, 24):
        raise ValueError('Gói ảnh ngoài không được hỗ trợ.')
    struct.pack_into('<I', prefix, 60, len(result))
    return bytes(prefix + result)


# ── ảnh đại diện ──────────────────────────────────────────────────────────

def prepare_avatar(path, max_bytes=None):
    from PIL import Image, ImageOps
    with Image.open(path) as image:
        if image.width * image.height > 40_000_000:
            raise ValueError('Ảnh đại diện quá lớn.')
        image = ImageOps.fit(ImageOps.exif_transpose(image).convert('RGBA'), (256, 256), Image.Resampling.LANCZOS)
        for quality in (90, 80, 70, 60, 50, 40, 30, 20, 10, 0):
            output = BytesIO()
            image.save(output, format='WEBP', quality=quality)
            data = output.getvalue()
            if max_bytes is None or len(data) <= max_bytes:
                return data
        raise ValueError('Ảnh quá phức tạp để vừa vùng ảnh cũ. Hãy chọn ảnh đơn giản hơn hoặc ít trong suốt hơn.')


def photo_override_plan(config, pids, available):
    updated = copy.deepcopy(config)
    settings = updated['Common']['PlayerPhotos']
    if not settings.get('Enabled'):
        raise ValueError('Ảnh cầu thủ đang bị tắt trong cấu hình game.')
    overrides = settings.setdefault('PhotoOverrides', [])
    if not isinstance(overrides, list):
        raise ValueError('Danh sách ảnh thay thế không hợp lệ.')
    seen = set()
    for item in overrides:
        if not isinstance(item, dict) or type(item.get('ID')) is not int or type(item.get('Version')) is not int or item['ID'] in seen:
            raise ValueError('Danh sách ảnh thay thế bị lỗi hoặc trùng ID.')
        seen.add(item['ID'])
    paths = {}
    for pid in sorted(pids):
        if type(pid) is not int or not 0 <= pid < 65535 or pid in settings.get('DisabledPlayers', []):
            raise ValueError('Cầu thủ không hỗ trợ ảnh thay thế.')
        existing = next((item for item in overrides if item['ID'] == pid), None)
        version = max(1, existing['Version'] + 1 if existing else 1)
        for _ in range(100):
            if version > 2147483647:
                break
            path = f'files/{pid}_{version}.webp'
            if available(path):
                break
            version += 1
        else:
            raise ValueError('Không tìm được đường dẫn ảnh trống.')
        if version > 2147483647:
            raise ValueError('Phiên bản ảnh vượt giới hạn game.')
        if existing:
            existing['Version'] = version
        else:
            overrides.append({'ID': pid, 'Version': version})
        paths[pid] = path
    return updated, paths


# ── tên đội (text.pak) ────────────────────────────────────────────────────

def _text_read(text_pak):
    data = bytearray(text_pak)
    if len(data) < 16:
        raise ValueError('Gói ngôn ngữ không hợp lệ.')
    magic, dirs, count, strings_size = struct.unpack_from('<4I', data)
    index = 16 + dirs * 20
    strings = index + count * 24
    if magic != 0x58504b01 or strings + strings_size > len(data):
        raise ValueError('Gói ngôn ngữ không được hỗ trợ.')
    matches = []
    for i in range(count):
        pos = index + 24 * i
        row = struct.unpack_from('<6I', data, pos)
        start = strings + row[0]
        end = data.find(b'\0', start, strings + strings_size)
        if start >= strings + strings_size or end < 0:
            raise ValueError('Chỉ mục gói ngôn ngữ không hợp lệ.')
        if data[start:end] == b'dlsteamnames.xlc':
            matches.append((pos, row))
    if len(matches) != 1:
        raise ValueError('Không tìm thấy bảng tên đội duy nhất.')
    pos, (_, size, offset, flag, _, compressed_size) = matches[0]
    if flag != 2 or offset + compressed_size > len(data):
        raise ValueError('Bảng tên đội không được hỗ trợ.')
    raw = zstd(bytes(data[offset:offset + compressed_size]), True, size)
    if len(raw) < 152 or raw[:4] != b'FTTL' or struct.unpack_from('<I', raw, 12)[0] != 16 or struct.unpack_from('<I', raw, 20)[0] != len(raw):
        raise ValueError('Định dạng bảng tên đội không được hỗ trợ.')
    number = struct.unpack_from('<I', raw, 16)[0]
    start = 152 + struct.unpack_from('<I', raw, 24)[0]
    if start > len(raw) or (start - 152) % 2:
        raise ValueError('Bảng mã tên đội bị lỗi.')
    keys = raw[152:start].decode('utf-16le').split('\0')
    if len(keys) != number + 1 or keys[-1]:
        raise ValueError('Danh sách mã tên đội bị lỗi.')
    return data, pos, raw, keys, start, offset, compressed_size


def team_abbreviations(text_pak):
    _, _, raw, keys, start, _, _ = _text_read(text_pak)
    length = struct.unpack_from('<I', raw, 32)[0]
    values = raw[start:start + length].decode('utf-16le').split('\0')
    if length % 2 or start + length > len(raw) or len(values) != len(keys) or values[-1]:
        raise ValueError('Danh sách tên đội bị lỗi.')
    return {key.removeprefix('TXT_TEAMNAMEABBR_'): value for key, value in zip(keys, values)
            if key.startswith('TXT_TEAMNAMEABBR_')}


def rename_team_text(text_pak, team_id, name, abbreviated=False):
    if not isinstance(name, str) or not name.strip() or '\0' in name or len(name.encode('utf-16le')) > 80:
        raise ValueError('Tên đội phải có nội dung và tối đa 40 đơn vị UTF-16.')
    data, pos, raw, keys, start, offset, compressed_size = _text_read(text_pak)
    key = f'TXT_TEAMNAME{"ABBR" if abbreviated else "LONG"}_{team_id}'
    if keys.count(key) != 1:
        raise ValueError('Đội này không có tên chỉnh được trong game.')
    target = keys.index(key)
    result = bytearray(raw[:start]); cursor = start
    for i in range(15):
        size_at = 32 + 8 * i
        length = struct.unpack_from('<I', raw, size_at)[0]
        if length % 2 or cursor + length > len(raw):
            raise ValueError('Dữ liệu ngôn ngữ bị lỗi.')
        values = raw[cursor:cursor + length].decode('utf-16le').split('\0')
        if len(values) != len(keys) or values[-1]:
            raise ValueError('Danh sách tên đội bị lỗi.')
        values[target] = name.strip()
        block = '\0'.join(values).encode('utf-16le')
        struct.pack_into('<I', result, size_at, len(block))
        result.extend(block); cursor += length
    if cursor != len(raw):
        raise ValueError('Dữ liệu ngôn ngữ còn thừa.')
    struct.pack_into('<I', result, 20, len(result))
    packed = zstd(bytes(result), level=15)
    # Keep following assets aligned when the translated table grows.
    stored = packed + bytes((compressed_size - len(packed)) % 4)
    delta = len(stored) - compressed_size
    index = 16 + struct.unpack_from('<I', data, 4)[0] * 20
    for i in range(struct.unpack_from('<I', data, 8)[0]):
        at = index + 24 * i + 8
        other_offset = struct.unpack_from('<I', data, at)[0]
        if other_offset > offset:
            struct.pack_into('<I', data, at, other_offset + delta)
    data[offset:offset + compressed_size] = stored
    struct.pack_into('<I', data, pos + 4, len(result))
    struct.pack_into('<I', data, pos + 20, len(packed))
    return bytes(data)


# ── cầu thủ sở hữu không bị đối thủ dùng (ARM64) ──────────────────────────

OWN_START, OWN_END = 0x318B34, 0x319304
OWN_HOOK = 0x318BC8
OWN_ORIGINAL = bytes.fromhex('011e0054')
OWN_UPDATED = bytes.fromhex('1f2003d5')
OWN_CAVE = 0x598500
OWN_REFILL_HOOK = 0x318F10
OWN_REFILL_ORIGINAL = bytes.fromhex('d37e4093')
OWN_REFILL_BRANCH = bytes.fromhex('7cfd0914')
OWN_CODE = bytes.fromhex('80420d91812a8052c002219b04ec40b905f840b906f440b9892a6cf9eaa30c91eb174bf9020080d2100080925f0009ebe203005483420d91430c019b67f840b9270300377f0000ebe002005467ec40b9640000348702003402000014470200356d0040b90c0080d29f010beb020100548e0980d28e290e9bcf014079bf010f6b200100548c050091f8ffff17ff00046b600100541f0600b161000054f00302aaf10303aa42040091e1ffff171f0600b160030054e20310aae30311aa6d0040b9080040b98c120591ae0080528f0140b9ff01086b410000548d0100b98c110091ce05007141ffff540c0080d26e686cb80e682cb88c1100919f5105f183ffff5404ec00b905f800b906f400b9f30302aaf603022a882a6cf93f02f617d37e4093882a6cf93c02f617')
OWN_NATIONAL_HOOK = 0x318B54
OWN_NATIONAL_ORIGINAL = bytes.fromhex('803d0037')
OWN_FUNCTION_SHA256 = '2a45bea3af77903a7f0addf552ee3acd5d8cf5e7e5584bdddb0f74901702fbb7'


def owned_patch_library(data):
    if (len(data) < OWN_CAVE + len(OWN_CODE) or data[:7] != b'\x7fELF\x02\x01\x01'
            or data[18:20] != b'\xb7\x00' or data[OWN_HOOK:OWN_HOOK+4] not in (OWN_ORIGINAL, OWN_UPDATED)
            or data[OWN_NATIONAL_HOOK:OWN_NATIONAL_HOOK+4] not in (OWN_NATIONAL_ORIGINAL, OWN_UPDATED)):
        raise ValueError('Thư viện ARM64 không khớp bản sửa cầu thủ trùng đội.')
    if data[OWN_REFILL_HOOK:OWN_REFILL_HOOK+4] not in (OWN_REFILL_ORIGINAL, OWN_REFILL_BRANCH) or data[OWN_CAVE:OWN_CAVE+len(OWN_CODE)] not in (bytes(len(OWN_CODE)), OWN_CODE):
        raise ValueError('Vùng mã thay cầu thủ không khớp phiên bản đã kiểm tra.')
    function = bytearray(data[OWN_START:OWN_END])
    function[OWN_HOOK-OWN_START:OWN_HOOK-OWN_START+4] = OWN_ORIGINAL
    function[OWN_NATIONAL_HOOK-OWN_START:OWN_NATIONAL_HOOK-OWN_START+4] = OWN_NATIONAL_ORIGINAL
    function[OWN_REFILL_HOOK-OWN_START:OWN_REFILL_HOOK-OWN_START+4] = OWN_REFILL_ORIGINAL
    if hashlib.sha256(function).hexdigest() != OWN_FUNCTION_SHA256:
        raise ValueError('Hàm tạo đội đối thủ khác phiên bản đã kiểm tra.')
    # The adapter sets ScT=0 for every owned card. Native code previously only
    # removed that player when the opponent's team ID matched ScT (Arsenal=0).
    # Search by owned PID in every team and promote an unowned reserve into its slot.
    result = bytearray(data)
    result[OWN_HOOK:OWN_HOOK+4] = OWN_UPDATED
    # National teams also play against the user; include them in the same filter.
    result[OWN_NATIONAL_HOOK:OWN_NATIONAL_HOOK+4] = OWN_UPDATED
    result[OWN_REFILL_HOOK:OWN_REFILL_HOOK+4] = OWN_REFILL_BRANCH
    result[OWN_CAVE:OWN_CAVE+len(OWN_CODE)] = OWN_CODE
    return bytes(result)


def owned_original_library(data):
    """Normalize this checked patch for the commentary module's full-library hash."""
    if (data[OWN_HOOK:OWN_HOOK+4] == OWN_ORIGINAL and data[OWN_NATIONAL_HOOK:OWN_NATIONAL_HOOK+4] == OWN_NATIONAL_ORIGINAL
            and data[OWN_REFILL_HOOK:OWN_REFILL_HOOK+4] == OWN_REFILL_ORIGINAL
            and data[OWN_CAVE:OWN_CAVE+len(OWN_CODE)] == bytes(len(OWN_CODE))):
        return data
    owned_patch_library(data)
    result=bytearray(data)
    result[OWN_HOOK:OWN_HOOK+4]=OWN_ORIGINAL
    result[OWN_NATIONAL_HOOK:OWN_NATIONAL_HOOK+4]=OWN_NATIONAL_ORIGINAL
    result[OWN_REFILL_HOOK:OWN_REFILL_HOOK+4]=OWN_REFILL_ORIGINAL
    result[OWN_CAVE:OWN_CAVE+len(OWN_CODE)]=bytes(len(OWN_CODE))
    return bytes(result)


# ── tên bình luận (ARM64) ─────────────────────────────────────────────────

COMMENTARY_LIBRARY = 'lib/arm64-v8a/libDLS25.so'
COM_BASE_HASH = 'baf106e53d988764be79dcd2b475508521634e337c9d72b8efc5bf82b5463aaf'
COM_HOOK, COM_CAVE = 0x72ef6c, 0x6070a4
COM_ORIGINAL = bytes.fromhex('f50300aa')
COM_BRANCH = bytes.fromhex('4e60fb17')
COM_CODE = bytes.fromhex('ec031b2aed031c2a88010010094540b8090100342a3d00532b7d10539f010a6b7b019b1abf010a6b7c019c1af8ffff17f50300aaa69f0414')
COM_TABLE = COM_CAVE + len(COM_CODE)
COM_CAPACITY = 512
COMMENTARY_DEFAULT = 'Mặc định của game'


def commentary_verify(data):
    patched = data[COM_HOOK:COM_HOOK + 4] == COM_BRANCH and data[COM_CAVE:COM_TABLE] == COM_CODE
    clean = bytearray(owned_original_library(data))
    if patched:
        clean[COM_HOOK:COM_HOOK + 4] = COM_ORIGINAL
        clean[COM_CAVE:COM_TABLE + COM_CAPACITY * 4] = bytes(len(COM_CODE) + COM_CAPACITY * 4)
    if hashlib.sha256(clean).hexdigest() != COM_BASE_HASH:
        raise ValueError('Thư viện game không khớp phiên bản hỗ trợ tên bình luận.')
    return patched


def commentary_aliases(data):
    if not commentary_verify(data):
        return {}
    result = {}
    for offset in range(COM_TABLE, COM_TABLE + COM_CAPACITY * 4, 4):
        pid, source = struct.unpack_from('<HH', data, offset)
        if pid == source == 0:
            return result
        if pid in result:
            raise ValueError('Dữ liệu tên bình luận bị trùng.')
        result[pid] = source
    raise ValueError('Bảng tên bình luận không có điểm kết thúc.')


def commentary_voices(data):
    commentary_verify(data)
    first, end = struct.unpack_from('<QQ', data, 0xf1b330 - 0x1000)
    if (first, end) != (0xe7c250, 0xe8b250):
        raise ValueError('Bảng giọng bình luận không khớp.')
    names = {}
    for offset in range(first - 0x1000, end - 0x1000, 16):
        _, pid = struct.unpack_from('<HH', data, offset)
        ptr = struct.unpack_from('<Q', data, offset + 8)[0]
        if pid == 65535 or not 0xbac550 <= ptr < 0xd44c10:
            continue
        finish = data.find(b'\0', ptr, min(ptr + 100, len(data)))
        if finish < 0:
            raise ValueError('Tên bình luận không hợp lệ.')
        name = data[ptr:finish].decode('ascii')
        if name:
            names.setdefault(name, pid)
    return dict(sorted(names.items()))


def commentary_patch_library(data, mappings):
    commentary_verify(data)
    if len(mappings) >= COM_CAPACITY:
        raise ValueError('Quá nhiều cầu thủ chọn tên bình luận.')
    result = bytearray(data)
    result[COM_HOOK:COM_HOOK + 4] = COM_BRANCH
    result[COM_CAVE:COM_TABLE] = COM_CODE
    result[COM_TABLE:COM_TABLE + COM_CAPACITY * 4] = bytes(COM_CAPACITY * 4)
    for i, (pid, source) in enumerate(sorted(mappings.items())):
        if not 0 <= pid < 65535 or not 0 <= source < 65535 or pid == source == 0:
            raise ValueError('ID cầu thủ hoặc giọng bình luận không hợp lệ.')
        struct.pack_into('<HH', result, COM_TABLE + i * 4, pid, source)
    return bytes(result)


# ── độ khó Career (ARM64) ─────────────────────────────────────────────────

CAR_EXPECTED_SHA256 = '92e1edeb3993d0bcff7c67355df8cf15535f5dd2af9cbe1fdab375f3de21d24f'
CAR_HOOK = 0x55EB80
CAR_CAVE = 0x598454
CAR_ORIGINAL = bytes.fromhex('08428152')
CAR_BRANCH = bytes.fromhex('35e60014')
CAR_CODE = bytes.fromhex(
    'e8490090081d47f9080d40b9080500511f05007128010054'
    '084083526800a0728802088b09068052a822099b08014039'
    '48000034813e805208428152bd19ff17'
)


def career_patch_library(data):
    if data[CAR_HOOK:CAR_HOOK + 4] == CAR_BRANCH and data[CAR_CAVE:CAR_CAVE + len(CAR_CODE)] == CAR_CODE:
        return data
    if (hashlib.sha256(data).hexdigest() != CAR_EXPECTED_SHA256
            or data[CAR_HOOK:CAR_HOOK + 4] != CAR_ORIGINAL
            or data[CAR_CAVE:CAR_CAVE + len(CAR_CODE)] != bytes(len(CAR_CODE))):
        raise ValueError('Thư viện ARM64 không khớp phiên bản đã kiểm tra.')
    result = bytearray(data)
    result[CAR_HOOK:CAR_HOOK + 4] = CAR_BRANCH
    result[CAR_CAVE:CAR_CAVE + len(CAR_CODE)] = CAR_CODE
    return bytes(result)


# ── hồi thể lực (DEX) ─────────────────────────────────────────────────────

def stamina_patch_dex(data):
    dex = bytearray(data)
    previous = bytes.fromhex('d0ff9f24379f0300019f71206d01e1000c0928ef000000000000000000000000')
    prior_15 = bytes.fromhex('d0fff915379f0300019f71206d01e1000c0928ef000000000000000000000000')
    updated = bytes.fromhex('d0ff4c1d379f0300019f71206d01e1000c0928ef000000000000000000000000')
    if len(dex) > 0x261b8 and dex[0x26176:0x2617c] == bytes.fromhex('14097c920000'):
        if dex[0x26198:0x261b8] not in (previous, prior_15, updated):
            raise ValueError('Phiên bản game không khớp bản vá hồi thể lực.')
        dex[0x26198:0x261b8] = updated
        dex[12:32] = hashlib.sha1(dex[32:]).digest()
        struct.pack_into('<I', dex, 8, zlib.adler32(dex[12:]) & 0xffffffff)
        return bytes(dex)
    changes = {
        0x1917a: ('380f2100', '380f2900'),
        0x19186: ('3a0f1300', '3a0f2300'),
        0x19190: ('369f0e00', '369f1e00'),
        0x19194: ('71206d01e100', '29000c000000'),
        0x1919a: ('0c09', '0000'),
        0x191ac: ('220179001a028f0270207f0221002701220179001a02f80170207f0221002701',
                  'd0ff4c1d379f0300019f71206d01e1000c0928ef000000000000000000000000'),
    }
    if len(dex) < 0x191cc or not dex.startswith(b'dex\n'):
        raise ValueError('Tệp DEX không hợp lệ.')
    for offset, (before, after) in changes.items():
        before, after = bytes.fromhex(before), bytes.fromhex(after)
        if len(before) != len(after):
            raise AssertionError('Bản vá DEX có kích thước không hợp lệ.')
        current = dex[offset:offset + len(before)]
        old_recovery = bytes.fromhex('d0ff9f24379f0300019f71206d01e1000c0928ef000000000000000000000000')
        if current not in (before, after) and not (offset == 0x191ac and current in (old_recovery, prior_15)):
            raise ValueError('Phiên bản game không khớp bản vá hồi thể lực.')
        dex[offset:offset + len(after)] = after
    dex[12:32] = hashlib.sha1(dex[32:]).digest()
    struct.pack_into('<I', dex, 8, zlib.adler32(dex[12:]) & 0xffffffff)
    return bytes(dex)


# ── độ khó (config JSON) ──────────────────────────────────────────────────

def difficulty_patch_config(data):
    config = json.loads(data)
    common = config['Common']
    difficulty = common['ProfileDifficulty']
    ranges = difficulty['LeagueRange']
    if len(ranges) != 8 or any(len(pair) != 2 for pair in ranges):
        raise ValueError('Cấu hình độ khó giải đấu không được hỗ trợ.')
    highest = max(value for pair in ranges for value in pair)
    difficulty['LeagueRange'] = [[highest, highest] for _ in ranges]
    adjustments = difficulty['ModeAdjust']
    if len(adjustments) != 3:
        raise ValueError('Cấu hình chế độ độ khó không được hỗ trợ.')
    difficulty['ModeAdjust'] = [max(adjustments)] * len(adjustments)
    chance = common['ScenarioInfo']['Procedural']['DifficultyChance']
    if set(chance) != {'Easy', 'Medium', 'Hard', 'VeryHard'}:
        raise ValueError('Cấu hình độ khó tình huống không được hỗ trợ.')
    chance.update(Easy=0, Medium=0, Hard=0, VeryHard=100)
    return json.dumps(config, ensure_ascii=False, separators=(',', ':')).encode('utf-8')


# ── đồng bộ đội hình (DEX) ────────────────────────────────────────────────

DEX_ORIGINAL = '1a4bbb2e468e10fa1a3e3de76b3b7dc7499363d5dc2d9c29ad57bf80da309e83'
DEX_LEGACY = '2329d6122d8cae05aa5c32c89dbba233a647321cd116a34ade1743e76bf300d8'
DEX_PATCHED = '43776f8b8361d0293fc428954afd8dfa55908dc56c6e9a3cd946eb589900c5bc'


def roster_patch_dex(data, payload=None):
    payload = payload or DEX_PAYLOAD
    digest = hashlib.sha256(data).hexdigest()
    if digest == DEX_PATCHED:
        return data
    if digest not in (DEX_ORIGINAL, DEX_LEGACY):
        raise ValueError('Mã game khác phiên bản đã kiểm tra đồng bộ đội hình; chưa ghi dữ liệu.')
    try:
        with open(payload, 'rb') as handle:
            patched = handle.read()
    except OSError as error:
        raise ValueError('Không đọc được bản vá đồng bộ đội hình; hãy cài lại ứng dụng.') from error
    if hashlib.sha256(patched).hexdigest() != DEX_PATCHED:
        raise ValueError('Bản vá đồng bộ đội hình bị thiếu hoặc không toàn vẹn; hãy cài lại Editor.')
    return patched
