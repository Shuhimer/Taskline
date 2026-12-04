import io
import unittest
import zipfile

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from backend.document_extract import extract
from backend.document_search import ProcessingError, extract_bounded


def docx(xml):
    data = io.BytesIO()
    with zipfile.ZipFile(data, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('word/document.xml', xml)
    return data.getvalue()


def pdf_with_text():
    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=300)
    font = DictionaryObject({NameObject('/Type'): NameObject('/Font'), NameObject('/Subtype'): NameObject('/Type1'), NameObject('/BaseFont'): NameObject('/Helvetica')})
    fonts = DictionaryObject({NameObject('/F1'): writer._add_object(font)})
    page[NameObject('/Resources')] = DictionaryObject({NameObject('/Font'): fonts})
    stream = DecodedStreamObject()
    stream.set_data(b'BT /F1 12 Tf 30 200 Td (Important project information) Tj ET')
    page[NameObject('/Contents')] = writer._add_object(stream)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


class DocumentExtractTest(unittest.TestCase):
    def test_text_markdown_and_chunk_limits(self):
        for extension in ('txt', 'md'):
            passages = extract('file.' + extension, ('Release notes ' * 400).encode())
            self.assertGreater(len(passages), 1)
            self.assertTrue(all(0 < len(p['content']) <= 1200 and p['page'] is None for p in passages))
            self.assertEqual([p['ordinal'] for p in passages], list(range(len(passages))))
        with self.assertRaises(UnicodeDecodeError):
            extract('bad.txt', b'\xff')
        with self.assertRaises(ValueError):
            extract('notes.txt', b'a' * 1_000_001)

    def test_docx_xml_and_pdf_page(self):
        xml = b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Project reference</w:t></w:r></w:p></w:body></w:document>'
        self.assertIn('Project reference', extract_bounded('doc.docx', docx(xml))[0]['content'])
        result = extract_bounded('report.pdf', pdf_with_text())
        self.assertIn('Important project information', result[0]['content'])
        self.assertEqual(result[0]['page'], 1)

    def test_safe_processing_error_codes(self):
        writer = PdfWriter()
        writer.add_blank_page(width=300, height=300)
        output = io.BytesIO()
        writer.write(output)
        cases = [
            ('scan.pdf', output.getvalue(), 'no_text'),
            ('file.svg', b'<svg/>', 'unsupported_format'),
            ('broken.pdf', b'not a pdf', 'invalid_document'),
            ('large.txt', b'a' * 1_000_001, 'extraction_limit'),
        ]
        for filename, content, expected in cases:
            with self.subTest(filename=filename):
                with self.assertRaises(ProcessingError) as raised:
                    extract_bounded(filename, content)
                self.assertEqual(raised.exception.code, expected)

    def test_invalid_and_hostile_documents_fail(self):
        hostile = b'<!DOCTYPE x [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><x>&xxe;</x>'
        with self.assertRaises(Exception):
            extract('bad.docx', docx(hostile))
        with self.assertRaises(ValueError):
            extract('x.svg', b'<svg/>')
        with self.assertRaises(Exception):
            extract_bounded('x.pdf', b'not a pdf')
        with self.assertRaises(ValueError):
            extract_bounded('x.txt', b'a' * (10 * 1024 * 1024 + 1))


if __name__ == '__main__':
    unittest.main()
