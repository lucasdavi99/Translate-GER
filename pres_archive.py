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
import event_scr
import qpck_archive
import validators
from pres_parser import parse_pres, entry_payload
from pres_writer import replace_payload

MANIFEST_NAME = 'manifest.json'
DURATIONS_NAME = 'durations.json'
LOCALE_RE = re.compile(r'data/Locale/exported/([^/]+)/')
TR2_MAGIC = b'.tr2'
CAPTION_SUFFIX = '-caption_text.tr2'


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


def _find_scr_entry(parsed: dict, country: int):
    """The Event.scr sibling of a caption_text.tr2, in the same country
    block — identified by its name tuple, e.g. ['Event', 'scr', '',
    'data/GameData/event/.../Event.scr']: the second name is the literal
    string 'scr'. Each scene's container carries at most one."""
    for s in parsed['countries'][country]['sets']:
        for entry in s['entries']:
            if len(entry['names']) > 1 and entry['names'][1] == 'scr':
                return entry
    return None


def iter_event_scr_durations(qpck_path: str, country: int = 0, progress_cb=None):
    """For every .pres container holding a caption_text.tr2, locate the
    sibling Event.scr (see _find_scr_entry) and parse its caption table.
    Yields (tr2_key, {row: duration_ms}) once per key — duration data is
    authored once per table, same assumption extract_locale_tr2 already
    makes and verifies on the .tr2 side via its mismatch check."""
    entries = qpck_archive.read_index(qpck_path)
    total = len(entries)
    seen_keys = set()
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

            caption_key = None
            for s in parsed['countries'][country]['sets']:
                for entry in s['entries']:
                    key, locale_path = _entry_names(entry)
                    if key and locale_path and locale_path.endswith(CAPTION_SUFFIX):
                        caption_key = key
                        break
                if caption_key:
                    break

            if caption_key and caption_key not in seen_keys:
                scr_entry = _find_scr_entry(parsed, country)
                if scr_entry is not None:
                    payload = entry_payload(blob, scr_entry)
                    if blz4.is_blz4(payload):
                        try:
                            raw_scr = blz4.unpack(payload)
                            parsed_scr = event_scr.parse_event_scr(raw_scr)
                        except Exception:
                            raw_scr = None
                        if raw_scr is not None:
                            seen_keys.add(caption_key)
                            yield caption_key, {
                                str(cap['row']): cap['duration_ms'] for cap in parsed_scr['captions']
                            }

            if progress_cb:
                progress_cb(e.index + 1, total)


def extract_event_scr_durations(qpck_path: str, out_dir: str, country: int = 0, progress_cb=None) -> dict:
    """Write out_dir/durations.json: {tr2_key: {row: studio_duration_ms}},
    one entry per caption_text.tr2 the container walk finds an Event.scr
    sibling for. A separate pass from extract_locale_tr2 — simpler and
    isolated, so a bad Event.scr parse can't break the text-only path this
    pipeline already relied on."""
    os.makedirs(out_dir, exist_ok=True)
    durations = {}
    for key, row_durations in iter_event_scr_durations(qpck_path, country=country, progress_cb=progress_cb):
        durations[key] = row_durations
    with open(os.path.join(out_dir, DURATIONS_NAME), 'w', encoding='utf-8') as f:
        json.dump(durations, f, ensure_ascii=False, indent=1)
    return durations


def load_durations(out_dir: str) -> dict:
    """{} for extraction folders made before this feature existed."""
    path = os.path.join(out_dir, DURATIONS_NAME)
    if not os.path.exists(path):
        return {}
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def apply_locale_tr2(qpck_path: str, out_dir: str, keys=None, durations=None, progress_cb=None) -> dict:
    """Write the .tr2 files in out_dir back into every occurrence recorded in
    the manifest, and — for keys present in `durations` — rewrite the sibling
    Event.scr's caption durations in the same containers.

    `durations`, if given, is {tr2_key: {row: target_duration_ms}} — only
    rows the caller wants changed (typically a manual override from
    db.strings.duration_ms_override) belong there; event_scr.apply_durations
    leaves every other caption in that Event.scr byte-for-byte untouched.

    Two invariants keep the game from crashing later, far from the edit:
      * an entry stores csize AND usize — both must match reality, which is why
        replace_payload is given new_usize;
      * several entries can live in the same container, so replacements are
        applied one at a time against the freshly re-parsed blob (offsets shift
        after each splice) and the container is written back once — this now
        includes the Event.scr replacement, so one call produces one atomic
        undo covering both text and timing for a container.
    """
    manifest = load_manifest(out_dir)['files']
    selected = {k: v for k, v in manifest.items() if keys is None or k in keys}
    durations = durations or {}

    # group by container so each .pres is parsed and rewritten a single time
    by_container = {}
    scr_by_container = {}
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
        row_durations = durations.get(key)
        for occ in info['occurrences']:
            by_container.setdefault(occ['qpck_index'], []).append((occ, payload, len(raw), key))
            if row_durations:
                scr_by_container.setdefault(occ['qpck_index'], []).append(
                    (key, row_durations, occ['country']))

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
                    # A manifest built from another game version points at
                    # some other entry here — refuse instead of overwriting it.
                    expected = selected[key].get('locale_path')
                    if expected and expected not in entry['names']:
                        raise ValueError(f"{key}: entrada {occ['entry_index']} é "
                                         f"{entry['names'][:1]}, não {expected}")
                    blob = replace_payload(blob, entry, payload, new_usize=usize)
                _verify_container(blob, items)

                for key, row_durations, country in scr_by_container.get(qpck_index, []):
                    blob = _apply_scr_durations(blob, key, row_durations, country)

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


def _apply_scr_durations(blob: bytes, key: str, row_durations: dict, country: int) -> bytes:
    """Rewrite one container's Event.scr caption durations and return the
    updated blob, verifying the splice before handing it back — the same
    csize/usize/content checks _verify_container does for .tr2 payloads,
    done here directly since Event.scr isn't in the tr2 `items` list."""
    parsed = parse_pres(blob)
    scr_entry = _find_scr_entry(parsed, country)
    if scr_entry is None:
        raise ValueError(f"{key}: Event.scr não encontrado no container pra aplicar duração")

    payload = entry_payload(blob, scr_entry)
    raw_scr = blz4.unpack(payload)
    parsed_scr = event_scr.parse_event_scr(raw_scr)
    target_ms_by_row = {int(row): ms for row, ms in row_durations.items()}
    new_raw_scr = event_scr.apply_durations(parsed_scr, target_ms_by_row)

    if new_raw_scr == raw_scr:
        return blob

    new_payload = blz4.pack(new_raw_scr)
    new_blob = replace_payload(blob, scr_entry, new_payload, new_usize=len(new_raw_scr))

    reparsed = parse_pres(new_blob)
    new_scr_entry = _find_scr_entry(reparsed, country)
    if new_scr_entry is None or new_scr_entry['csize'] != len(new_payload):
        raise ValueError(f"{key}: csize do Event.scr não bate após a substituição")
    if new_scr_entry['usize'] != len(new_raw_scr):
        raise ValueError(f"{key}: usize do Event.scr não bate após a substituição")
    got = entry_payload(new_blob, new_scr_entry)
    if blz4.unpack(got) != new_raw_scr:
        raise ValueError(f"{key}: conteúdo do Event.scr divergente após a substituição")

    return new_blob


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
