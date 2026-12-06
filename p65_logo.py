"""p65 · Thay/đọc logo đội (ETC2 RGBA8 trong fe.pak, texture FTC5 + zstd). Thuần bytes, không đường dẫn cứng.

    new_pak = replace_team_logo(fe_pak_bytes, team_id, image)   # image: bytes | đường dẫn | file-like
    textures = logo_textures(fe_pak_bytes); img = decode_texture(textures[team_id])
Dùng modules.p10_zstd và modules.p30_etc2.{encode,decode}_etc2_rgba; có thể truyền `encoder=` / `decoder=`:
    encoder(rgba_bytes, w, h) -> bytes ETC2 RGBA8     decoder(etc2_bytes, w, h) -> bytes RGBA
"""
import struct
from io import BytesIO

PAK_MAGIC = 0x58504B01
FTC_FMT_ETC2_RGBA8 = 33


def zstd(data, decompress=False, expected=0, level=9):
    from modules import p10_zstd as z
    try:
        return z.zstd_decompress(data, expected) if decompress else z.zstd_compress(data, level)
    except ValueError:
        raise
    except Exception as e:
        raise ValueError('Không nén/giải nén được texture logo.') from e


def _enc():
    from modules.p30_etc2 import encode_etc2_rgba
    return encode_etc2_rgba


def _dec():
    from modules.p30_etc2 import decode_etc2_rgba
    return decode_etc2_rgba


def _entries(data):
    if len(data) < 16:
        raise ValueError('Gói logo không hợp lệ.')
    magic, dirs, count, string_size = struct.unpack_from('<4I', data)
    index = 16 + 20 * dirs
    strings = index + 24 * count
    if magic != PAK_MAGIC or strings + string_size > len(data):
        raise ValueError('Gói logo không được hỗ trợ.')
    entries = {}
    for i in range(count):
        pos = index + 24 * i
        row = struct.unpack_from('<6I', data, pos)
        start = strings + row[0]
        end = bytes(data).find(b'\0', start, strings + string_size)
        if start >= strings + string_size or end < 0:
            raise ValueError('Chỉ mục logo không hợp lệ.')
        entries.setdefault(bytes(data[start:end]).decode('ascii'), []).append((pos, row))
    return entries, strings + string_size


def _open_image(image):
    from PIL import Image
    if isinstance(image, (bytes, bytearray, memoryview)):
        image = BytesIO(bytes(image))
    return Image.open(image)


def prepare_image(image):
    """Ảnh bất kỳ → RGBA 256×256, giữ tỉ lệ, canh giữa, trong suốt phần thừa."""
    from PIL import Image, ImageOps
    with _open_image(image) as source:
        if source.width * source.height > 40_000_000:
            raise ValueError('Ảnh logo quá lớn.')
        img = ImageOps.contain(ImageOps.exif_transpose(source).convert('RGBA'), (256, 256), Image.Resampling.LANCZOS)
        square = Image.new('RGBA', (256, 256))
        square.alpha_composite(img, ((256 - img.width) // 2, (256 - img.height) // 2))
    return square


def replace_team_logo(fe_pak, team_id, image, encoder=None, level=9):
    from PIL import Image
    encoder = encoder or _enc()
    square = prepare_image(image)
    data = bytearray(fe_pak)
    entries, data_start = _entries(data)
    for suffix, width in (('.ftc', 256), ('_thumb.ftc', 64)):
        found = entries.get('t%d%s' % (team_id, suffix), [])
        if len(found) != 1:
            raise ValueError('Đội chưa có đủ logo gốc để thay thế.')
        pos, (_, size, offset, flag, _, _) = found[0]
        if flag or offset < data_start or offset + size > len(data) or size < 20:
            raise ValueError('Định dạng logo không được hỗ trợ.')
        old = bytes(data[offset:offset + size])
        magic, uncompressed, compressed, w, h, fmt, mips = struct.unpack_from('<4sIIHHHH', old)
        if (magic != b'FTC5' or w != width or h != width or fmt != FTC_FMT_ETC2_RGBA8
                or mips != width.bit_length() or 20 + compressed >= len(old)):
            raise ValueError('Định dạng texture logo không được hỗ trợ.')
        base = square.resize((width, width), Image.Resampling.LANCZOS)
        levels = []
        for i in range(mips):
            side = max(1, width >> i)
            lv = base.resize((side, side), Image.Resampling.LANCZOS)
            if side < 4:
                lv = lv.resize((4, 4), Image.Resampling.NEAREST)
            levels.append(bytes(encoder(lv.tobytes(), lv.width, lv.height)))
        raw = b''.join(levels)
        if len(raw) != uncompressed:
            raise ValueError('Kích thước texture logo không hợp lệ.')
        packed = zstd(raw, False, 0, level)
        # Phần đuôi (texture dự phòng) giữ nguyên bản gốc.
        result = struct.pack('<4sIIHHHH', magic, len(raw), len(packed), w, h, fmt, mips) + packed + old[20 + compressed:]
        if len(result) > size:  # PAK dùng offset tuyệt đối: dời xuống cuối, không đè mục lân cận
            data.extend(bytes(-len(data) % 4))
            offset = len(data)
            data.extend(result)
            struct.pack_into('<I', data, pos + 8, offset)
        else:
            data[offset:offset + size] = result + bytes(size - len(result))
        struct.pack_into('<I', data, pos + 4, len(result))
    return bytes(data)


def logo_textures(fe_pak):
    result = {}
    entries, data_start = _entries(fe_pak)
    for name, found in entries.items():
        if not name.startswith('t') or not name.endswith('.ftc') or not name[1:-4].isdigit():
            continue
        if len(found) != 1:
            raise ValueError('Logo đội bị trùng trong dữ liệu.')
        _, (_, size, offset, flag, _, _) = found[0]
        if flag or offset < data_start or offset + size > len(fe_pak):
            raise ValueError('Dữ liệu logo không hợp lệ.')
        result[int(name[1:-4])] = bytes(fe_pak[offset:offset + size])
    return result


def decode_texture(texture, decoder=None):
    """Texture FTC5 256×256 → PIL RGBA (mức mip đầu)."""
    from PIL import Image
    decoder = decoder or _dec()
    if len(texture) < 20:
        raise ValueError('Ảnh logo bị thiếu dữ liệu.')
    magic, size, packed, w, h, fmt, mips = struct.unpack_from('<4sIIHHHH', texture)
    if magic != b'FTC5' or (w, h, fmt, mips, size) != (256, 256, 33, 9, 87408) or packed == 0 or 20 + packed > len(texture):
        raise ValueError('Không thể xem định dạng logo này.')
    raw = zstd(texture[20:20 + packed], True, size)
    return Image.frombytes('RGBA', (w, h), bytes(decoder(raw[:w * h], w, h)))
