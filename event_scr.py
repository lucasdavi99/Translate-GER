"""
Reader/writer for the ".scr" cutscene event script found inside bin.qpck's
.pres containers alongside each scene's caption_text.tr2 (see
data-GameData-event-*-caption_text.tr2 in pres_archive.py).

Event.scr is plain text (BLZ4-compressed inside the .pres payload, same as
.tr2 — pres_archive/pres_writer handle that layer already). It has two parts
relevant here:

  TableList
      Caption_207
      @    <duration_ms> <fadein> <fadeout> <tr2_row_1based>

  ScheduleList
      <timestamp_seconds, 3 or 8 decimals>
          Program <opaque bytes> Factor Table:Caption_207
          ... (any number of other Program lines, not just captions)

`duration_ms` is how long that caption stays on screen; `tr2_row_1based - 1`
is the row index in the sibling caption_text.tr2. The timestamp header is
when that caption (and whatever else shares the block) triggers — captions
routinely share a timestamp with camera/effect commands.

The original duration was authored for the source-language text. Translating
into a language with a different average length (Portuguese runs longer
than English) leaves the box on screen for the wrong amount of time — too
short in that direction, so a caption can vanish before it's read.

First attempt also pushed every later ScheduleList timestamp back by the
added time, since nothing else stops the next caption/camera cut from
overwriting the extended one early. In practice that was worse: the voice
track is untouched, so accumulating that push across a whole scene leaves
every later caption trailing further and further behind what's being said.
Current approach only grows `duration_ms`, capped so it never reaches the
next *caption's* trigger time — the caption gets to use whatever gap
already existed after it, but the rest of the timeline never moves.

The cap is measured against the next caption only, not the next schedule
entry of any kind: ~20% of the studio's own captions (414 of 2129 in
bin.qpck) already outlast the gap to the next camera/effect/fade command,
so those commands evidently don't clear the caption. Capping against them
used to clamp most manual overrides — often *below* the studio duration
(e.g. 2450ms -> 466ms because a Screen_Fade sat 0.5s later). For the same
reason the cap is never allowed to go below the original duration; only an
explicit smaller target does that.

Everything not touched is preserved byte-for-byte: the file is decoded with
latin-1 (a lossless 1:1 byte<->codepoint mapping, since most of the file
isn't UTF-8 — command names are raw Shift-JIS bytes) and only the specific
numeric spans matched below are replaced.
"""
import re

CAPTION_RE = re.compile(
    r'Caption_(\d+) \r\n\t@\t(\d+) (\d+) (\d+) (\d+) \r\n'
)
# seconds, with 8 decimals in GER and 3 in GE2RB; scenes that play a
# pre-rendered movie also drop the space before the line break
TIMESTAMP_RE = re.compile(r'\r\n\t(\d+\.\d+) ?(?=\r\n)')
CAPTION_TRIGGER_RE = re.compile(r'Factor Table:Caption_(\d+) \r\n')


def parse_event_scr(raw: bytes) -> dict:
    """Parse an Event.scr blob into its caption table and schedule timeline.

    Returns a dict with:
      'text': the latin-1 decoded source (round-trips losslessly to `raw`)
      'captions': [{'id', 'duration_ms', 'fadein', 'fadeout', 'row', 'span'}]
        ordered as they appear in TableList; 'row' is 0-based (matches the
        sibling .tr2's cell/string index); 'span' is the (start, end) byte
        offset of the duration digits within 'text', for in-place rewriting.
      'schedule': [{'value', 'span'}] every timestamp header, in file order;
        'span' is the (start, end) offset of the timestamp digits.
      'triggers': {caption_id: schedule_index} — which schedule entry each
        caption's own Program line sits under.
    """
    text = raw.decode('latin1')
    if raw.decode('latin1').encode('latin1') != raw:
        raise ValueError("round-trip latin1 falhou — arquivo não é o esperado")

    captions = []
    for m in CAPTION_RE.finditer(text):
        cap_id, duration, fadein, fadeout, row = m.groups()
        captions.append({
            'id': cap_id,
            'duration_ms': int(duration),
            'fadein': int(fadein),
            'fadeout': int(fadeout),
            'row': int(row) - 1,
            'span': m.span(2),
        })

    schedule_list_start = text.index('ScheduleList')
    schedule = []
    for m in TIMESTAMP_RE.finditer(text, schedule_list_start):
        schedule.append({'value': float(m.group(1)), 'span': m.span(1)})

    triggers = {}
    for idx, entry in enumerate(schedule):
        block_start = entry['span'][1]
        block_end = schedule[idx + 1]['span'][0] if idx + 1 < len(schedule) else len(text)
        block = text[block_start:block_end]
        for tm in CAPTION_TRIGGER_RE.finditer(block):
            triggers[tm.group(1)] = idx

    # Without triggers nothing can be capped and every duration edit would be
    # skipped silently (what happened to GE2RB), so fail loudly instead.
    if captions and not triggers:
        raise ValueError("nenhuma legenda encontrada no ScheduleList — formato de Event.scr desconhecido")

    return {'text': text, 'captions': captions, 'schedule': schedule, 'triggers': triggers}


def _cap_duration(cap: dict, schedule: list, triggers: dict, new_duration: int,
                   buffer_ms: int, floor: int = 0) -> int | None:
    """Cap `new_duration` so it never reaches the next (unmoved) caption's
    trigger time minus `buffer_ms` — the shared safety net both duration
    functions rely on, so an extended line doesn't run over the next spoken
    one. The cap itself never goes below the original duration (see module
    docstring); a smaller `new_duration` passes through untouched. Returns
    None if this caption has no schedule trigger at all (nothing to cap it
    against).
    """
    cid = cap['id']
    if cid not in triggers:
        return None
    trigger_time = schedule[triggers[cid]]['value']
    later = [schedule[i]['value'] for i in triggers.values()
             if schedule[i]['value'] > trigger_time]
    if later:
        available_ms = (min(later) - trigger_time) * 1000.0 - buffer_ms
        limit = max(int(available_ms), cap['duration_ms'])
        new_duration = min(new_duration, limit)
    return max(new_duration, floor)


def _apply_edits(text: str, edits: list) -> bytes:
    edits = sorted(edits, key=lambda e: e[0])
    out = []
    cursor = 0
    for start, end, replacement in edits:
        out.append(text[cursor:start])
        out.append(replacement)
        cursor = end
    out.append(text[cursor:])
    return ''.join(out).encode('latin1')


def stretch_captions(parsed: dict, ratios: dict, min_ratio: float = 1.0, max_ratio: float = 2.5,
                      buffer_ms: int = 100) -> bytes:
    """Recompute caption durations from `ratios` ({caption_id: translated_len
    / original_len}). Returns the rewritten bytes. The ScheduleList is never
    touched — see the module docstring for why.

    Ratios are clamped to [min_ratio, max_ratio]: below 1 a caption never
    shrinks (no reason to rush a translation that came out shorter), and the
    upper bound keeps one very long line eating an unreasonable chunk of
    whatever gap follows it. Each new duration is further capped (via
    `_cap_duration`, floored at the original so the cap itself never makes a
    ratio >= 1.0 request smaller than it started) to end at least
    `buffer_ms` before the next schedule entry's (unmoved) time.
    """
    text = parsed['text']
    schedule = parsed['schedule']
    edits = []

    for cap in parsed['captions']:
        ratio = max(min_ratio, min(max_ratio, ratios.get(cap['id'], 1.0)))
        old_duration = cap['duration_ms']
        candidate = int(round(old_duration * ratio))
        new_duration = _cap_duration(cap, schedule, parsed['triggers'], candidate, buffer_ms,
                                      floor=old_duration)
        if new_duration is not None and new_duration != old_duration:
            edits.append((cap['span'][0], cap['span'][1], str(new_duration)))

    return _apply_edits(text, edits)


def apply_durations(parsed: dict, target_ms_by_row: dict, buffer_ms: int = 100) -> bytes:
    """Set specific captions to an exact target duration (ms), keyed by
    `cap['row']` (0-based — the sibling caption_text.tr2's string_index, same
    indexing translations.db uses). Captions whose row isn't in
    `target_ms_by_row` are left byte-for-byte untouched — this is the
    manual-override path (see db.strings.duration_ms_override): unlike
    `stretch_captions`, a target here can legitimately be smaller than the
    original (the user is choosing it directly, not multiplying a ratio), so
    there's no floor at the original duration — only the same next-caption cap.
    """
    text = parsed['text']
    schedule = parsed['schedule']
    edits = []

    for cap in parsed['captions']:
        if cap['row'] not in target_ms_by_row:
            continue
        target = int(target_ms_by_row[cap['row']])
        new_duration = _cap_duration(cap, schedule, parsed['triggers'], target, buffer_ms)
        if new_duration is not None and new_duration != cap['duration_ms']:
            edits.append((cap['span'][0], cap['span'][1], str(new_duration)))

    return _apply_edits(text, edits)
