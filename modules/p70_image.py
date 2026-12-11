"""p70 · Chỉnh ảnh đại diện 256x256 ngay trong app (cắt vuông / phóng to / dịch khung), thuần Pillow."""
import base64
from io import BytesIO

MODES = ('center', 'top', 'fit')
MAX_PIXELS = 40_000_000


def load_working(source, max_side=1024):
    """Mở ảnh (đường dẫn / bytes / file-like), xoay theo EXIF, thu nhỏ về <= max_side để xem trước mượt."""
    from PIL import Image, ImageOps
    if isinstance(source, (bytes, bytearray)):
        source = BytesIO(bytes(source))
    with Image.open(source) as image:
        if image.width * image.height > MAX_PIXELS:
            raise ValueError('Ảnh quá lớn.')
        img = ImageOps.exif_transpose(image).convert('RGBA')
    if max(img.size) > max_side:
        img.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    return img


def fit_square(img, mode='center', zoom=1.0, dx=0.0, dy=0.0, size=256):
    """Ảnh vuông size x size.
    center: cắt vuông ở giữa; top: ưu tiên phần trên (khuôn mặt); fit: giữ nguyên tỉ lệ, phần thừa trong suốt.
    zoom 1-4 thu nhỏ khung cắt; dx, dy trong [-1, 1] dịch khung cắt trong phần ảnh còn lại."""
    from PIL import Image
    if mode not in MODES:
        raise ValueError('Kiểu cắt không hợp lệ.')
    w, h = img.size
    if mode == 'fit':
        scale = size / max(w, h)
        small = img.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.Resampling.LANCZOS)
        out = Image.new('RGBA', (size, size))
        out.alpha_composite(small, ((size - small.width) // 2, (size - small.height) // 2))
        return out
    zoom = min(4.0, max(1.0, float(zoom)))
    dx, dy = min(1.0, max(-1.0, float(dx))), min(1.0, max(-1.0, float(dy)))
    side = min(w, h) / zoom
    max_x, max_y = w - side, h - side
    base_y = 0.0 if mode == 'top' else 0.5
    x0 = min(max_x, max(0.0, max_x * 0.5 + dx * max_x / 2))
    y0 = min(max_y, max(0.0, max_y * base_y + dy * max_y / 2))
    return img.crop((round(x0), round(y0), round(x0 + side), round(y0 + side))).resize((size, size), Image.Resampling.LANCZOS)


def to_png(img):
    out = BytesIO()
    img.save(out, format='PNG')
    return out.getvalue()


def preview_b64(img, size=200):
    from PIL import Image
    return base64.b64encode(to_png(img.resize((size, size), Image.Resampling.BILINEAR))).decode('ascii')
