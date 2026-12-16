"""Create WebP previews in the temporary Pages build. Keep original URLs intact."""
import hashlib
from html import escape
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit

try:
    from PIL import Image, ImageOps
except ImportError:  # Plain Python is still enough for a local content preview.
    Image = None


def layout(slot, width, height):
    """Match the display sizes in site.css. Never enlarge a small source."""
    if slot == 'gallery':
        # The carousel fixes height, so portraits require much less width.
        mobile, desktop = (round(h * width / height) for h in (200, 250))
        widths = (desktop, 2 * mobile, 2 * desktop)
        return widths, f'(max-width: 560px) {mobile}px, {desktop}px', 79
    if slot == 'listing':
        return (150, 200, 300), '(max-width: 560px) 100px, (max-width: 1000px) 120px, 150px', 84
    if slot == 'logo':
        return (128, 216), '(max-width: 560px) 62px, 102px', 91
    limit = min(800, round(650 * width / height))
    return (480, 800, 1200), f'min(calc(100vw - 42px), {limit}px)', 85


class ImagePreviews(HTMLParser):
    def __init__(self, directory, link):
        super().__init__()
        self.directory = directory
        self.link = link
        self.cache = {}

    def variants(self, path, slot):
        key = path, slot
        if key in self.cache:
            return self.cache[key]
        sources = []
        with Image.open(path) as original:
            if getattr(original, 'is_animated', False):
                return None
            photo = ImageOps.exif_transpose(original)
        width, height = photo.size
        widths, sizes, quality = layout(slot, width, height)
        if width > widths[0] and (slot != 'detail' or width > 800):
            for target in sorted({min(width, w) for w in widths}):
                small = photo.resize((target, max(1, round(height * target / width))),
                                     Image.Resampling.LANCZOS)
                data = self.encode(small, quality)
                if len(data) >= path.stat().st_size:
                    continue
                digest = hashlib.sha256(data).hexdigest()[:16]
                url = f'/assets/previews/{digest}-{target}.webp'
                output = self.directory / url.lstrip('/')
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(data)
                sources.append(f'{url} {target}w')
        self.cache[key] = width, height, ', '.join(sources), sizes
        return self.cache[key]

    @staticmethod
    def encode(image, quality):
        from io import BytesIO
        buffer = BytesIO()
        image.save(buffer, 'WEBP', quality=quality)
        return buffer.getvalue()

    def render(self, fragment):
        """Replace only img start tags; resolve_fragment handles relative URLs later."""
        if '<img' not in fragment:
            return fragment
        self.reset()
        self.changes = {}
        self.feed(fragment)
        self.close()
        for before, after in self.changes.items():
            fragment = fragment.replace(before, after)
        return fragment

    def handle_starttag(self, tag, attrs):
        if tag != 'img':
            return
        attrs = dict(attrs)
        src = attrs.get('src', '')
        if not src.startswith('/') or src.startswith('//') or 'srcset' in attrs:
            return
        classes = attrs.get('class', '').split()
        source = ''
        if 'portrait' in classes:
            slot = 'portrait'
        elif 'listing-preview' in classes:
            slot = 'listing'
        elif 'featured-image' in classes:
            slot = 'detail'
        elif src.startswith('/assets/gallery/'):
            slot = 'gallery'
        elif src.startswith('/assets/logos/'):
            slot = 'logo'
        else:
            return

        if slot in ('portrait', 'detail'):
            attrs.pop('loading', None)
            attrs['fetchpriority'] = 'high'
        else:
            attrs['loading'] = 'lazy'
            attrs['decoding'] = 'async'

        path = (self.directory / unquote(urlsplit(self.link(src)).path)).resolve()
        if (Image and slot != 'portrait' and path.is_relative_to(self.directory / 'assets')
                and path.suffix.lower() in ('.jpg', '.jpeg', '.webp', '.png') and path.is_file()):
            info = self.variants(path, slot)
            if info:
                width, height, candidates, sizes = info
                attrs.update(width=width, height=height)
                if candidates:
                    source = f'<source type="image/webp" srcset="{candidates}" sizes="{sizes}">'
        fields = ' '.join(k if v is None else f'{k}="{escape(str(v))}"' for k, v in attrs.items())
        image = f'<img {fields}>'
        if source:
            image = f'<picture class="responsive">{source}{image}</picture>'
        self.changes[self.get_starttag_text()] = image
