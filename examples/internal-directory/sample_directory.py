"""Example Taskline directory provider backed by a local JSON file.

This demonstration has no directory authentication or live synchronization.
Use a production adapter with an authenticated directory service instead.
"""
import json
import os
from pathlib import Path

from fastapi import HTTPException


class SampleDirectory:
    def _records(self):
        path = os.environ.get('TASKLINE_SAMPLE_DIRECTORY_FILE')
        if not path:
            raise RuntimeError('TASKLINE_SAMPLE_DIRECTORY_FILE must be set')
        records = json.loads(Path(path).read_text(encoding='utf-8'))
        if not isinstance(records, list):
            raise RuntimeError('Sample directory must contain a JSON array')
        keys, identities = set(), set()
        for person in records:
            if any(not isinstance(person.get(field), str) or not person[field].strip()
                   for field in ('key', 'issuer', 'subject', 'name', 'email', 'department_key', 'department_name')):
                raise RuntimeError('Sample directory entry is missing a required field')
            identity = (person['issuer'], person['subject'])
            if person['key'] in keys or identity in identities:
                raise RuntimeError('Sample directory keys and identities must be unique')
            keys.add(person['key'])
            identities.add(identity)
        return records

    def search(self, db, *, query, department, cursor):
        records = self._records()
        departments = {p['department_key']: p['department_name'] for p in records}
        if cursor is not None and (not cursor.isascii() or not cursor.isdecimal() or len(cursor) > 8):
            raise HTTPException(422, 'Invalid directory cursor.')
        offset = int(cursor or '0')
        term = (query or '').strip().casefold()
        matches = sorted((p for p in records if
                          (not department or p['department_key'] == department) and
                          (not term or term in p['name'].casefold() or term in p['email'].casefold())),
                         key=lambda p: (p['name'].casefold(), p['key']))
        page = matches[offset:offset + 20]
        return {'people': [{k: p[k] for k in ('key', 'name', 'email')} for p in page],
                'departments': ([] if department else
                                [{'key': key, 'name': name} for key, name in sorted(departments.items())]),
                'next_cursor': str(offset + 20) if offset + 20 < len(matches) else None}

    def resolve(self, db, *, key):
        person = next((p for p in self._records() if p['key'] == key), None)
        return {k: person[k] for k in ('issuer', 'subject', 'name', 'email')} if person else None


def create_provider():
    return SampleDirectory()
