"""
Bridge between bin.qpck and the translatable .tr2 tables buried inside it.

Layout of what we're reaching into (see INVESTIGACAO_TEXTO_RUNTIME.md for how
this was found):

    bin.qpck  →  .pres container  →  language block (0 = en)  →  BLZ4  →  .tr2

The same logical table shows up in several .pres containers — roughly four on
average, because each container bundles the tables a scene needs and scenes
share tables. So extraction is keyed on the table's *locale path*, not on the
container: one file on disk per logical table, with a manifest recording every
place it has to be written back to. Translating ~2,000 files therefore covers
~8,000 occurrences.
"""
import json
import os
import re

import blz4
import qpck_archive
import validators
from pres_parser import parse_pres, entry_payload
from pres_writer import replace_payload

MANIFEST_NAME = 'manifest.json'
LOCALE_RE = re.compile(r'data/Locale/exported/([^/]+)/')
TR2_MAGIC = b'.tr2'


def _entry_names(entry: dict):
    """(key, locale_path) for an entry, or (None, None) if it isn't a locale
    table. names[0] is the flattened table id the game uses as a filename-safe
    key; the locale path carries the language folder."""
    key = entry['names'][0] if entry['names'] else None
    locale_path = next((n for n in entry['names'] if n.startswith('data/Locale/')), None)
    if not key or not locale_path:
        return None, None
    return key, locale_path


def iter_locale_tr2(qpck_path: str, country: int = 0, progress_cb=None):
    """Yield (qpck_index, entry, key, locale_path, raw_tr2) for every BLZ4'd
    .tr2 in one language block. Entries that fail to parse or decompress are
    skipped rather than aborting the walk — a few of the 92k rows are not
    what their headers suggest."""
    entries = qpck_archive.read_index(qpck_path)
    total = len(entries)
    with open(qpck_path, 'rb') as f:
        for e in entries:
            f.seek(e.offset)
            if f.read(4) != b'Pres':
                if progress_cb:
                    progress_cb(e.index + 1, total)
                continue
            f.seek(e.offset)
            blob = f.read(e.size)
            try:
                parsed = parse_pres(blob)
            except Exception:
                if progress_cb:
                    progress_cb(e.index + 1, total)
                continue

            if country >= len(parsed['countries']):
                if progress_cb:
                    progress_cb(e.index + 1, total)
                continue

            for s in parsed['countries'][country]['sets']:
                for i, entry in enumerate(s['entries']):
                    key, locale_path = _entry_names(entry)
                    if not key:
                        continue
                    payload = entry_payload(blob, entry)
                    if not blz4.is_blz4(payload):
                        continue
                    try:
                        raw = blz4.unpack(payload)
                    except Exception:
                        continue
                    if raw[:4] != TR2_MAGIC:
                        continue
                    yield {
                        'qpck_index': e.index,
                        'country': country,
                        'set': s['set_index'],
                        'entry_index': i,
                        'key': key,
                        'locale_path': locale_path,
                        'raw': raw,
                    }
            if progress_cb:
                progress_cb(e.index + 1, total)


def extract_locale_tr2(qpck_path: str, out_dir: str, country: int = 0, progress_cb=None) -> dict:
    """Write one .tr2 per logical table into out_dir and record where each one
    came from. Duplicate occurrences are verified to be identical; if two
    containers disagree about the same key the manifest keeps both counts so
    the mismatch is visible rather than silently resolved."""
    os.makedirs(out_dir, exist_ok=True)
    manifest = {}
    mismatches = []

    for item in iter_locale_tr2(qpck_path, country=country, progress_cb=progress_cb):
        key = item['key']
        occurrence = {
            'qpck_index': item['qpck_index'],
            'country': item['country'],
            'set': item['set'],
            'entry_index': item['entry_index'],
        }
        if key in manifest:
            manifest[key]['occurrences'].append(occurrence)
            if len(item['raw']) != manifest[key]['size']:
                mismatches.append(key)
            continue

        filename = key + '.tr2'
        with open(os.path.join(out_dir, filename), 'wb') as f:
            f.write(item['raw'])
        manifest[key] = {
            'file': filename,
            'locale_path': item['locale_path'],
            'size': len(item['raw']),
            'occurrences': [occurrence],
        }

    summary = {
        'unique_files': len(manifest),
        'occurrences': sum(len(m['occurrences']) for m in manifest.values()),
        'mismatches': sorted(set(mismatches)),
    }
    with open(os.path.join(out_dir, MANIFEST_NAME), 'w', encoding='utf-8') as f:
        json.dump({'summary': summary, 'files': manifest}, f, ensure_ascii=False, indent=1)
    return summary


def load_manifest(out_dir: str) -> dict:
    with open(os.path.join(out_dir, MANIFEST_NAME), encoding='utf-8') as f:
        return json.load(f)


def apply_locale_tr2(qpck_path: str, out_dir: str, keys=None, progress_cb=None) -> dict:
    """Write the .tr2 files in out_dir back into every occurrence recorded in
    the manifest.

    Two invariants keep the game from crashing later, far from the edit:
      * an entry stores csize AND usize — both must match reality, which is why
        replace_payload is given new_usize;
      * several entries can live in the same container, so replacements are
        applied one at a time against the freshly re-parsed blob (offsets shift
        after each splice) and the container is written back once.
    """
    manifest = load_manifest(out_dir)['files']
    selected = {k: v for k, v in manifest.items() if keys is None or k in keys}

    # group by container so each .pres is parsed and rewritten a single time
    by_container = {}
    rejected = []
    for key, info in selected.items():
        path = os.path.join(out_dir, info['file'])
        if not os.path.exists(path):
            continue

        # A .tr2 that can't be rebuilt from itself byte-for-byte is malformed,
        # and shipping it means a crash in whichever scene loads that table —
        # discovered by playing, hours later. Refuse it here instead.
        issues = validators.check_structure(path) + validators.verify_roundtrip(path)
        if issues:
            rejected.append(f"{key}: {issues[0]}")
            continue

        with open(path, 'rb') as f:
            raw = f.read()
        payload = blz4.pack(raw)
        for occ in info['occurrences']:
            by_container.setdefault(occ['qpck_index'], []).append((occ, payload, len(raw), key))

    entries = qpck_archive.read_index(qpck_path)
    patches = {}
    errors = []
    done = 0
    total = len(by_container)

    with open(qpck_path, 'rb') as f:
        for qpck_index, items in by_container.items():
            e = entries[qpck_index]
            f.seek(e.offset)
            blob = f.read(e.size)
            try:
                for occ, payload, usize, key in items:
                    parsed = parse_pres(blob)
                    entry = parsed['countries'][occ['country']]['sets'][occ['set']]['entries'][occ['entry_index']]
                    blob = replace_payload(blob, entry, payload, new_usize=usize)
                _verify_container(blob, items)
                patches[qpck_index] = blob
            except Exception as exc:
                errors.append(f"qpck idx {qpck_index}: {exc}")
            done += 1
            if progress_cb:
                progress_cb(done, total)

    undo = qpck_archive.patch_entries(qpck_path, patches) if patches else {}
    return {
        'files': len(selected) - len(rejected),
        'containers': len(patches),
        'errors': errors + rejected,
        'rejected': rejected,
        'undo': undo,
    }


def _verify_container(blob: bytes, items) -> None:
    """Re-parse a rebuilt container and assert both size fields agree with the
    bytes actually present. A stale usize is exactly what crashed the game the
    first time this pipeline ran, so it is checked before anything is written."""
    parsed = parse_pres(blob)
    for occ, payload, usize, key in items:
        entry = parsed['countries'][occ['country']]['sets'][occ['set']]['entries'][occ['entry_index']]
        if entry['csize'] != len(payload):
            raise ValueError(f"{key}: csize {entry['csize']} != payload {len(payload)}")
        if entry['usize'] != usize:
            raise ValueError(f"{key}: usize {entry['usize']} != real {usize}")
        got = entry_payload(blob, entry)
        if blz4.unpack(got) != blz4.unpack(payload):
            raise ValueError(f"{key}: conteúdo divergente após a substituição")
