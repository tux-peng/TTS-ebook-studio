import io
import json
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path

from abm_builder import Book, Chapter, import_book, write_abm


class BuilderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_txt_and_manifest(self):
        path = self.root / 'Book.txt'
        path.write_text('Preface text.\n\nChapter 1: Start\nHello café.\n\nChapter II\nGoodbye.', encoding='utf-8')
        book = import_book(path)
        self.assertEqual([c.title for c in book.chapters], ['Introduction', 'Chapter 1: Start', 'Chapter II'])
        book.author = 'Test author'
        dest = write_abm(book, self.root / 'book.abm')
        with zipfile.ZipFile(dest) as z:
            self.assertIsNone(z.testzip())
            m = json.loads(z.read('manifest.json'))
            self.assertEqual(m['format'], 'audiobook-maker-project')
            self.assertEqual(m['format_version'], '1.0')
            self.assertEqual(m['author'], 'Test author')
            self.assertFalse(m['has_cover'])
            self.assertEqual([c['index'] for c in m['chapters']], [1, 2, 3])
            self.assertIn('Hello café.', z.read('chapters/' + m['chapters'][1]['filename']).decode())
            self.assertEqual(m['chapters'][1]['word_count'], 5)

    def test_plain_text_and_encoding(self):
        path = self.root / 'plain.txt'
        path.write_bytes('One café.'.encode('utf-16'))
        book = import_book(path)
        self.assertEqual(book.chapters, [Chapter('Chapter 1', 'One café.')])

    def test_epub_spine_metadata_and_html(self):
        path = self.root / 'book.epub'
        with zipfile.ZipFile(path, 'w') as z:
            z.writestr('META-INF/container.xml', '<container><rootfiles><rootfile full-path="OPS/book.opf"/></rootfiles></container>')
            z.writestr('OPS/book.opf', '''<package xmlns:dc="http://purl.org/dc/elements/1.1/"><metadata><dc:title>My Book</dc:title><dc:creator>Writer</dc:creator><dc:language>fr</dc:language></metadata><manifest><item id="a" href="a.xhtml" media-type="application/xhtml+xml"/><item id="b" href="b%20file.xhtml" media-type="application/xhtml+xml"/></manifest><spine><itemref idref="b"/><itemref idref="a"/></spine></package>''')
            z.writestr('OPS/a.xhtml', '<html><body><h1>Second</h1><p>Final paragraph.</p></body></html>')
            z.writestr('OPS/b file.xhtml', '<html><head><title>Ignore</title></head><body><h1>First</h1><p>Hello <em>world</em> &amp; friends.</p><script>ignore()</script></body></html>')
        book = import_book(path)
        self.assertEqual((book.title, book.author, book.language), ('My Book', 'Writer', 'fr'))
        self.assertEqual([c.title for c in book.chapters], ['First', 'Second'])
        self.assertEqual(book.chapters[0].text, 'First\n\nHello world & friends.')
        write_abm(book, self.root / 'epub.abm')

    @unittest.skipUnless(shutil.which('pandoc'), 'Pandoc not installed')
    def test_rtf(self):
        path = self.root / 'book.rtf'
        path.write_bytes(br'{\rtf1\ansi Chapter 1\par Hello\par\par Chapter 2\par Goodbye.}')
        book = import_book(path)
        self.assertEqual([c.title for c in book.chapters], ['Chapter 1', 'Chapter 2'])
        self.assertIn('Goodbye.', book.chapters[1].text)
        write_abm(book, self.root / 'rtf.abm')

    def test_cover_and_atomic_failure(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest('Pillow not installed')
        buf = io.BytesIO()
        Image.new('RGB', (10, 10), 'red').save(buf, 'PNG')
        book = Book('Book', chapters=[Chapter('One', 'Hello')], cover=buf.getvalue())
        dest = write_abm(book, self.root / 'book.abm')
        with zipfile.ZipFile(dest) as z:
            self.assertTrue(json.loads(z.read('manifest.json'))['has_cover'])
            self.assertTrue(z.read('cover.jpg').startswith(b'\xff\xd8'))
        original = dest.read_bytes()
        book.chapters[0].text = ''
        with self.assertRaises(ValueError):
            write_abm(book, dest)
        self.assertEqual(dest.read_bytes(), original)


if __name__ == '__main__':
    unittest.main()
