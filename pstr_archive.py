"""
In-mission voice subtitles ("The first rule of combat is this: ...").

Each line lives in its own small .pres container as a raw `String_str` entry
(type 15, NUL-terminated UTF-8, no BLZ4) next to a `String_OwnerName` entry
with the speaker. Spaces are stored as NO-BREAK SPACE (U+00A0) so the game
never re-wraps a line: the text carries its own '\\n' line breaks.

    bin.qpck -> .pres -> language block (0 = en) -> String_str

~12,000 containers hold ~11,300 distinct English lines. One distinct line is
one translatable string; it maps to every container (occurrence) it appears in.

Size limit: raw string entries have no per-field capacity like the .kst
tables do (those crashed the game with an assert), but to stay on the safe side
a line never exceeds the longest line any shipped language stores in any
container (GLOBAL_LIMIT, stored bytes with NUL and no-break spaces). The much
tighter per-line limit (longest other-language version of the same entry) is
kept in the manifest as 'limit' for reference only: English is often the
shortest language, so enforcing it would force telegraphic Portuguese.
Assumption to confirm in game: all String_str share one buffer size.
"""
import json
import os

import qpck_archive
from pres_parser import parse_pres, entry_payload
from pres_writer import replace_payload

NBSP = ' '
MANIFEST_NAME = 'pstr.json'
ENTRY_NAME = 'String_str'
OWNER_NAME = 'String_OwnerName'


def decode(raw: bytes) -> str:
    """Stored bytes -> readable text (regular spaces, no trailing NUL)."""
    return raw.rstrip(b'\0').decode('utf-8').replace(NBSP, ' ')


def encode(text: str) -> bytes:
    """Readable text -> stored bytes (no-break spaces, trailing NUL)."""
    return text.replace(' ', NBSP).encode('utf-8') + b'\0'


def _find(parsed, country, set_index, entry_index):
    for s in parsed['countries'][country]['sets']:
        if s['set_index'] == set_index:
            return s['entries'][entry_index]
    return None


def extract(qpck_path: str, out_dir: str, progress_cb=None) -> dict:
    """Write out_dir/pstr.json with every distinct English line, where it
    occurs and its size limit."""
    os.makedirs(out_dir, exist_ok=True)
    entries = qpck_archive.read_index(qpck_path)
    by_text, order = {}, []
    with open(qpck_path, 'rb') as f:
        for e in entries:
            if progress_cb:
                progress_cb(e.index + 1, len(entries))
            f.seek(e.offset)
            d = f.read(e.size)
            if d[:4] != b'Pres':
                continue
            try:
                parsed = parse_pres(d)
            except Exception:
                continue
            for s in parsed['countries'][0]['sets']:
                owner = None
                for en in s['entries']:
                    if en['names'] and en['names'][0] == OWNER_NAME:
                        owner = entry_payload(d, en).rstrip(b'\0').decode('utf-8', 'replace')
                for i, en in enumerate(s['entries']):
                    if not en['names'] or en['names'][0] != ENTRY_NAME:
                        continue
                    raw = entry_payload(d, en)
                    try:
                        text = decode(raw)
                    except UnicodeDecodeError:
                        continue
                    # largest stored size any other language uses in this slot
                    cap = len(raw)
                    for ci in range(1, len(parsed['countries'])):
                        other = _find(parsed, ci, s['set_index'], i)
                        if other is not None and other['names'] and other['names'][0] == ENTRY_NAME:
                            cap = max(cap, other['csize'])
                    item = by_text.get(text)
                    if item is None:
                        item = {'id': len(order), 'text': text, 'owner': owner, 'limit': cap, 'occ': []}
                        by_text[text] = item
                        order.append(item)
                    item['limit'] = min(item['limit'], cap)
                    item['occ'].append([e.index, s['set_index'], i])
    with open(os.path.join(out_dir, MANIFEST_NAME), 'w', encoding='utf-8') as f:
        json.dump({'strings': order}, f, ensure_ascii=False)
    return {'strings': len(order), 'occurrences': sum(len(x['occ']) for x in order)}


def load_manifest(folder: str) -> list:
    with open(os.path.join(folder, MANIFEST_NAME), encoding='utf-8') as f:
        return json.load(f)['strings']


GLOBAL_LIMIT = 235     # stored bytes: longest String_str in any shipped language
MAX_LINES = 4          # subtitle box
MAX_LINE_CHARS = 62    # widest shipped English line


def problems(text: str) -> list:
    """What is wrong with a translation, as short messages (empty = fine)."""
    out = []
    size = len(encode(text))
    if size > GLOBAL_LIMIT:
        out.append(f'{size} bytes > {GLOBAL_LIMIT}')
    lines = text.split(chr(10))
    if len(lines) > MAX_LINES:
        out.append(f'{len(lines)} linhas > {MAX_LINES}')
    longest = max(len(x) for x in lines)
    if longest > MAX_LINE_CHARS:
        out.append(f'linha de {longest} caracteres > {MAX_LINE_CHARS}')
    return out


def over_limit(item: dict, text: str) -> int:
    """Stored size of `text` if it breaks the limits, else 0."""
    return len(encode(text)) if problems(text) else 0


def _snapshot(blob: bytes) -> list:
    """[(country, set, index, names, type, payload)] for every entry."""
    parsed = parse_pres(blob)
    out = []
    for ci, c in enumerate(parsed['countries']):
        for s in c['sets']:
            for i, en in enumerate(s['entries']):
                out.append((ci, s['set_index'], i, tuple(en['names']), en['type'], entry_payload(blob, en)))
    return out


def _check_untouched(before: list, after: list, changed: dict) -> None:
    """Every entry except the replaced ones must be identical after the splice.
    `changed` is {(country, set, index): new_payload}."""
    if len(before) != len(after):
        raise ValueError('numero de entradas mudou')
    for b, a in zip(before, after):
        key = b[:3]
        if b[3] != a[3] or b[4] != a[4]:
            raise ValueError(f'nomes/tipo de {key} mudaram')
        expected = changed.get(key, b[5])
        if a[5] != expected:
            raise ValueError(f'conteudo de {key} divergente')


def apply(qpck_path: str, strings: list, translations: dict, progress_cb=None) -> dict:
    """Write translations ({id: text}) into every container that holds the
    line. `strings` is the manifest list (each item with 'occ'). Returns
    {'lines', 'containers', 'errors', 'undo'}."""
    by_container = {}
    errors = []
    for item in strings:
        text = translations.get(item['id'])
        if not text:
            continue
        bad = problems(text)
        if bad:
            errors.append(f"#{item['id']}: {'; '.join(bad)}")
            continue
        payload = encode(text)
        for occ in item['occ']:
            q, set_index, i = occ[0], occ[1], occ[2]
            by_container.setdefault(q, []).append((set_index, i, payload, item['text']))

    entries = qpck_archive.read_index(qpck_path)
    patches = {}
    with open(qpck_path, 'rb') as f:
        for n, (q, items) in enumerate(by_container.items()):
            e = entries[q]
            f.seek(e.offset)
            blob = f.read(e.size)
            try:
                before = _snapshot(blob)
                for set_index, i, payload, original in items:
                    parsed = parse_pres(blob)
                    entry = _find(parsed, 0, set_index, i)
                    if entry is None or not entry['names'] or entry['names'][0] != ENTRY_NAME:
                        raise ValueError(f'entrada {set_index}/{i} nao e {ENTRY_NAME}')
                    if decode(entry_payload(blob, entry)) != original:
                        raise ValueError(f'texto original diferente em {set_index}/{i} (outra versao do jogo?)')
                    blob = replace_payload(blob, entry, payload)
                _check_untouched(before, _snapshot(blob),
                                 {(0, set_index, i): payload for set_index, i, payload, _ in items})
                patches[q] = blob
            except Exception as exc:
                errors.append(f'qpck idx {q}: {exc}')
            if progress_cb:
                progress_cb(n + 1, len(by_container))
    undo = qpck_archive.patch_entries(qpck_path, patches) if patches else {}
    return {'lines': sum(1 for x in strings if translations.get(x['id'])), 'containers': len(patches),
            'errors': errors, 'undo': undo}
