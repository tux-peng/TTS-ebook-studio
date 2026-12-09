"""Import local ebooks and write Audiobook Maker compatible ABM archives."""
import io
import json
import posixpath
import re
import shutil
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree as ET

MAX_INPUT = 64 * 1024 * 1024
MAX_EXPANDED = 128 * 1024 * 1024
HEADING = re.compile(r'^\s*(?:chapter\s+(?:\d+|[ivxlcdm]+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty)(?:\b[^\n]*)?|(?:prologue|epilogue|introduction|foreword|afterword)(?:\s*[:.\-–—].*)?)\s*$', re.I)


@dataclass
class Chapter:
    title: str
    text: str


@dataclass
class Book:
    title: str
    author: str = ''
    language: str = 'en'
    original_filename: str = ''
    chapters: list = field(default_factory=list)
    cover: bytes = b''


def clean_text(text):
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    return re.sub(r'\n[ \t]*\n(?:[ \t]*\n)*', '\n\n', text).strip()


def split_chapters(text):
    """Keep headings in narration and preserve text before the first heading."""
    chapters, lines, title = [], [], None
    for line in clean_text(text).split('\n'):
        if len(line.strip()) <= 150 and HEADING.fullmatch(line):
            body = clean_text('\n'.join(lines))
            if body:
                chapters.append(Chapter(title or 'Introduction', body))
            title, lines = line.strip(), []
        lines.append(line)
    body = clean_text('\n'.join(lines))
    if body:
        chapters.append(Chapter(title or 'Chapter 1', body))
    return chapters


class EbookHTML(HTMLParser):
    BLOCKS = {'p', 'div', 'section', 'article', 'blockquote', 'li', 'tr', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'pre', 'hr'}
    SKIP = {'head', 'script', 'style', 'svg', 'math'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.heading_parts = [], []
        self.hidden = []
        self.in_heading = False
        self.heading = ''

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.hidden.append(tag)
        if self.hidden:
            return
        if tag in self.BLOCKS:
            self.parts.append('\n\n')
        elif tag == 'br':
            self.parts.append('\n')
        if tag in {'h1', 'h2', 'h3'} and not self.heading:
            self.in_heading = True
            self.heading_parts = []

    def handle_endtag(self, tag):
        if self.hidden:
            if tag == self.hidden[-1]:
                self.hidden.pop()
            return
        if tag in self.BLOCKS:
            self.parts.append('\n\n')
        if self.in_heading and tag in {'h1', 'h2', 'h3'}:
            self.heading = ''.join(self.heading_parts).strip()
            self.in_heading = False

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_data(self, data):
        if not self.hidden:
            data = re.sub(r'\s+', ' ', data)
            self.parts.append(data)
            if self.in_heading:
                self.heading_parts.append(data)

    def text(self):
        return clean_text(re.sub(r' *\n *', '\n', ''.join(self.parts)))


def local_name(tag):
    return tag.rsplit('}', 1)[-1]


def resolve_member(base, href):
    parsed = urlsplit(href)
    path = unquote(parsed.path)
    if parsed.scheme or parsed.netloc or path.startswith('/') or '\\' in path:
        raise ValueError(f'Unsupported EPUB resource path: {href}')
    member = posixpath.normpath(posixpath.join(posixpath.dirname(base), path))
    if member == '..' or member.startswith('../'):
        raise ValueError(f'EPUB resource escapes archive: {href}')
    return member


def import_epub(path):
    with zipfile.ZipFile(path) as z:
        infos = z.infolist()
        if len(infos) > 10000 or sum(i.file_size for i in infos) > MAX_EXPANDED:
            raise ValueError('EPUB exceeds expanded size or member count limit')
        if len({i.filename for i in infos}) != len(infos):
            raise ValueError('EPUB contains duplicate archive member names')
        container = ET.fromstring(z.read('META-INF/container.xml'))
        rootfile = next((e.get('full-path') for e in container.iter() if local_name(e.tag) == 'rootfile'), None)
        if not rootfile:
            raise ValueError('EPUB has no package document')
        root = ET.fromstring(z.read(rootfile))
        metadata = next((e for e in root if local_name(e.tag) == 'metadata'), None)
        def values(name):
            return [e.text.strip() for e in metadata if local_name(e.tag) == name and e.text and e.text.strip()] if metadata is not None else []
        book = Book((values('title') or [path.stem])[0], ', '.join(values('creator')),
                    (values('language') or ['en'])[0], path.name)
        manifest = next(e for e in root if local_name(e.tag) == 'manifest')
        items = {e.get('id'): e.attrib for e in manifest if local_name(e.tag) == 'item'}
        spine = next(e for e in root if local_name(e.tag) == 'spine')
        for entry in spine:
            if local_name(entry.tag) != 'itemref':
                continue
            item = items[entry.get('idref')]
            if item.get('media-type') not in ('application/xhtml+xml', 'text/html'):
                raise ValueError(f'Unsupported EPUB spine media type: {item.get("media-type")}')
            member = resolve_member(rootfile, item['href'])
            raw = z.read(member)
            # EPUB XHTML normally uses UTF-8; BOM handles UTF-16 documents too.
            html = raw.decode('utf-16' if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig')
            parser = EbookHTML()
            parser.feed(html)
            parser.close()
            body = parser.text()
            if body:
                book.chapters.append(Chapter(parser.heading or f'Chapter {len(book.chapters) + 1}', body))
        cover_id = next((key for key, item in items.items() if 'cover-image' in item.get('properties', '').split()), None)
        if cover_id is None and metadata is not None:
            cover_id = next((e.get('content') for e in metadata if local_name(e.tag) == 'meta' and e.get('name') == 'cover'), None)
        if cover_id in items:
            book.cover = z.read(resolve_member(rootfile, items[cover_id]['href']))
        return book


def import_book(source):
    path = Path(source)
    if path.stat().st_size > MAX_INPUT:
        raise ValueError('Input exceeds 64 MiB limit')
    ext = path.suffix.lower()
    if ext == '.epub':
        book = import_epub(path)
    elif ext in ('.txt', '.rtf'):
        raw = path.read_bytes()
        if ext == '.rtf':
            if not shutil.which('pandoc'):
                raise ValueError('RTF import requires Pandoc with RTF input and --sandbox support')
            result = subprocess.run(['pandoc', '--sandbox', '--from=rtf', '--to=plain', '--wrap=none'],
                                    input=raw, capture_output=True, timeout=60, check=True)
            if len(result.stdout) > MAX_EXPANDED:
                raise ValueError('Converted RTF exceeds text size limit')
            text = result.stdout.decode('utf-8')
        elif raw.startswith((b'\xff\xfe', b'\xfe\xff')):
            text = raw.decode('utf-16')
        else:
            try:
                text = raw.decode('utf-8-sig')
            except UnicodeDecodeError:
                text = raw.decode('cp1252')
        book = Book(path.stem, original_filename=path.name, chapters=split_chapters(text))
    else:
        raise ValueError('Select an EPUB, RTF or TXT file')
    if not book.chapters:
        raise ValueError('No readable text found in source')
    return book


def jpeg_cover(data):
    if not data:
        return b''
    try:
        from PIL import Image
    except ImportError as exc:
        raise ValueError('Cover images require Pillow (python-pillow); install it or remove the cover') from exc
    with Image.open(io.BytesIO(data)) as image:
        if image.width * image.height > 40_000_000:
            raise ValueError('Cover exceeds 40 megapixels')
        if image.format == 'JPEG':
            image.verify()
            return data
        output = io.BytesIO()
        image.convert('RGB').save(output, 'JPEG', quality=90)
        return output.getvalue()


def write_abm(book, destination):
    """Write the sample ABM manifest layout and publish the ZIP atomically."""
    destination = Path(destination)
    if destination.suffix.lower() != '.abm':
        raise ValueError('Output filename must end in .abm')
    if not book.title.strip() or not book.chapters:
        raise ValueError('A title and at least one chapter are required')
    cover = jpeg_cover(book.cover)
    manifest = {
        'format': 'audiobook-maker-project', 'format_version': '1.0',
        'title': book.title.strip(), 'author': book.author.strip(), 'language': book.language.strip() or 'en',
        'has_cover': bool(cover), 'cover_file': 'cover.jpg' if cover else None,
        'exported_at': datetime.now(timezone.utc).isoformat(), 'original_filename': book.original_filename,
        'ai_optimized': False, 'chapters': [],
    }
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, suffix='.tmp', delete=False) as stream:
            temporary = Path(stream.name)
        with zipfile.ZipFile(temporary, 'w', compression=zipfile.ZIP_DEFLATED) as z:
            for index, chapter in enumerate(book.chapters, 1):
                title, body = chapter.title.strip(), clean_text(chapter.text)
                if not title or not body:
                    raise ValueError(f'Chapter {index} needs a title and text')
                slug = re.sub(r'[^\w-]+', '_', title, flags=re.UNICODE).strip('_')[:90] or 'Chapter'
                filename = f'{index:03d}_{slug}.txt'
                z.writestr('chapters/' + filename, body + '\n')
                manifest['chapters'].append({'index': index, 'filename': filename, 'title': title,
                                             'word_count': len(body.split())})
            if cover:
                z.writestr('cover.jpg', cover)
            z.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
        temporary.replace(destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return destination
