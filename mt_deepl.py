"""
Machine translation pass over the string corpus, via the DeepL free tier.

Design notes that matter for this corpus:

* The free plan allows 500k characters/month and the untranslated corpus is
  ~564k characters, so the run has to be resumable and has to stop cleanly at
  the quota instead of failing mid-batch. Usage is checked before starting and
  the budget is tracked locally as batches go out.
* Translations are stored keyed on the *original text*, then propagated to
  every occurrence (db._propagate). The corpus repeats itself ~2.5x, so paying
  to translate the same line twice would be waste.
* `<br>` is the game's line break and must survive verbatim. It is converted to
  a real XML void element and sent with tag_handling=xml so DeepL preserves
  (and repositions) it rather than translating it as words.
* Pure identifiers (COCOONMAIDEN_FALLEN_FIRE, MS_022C_ardanova_fallen, AREA0)
  are never sent — they are not prose and would both waste quota and corrupt
  data if "translated".

The API key comes from the DEEPL_API_KEY environment variable; it is never
written to the database or to disk.
"""
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

import db

API_BASE = 'https://api-free.deepl.com/v2'
BATCH_SIZE = 50
MAX_RETRIES = 4

# Something that is only letters/digits/underscores/dots with no spaces is a
# resource id, not a sentence. Anything with whitespace is treated as prose.
IDENTIFIER_RE = re.compile(r'^[A-Za-z0-9_.\-/%]+$')
PLACEHOLDER_RE = re.compile(r'(%[sdif]|%\d*\.?\d*[sdif]|\{\d+\})')


def is_translatable(text: str) -> bool:
    if not text or not text.strip():
        return False
    if IDENTIFIER_RE.match(text.strip()):
        return False
    # needs at least one run of two letters to be worth sending
    return bool(re.search(r'[A-Za-z]{2}', text))


def _protect(text: str):
    """Escape the text as XML, then re-expose the game's own tags as real
    elements so DeepL treats them as markup. Returns (xml, placeholders)."""
    placeholders = []

    def stash(m):
        placeholders.append(m.group(0))
        return f'__PH{len(placeholders) - 1}__'

    text = PLACEHOLDER_RE.sub(stash, text)
    xml = text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    xml = xml.replace('&lt;br&gt;', '<br/>')
    for tag in ('b', 'i'):
        xml = xml.replace(f'&lt;{tag}&gt;', f'<{tag}>').replace(f'&lt;/{tag}&gt;', f'</{tag}>')
    return xml, placeholders


def _restore(xml: str, placeholders) -> str:
    text = re.sub(r'<br\s*/?>', '<br>', xml)
    for tag in ('b', 'i'):
        text = text.replace(f'<{tag}>', f'&lt;{tag}&gt;').replace(f'</{tag}>', f'&lt;/{tag}&gt;')
    text = text.replace('&lt;', '<').replace('&gt;', '>').replace('&amp;', '&')
    for i, ph in enumerate(placeholders):
        text = text.replace(f'__PH{i}__', ph)
    return text


def _post(path: str, payload: dict, api_key: str):
    data = urllib.parse.urlencode(payload, doseq=True).encode('utf-8')
    req = urllib.request.Request(
        f'{API_BASE}{path}', data=data,
        headers={'Authorization': f'DeepL-Auth-Key {api_key}',
                 'Content-Type': 'application/x-www-form-urlencoded'},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode('utf-8'))


def get_usage(api_key: str) -> dict:
    req = urllib.request.Request(
        f'{API_BASE}/usage',
        headers={'Authorization': f'DeepL-Auth-Key {api_key}'},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode('utf-8'))


def translate_batch(texts, api_key: str, target='PT-BR', source='EN'):
    prepared = [_protect(t) for t in texts]
    payload = {
        'text': [p[0] for p in prepared],
        'source_lang': source,
        'target_lang': target,
        'tag_handling': 'xml',
        'preserve_formatting': '1',
    }
    for attempt in range(MAX_RETRIES):
        try:
            result = _post('/translate', payload, api_key)
            return [_restore(t['text'], prepared[i][1])
                    for i, t in enumerate(result['translations'])]
        except urllib.error.HTTPError as e:
            # 429 = rate limited, 456 = quota exhausted, 5xx = transient
            if e.code == 456:
                raise QuotaExhausted('cota mensal do DeepL esgotada')
            if e.code in (429, 500, 502, 503, 529) and attempt < MAX_RETRIES - 1:
                time.sleep(2 ** attempt)
                continue
            raise
        except urllib.error.URLError:
            if attempt < MAX_RETRIES - 1:
                time.sleep(2 ** attempt)
                continue
            raise
    raise RuntimeError('falha após múltiplas tentativas')


class QuotaExhausted(RuntimeError):
    pass


def run(api_key=None, limit=None, char_budget=None, dry_run=False, file_id=None,
        progress_cb=None) -> dict:
    """Translate outstanding originals, longest first, and store the results.

    `file_id` restricts the run to a single file — the normal way to work,
    since it keeps each batch small enough to review before spending more of
    the monthly allowance. `char_budget` caps characters sent (defaults to
    what the account has left); `limit` caps distinct strings.
    """
    api_key = api_key or os.environ.get('DEEPL_API_KEY')
    if not api_key and not dry_run:
        raise RuntimeError('defina a variável de ambiente DEEPL_API_KEY')

    remaining = None
    if api_key:
        usage = get_usage(api_key)
        used, allowed = usage.get('character_count', 0), usage.get('character_limit', 0)
        remaining = max(allowed - used, 0)
        print(f'Cota DeepL: {used:,}/{allowed:,} usados — restam {remaining:,} caracteres')

    budget = char_budget if char_budget is not None else remaining
    rows = db.get_untranslated_originals(file_id=file_id)
    # a per-file run stays inside that file's source group (bin/data/...),
    # same as a manual save does
    kinds = None
    if file_id:
        with db.get_conn() as conn:
            kinds = db._kinds_of_file(conn, file_id)
    candidates = [r for r in rows if is_translatable(r['original'])]
    if limit:
        candidates = candidates[:limit]

    stats = {'sent': 0, 'chars': 0, 'applied': 0, 'skipped': len(rows) - len(candidates),
             'stopped_on_quota': False}

    batch, batch_chars = [], 0
    total = len(candidates)
    done = 0

    def flush():
        nonlocal batch, batch_chars
        if not batch:
            return
        if dry_run:
            stats['sent'] += len(batch)
            stats['chars'] += batch_chars
        else:
            translated = translate_batch([b['original'] for b in batch], api_key)
            pairs = list(zip([b['original'] for b in batch], translated))
            stats['applied'] += db.apply_translations_bulk(pairs, origin='mt', kinds=kinds)
            stats['sent'] += len(batch)
            stats['chars'] += batch_chars
            # tally only what actually went over the wire
            db.record_mt_usage(batch_chars, len(batch))
        batch, batch_chars = [], 0

    for row in candidates:
        length = len(row['original'])
        if budget is not None and stats['chars'] + batch_chars + length > budget:
            flush()
            stats['stopped_on_quota'] = True
            break
        batch.append(row)
        batch_chars += length
        if len(batch) >= BATCH_SIZE:
            try:
                flush()
            except QuotaExhausted:
                stats['stopped_on_quota'] = True
                break
        done += 1
        if progress_cb:
            progress_cb(done, total)

    if not stats['stopped_on_quota']:
        try:
            flush()
        except QuotaExhausted:
            stats['stopped_on_quota'] = True

    return stats
