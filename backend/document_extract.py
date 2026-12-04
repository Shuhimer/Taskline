"""Bounded text extraction, invoked in a resource-limited subprocess."""
import io
import json
import re
import sys
import zipfile
from pathlib import Path

from defusedxml import ElementTree
from pypdf import PdfReader

MAX_TEXT = 1_000_000
MAX_ZIP = 20 * 1024 * 1024


class ExtractionError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def clean(value):
    return re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', '', value).strip()


def extract(filename, raw):
    suffix = Path(filename).suffix.lower()
    if suffix in ('.txt', '.md'):
        pages = [(None, raw.decode('utf-8-sig'))]
    elif suffix == '.pdf':
        reader = PdfReader(io.BytesIO(raw), strict=False)
        if reader.is_encrypted:
            raise ExtractionError('invalid_document')
        if len(reader.pages) > 200:
            raise ExtractionError('extraction_limit')
        pages = []
        total = 0
        for index, page in enumerate(reader.pages):
            value = page.extract_text() or ''
            total += len(value)
            if total > MAX_TEXT:
                raise ExtractionError('extraction_limit')
            pages.append((index + 1, value))
    elif suffix == '.docx':
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            entries = archive.infolist()
            if len(entries) > 1000 or sum(e.file_size for e in entries) > MAX_ZIP:
                raise ExtractionError('extraction_limit')
            document = archive.getinfo('word/document.xml')
            if document.file_size > MAX_ZIP or document.file_size > max(document.compress_size, 1) * 200:
                raise ExtractionError('extraction_limit')
            root = ElementTree.fromstring(archive.read(document))
            ns = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
            paragraphs = [''.join(node.itertext()) for node in root.iter(ns + 'p')]
            pages = [(None, '\n'.join(paragraphs))]
    else:
        raise ExtractionError('unsupported_format')
    if sum(len(text) for _, text in pages) > MAX_TEXT:
        raise ExtractionError('extraction_limit')
    passages = []
    for page, text in pages:
        text = clean(text)
        start = 0
        while start < len(text):
            end = min(len(text), start + 1200)
            if end < len(text):
                split = text.rfind(' ', start + 600, end)
                if split > start:
                    end = split
            value = text[start:end].strip()
            if value:
                passages.append({'ordinal': len(passages), 'page': page, 'content': value})
            if end == len(text):
                break
            start = max(start + 1, end - 100)
    if not passages:
        raise ExtractionError('no_text')
    return passages


if __name__ == '__main__':
    try:
        result = extract(sys.argv[1], sys.stdin.buffer.read(10 * 1024 * 1024 + 1))
        json.dump(result, sys.stdout, ensure_ascii=False)
    except ExtractionError as error:
        json.dump({'error': error.code}, sys.stdout)
        sys.exit(1)
    except MemoryError:
        json.dump({'error': 'extraction_limit'}, sys.stdout)
        sys.exit(1)
    except Exception:
        json.dump({'error': 'invalid_document'}, sys.stdout)
        sys.exit(1)
