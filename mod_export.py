"""
Build the distributable PT-BR mod: a folder holding only translation data
(no game files), which instalador_ptbr.py applies to a player's own copy of
the game.

    <saida>/dados/
      mod.json            version, game signature, summary
      exe.json            game exe lines: address -> PT-BR text
      bin/                translated .tr2 + manifest.json (pres_archive format,
                          every occurrence carries the bin.qpck index hash)
                          + durations.json (caption timing overrides)
      kst/                translated .kst + manifest.json (kst_archive format:
                          missions, skills, item descriptions)
      pstr/               pstr.json: reviewed voice-subtitle lines (pstr_archive)
      data/               translated .tr2 + manifest.json (data_archive format)
      texturas/           ready BLZ4 payloads of the menu textures + manifest

Only reviewed files are exported, the same gate as pres-apply/data-apply/
exe-apply. Every .tr2 is checked (structure + byte-for-byte round trip) here,
so the installer never has to reject anything on a player's machine.

The game signature (SHA-256 of the original GER.exe, entry count and the
per-entry path hash of every touched .qpck index) lets the installer refuse
a different game version before it writes anything.
"""
import hashlib
import json
import os
import shutil
import tempfile
from datetime import date

import blz4
import db
import exe_text
import game_profile
import pres_textures
import qpck_archive
import texture_tool
from tr2_injector import inject_tr2
from tr2_parser import parse_tr2
from validators import check_structure, verify_roundtrip

MOD_VERSION_FILE = 'mod.json'
TEXTURE_PNGS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'textures_ptbr')


def _sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def _write_json(path, data):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


def _translated_tr2(src, strings, out):
    """Inject `strings` (DB rows) into the English .tr2 `src`, write `out`,
    and return the problems found (empty = OK)."""
    translated = {s['string_index']: s['translated'] for s in strings}
    orig = parse_tr2(src)
    with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False, encoding='utf-8') as jf:
        json.dump({'metadata': orig['metadata'],
                   'strings': [{**s, 'translated': translated.get(s['id'], '')}
                               for s in orig['strings']]}, jf, ensure_ascii=False)
        tmp = jf.name
    try:
        inject_tr2(tmp, src, out)
    finally:
        os.unlink(tmp)
    return check_structure(out) + verify_roundtrip(out)


def _files_by_name(kind):
    files, _ = db.get_files(page=1, per_page=999999, only_untranslated=False,
                            file_kind=kind, include_archived=True)
    return {f['filename']: f for f in files}


def _export_bin(out_dir, bin_index, progress_cb=None):
    """bin.qpck tables: same selection as the web UI's pres apply."""
    import pres_archive
    files = _files_by_name('pres_tr2')
    if not files:
        return {'tabelas': 0}, []
    src_dir = os.path.dirname(next(iter(files.values()))['filepath'])
    manifest = pres_archive.load_manifest(src_dir)['files']
    os.makedirs(out_dir, exist_ok=True)

    out_manifest, durations, problems = {}, {}, []
    total = len(manifest)
    for i, (key, info) in enumerate(manifest.items()):
        if progress_cb:
            progress_cb(i + 1, total)
        finfo = files.get(info['file'])
        if not finfo:
            continue
        strings = db.get_file_strings(finfo['id'])
        overrides = {str(s['string_index']): s['duration_ms_override'] for s in strings
                     if s['duration_ms_override'] is not None}
        approved = bool(finfo['reviewed'])
        if not ((finfo['translated_count'] and approved) or overrides):
            continue
        src = os.path.join(src_dir, info['file'])
        out = os.path.join(out_dir, info['file'])
        try:
            issues = _translated_tr2(src, strings if approved else [], out)
        except Exception as e:
            issues = [str(e)]
        if issues:
            problems.append(f"bin/{info['file']}: {issues[0]}")
            if os.path.exists(out):
                os.unlink(out)
            continue
        occurrences = [{**occ, 'hash': bin_index[occ['qpck_index']].hash}
                       for occ in info['occurrences']]
        out_manifest[key] = {**info, 'occurrences': occurrences}
        if overrides:
            durations[key] = overrides

    _write_json(os.path.join(out_dir, 'manifest.json'), {'files': out_manifest})
    _write_json(os.path.join(out_dir, 'durations.json'), durations)
    containers = {o['qpck_index'] for v in out_manifest.values() for o in v['occurrences']}
    return {'tabelas': len(out_manifest), 'containers': len(containers),
            'duracoes': len(durations)}, problems


def _export_kst(out_dir, bin_index):
    """bin.qpck .kst tables (missions, skills, item descriptions). Same
    review gate as the .tr2 tables."""
    import kst_archive
    files = _files_by_name('kst')
    if not files:
        return {'tabelas': 0}, []
    src_dir = os.path.dirname(next(iter(files.values()))['filepath'])
    r = kst_archive.translated_files(src_dir, out_dir, require_review=True)
    problems = [f"kst/{n}: pendente de revisão" for n in r['pending']]
    problems += [f"kst/{p}" for p in r['problems']]
    out_manifest = {}
    for key, info in r['manifest'].items():
        occurrences = [{**occ, 'hash': bin_index[occ['qpck_index']].hash}
                       for occ in info['occurrences']]
        out_manifest[key] = {**info, 'occurrences': occurrences}
    _write_json(os.path.join(out_dir, 'manifest.json'), {'files': out_manifest})
    return {'tabelas': len(out_manifest)}, problems


def _export_pstr(out_dir, bin_index):
    """In-mission voice subtitles: every line of a reviewed pstr file that has a
    translation inside the size limits."""
    import pstr_archive
    files = _files_by_name('pstr')
    if not files:
        return {'falas': 0}, []
    src_dir = os.path.dirname(next(iter(files.values()))['filepath'])
    items = pstr_archive.load_manifest(src_dir)
    problems, out = [], []
    cache = {}
    for it in items:
        finfo = files.get(it['file'])
        if not finfo or not finfo['reviewed']:
            continue
        if it['file'] not in cache:
            cache[it['file']] = {r['string_index']: r['translated'] for r in db.get_file_strings(finfo['id'])}
        text = cache[it['file']].get(it['index'], '')
        if not text:
            continue
        bad = pstr_archive.problems(text)
        if bad:
            problems.append(f"pstr #{it['id']}: {'; '.join(bad)}")
            continue
        out.append({'id': it['id'], 'text': it['text'], 'translated': text,
                    'occ': [[q, st, i, bin_index[q].hash] for q, st, i in it['occ']]})
    os.makedirs(out_dir, exist_ok=True)
    _write_json(os.path.join(out_dir, pstr_archive.MANIFEST_NAME), {'strings': out})
    return {'falas': len(out), 'containers': len({o[0] for x in out for o in x['occ']})}, problems


def _export_data(out_dir, data_index):
    import data_archive
    files = _files_by_name('data_tr2')
    if not files:
        return {'tabelas': 0}, []
    src_dir = os.path.dirname(next(iter(files.values()))['filepath'])
    manifest = data_archive.load_manifest(src_dir)
    os.makedirs(out_dir, exist_ok=True)

    out_manifest, problems = {}, []
    for key, info in manifest.items():
        finfo = files.get(info['file'])
        if not finfo or not finfo['translated_count'] or not finfo['reviewed']:
            continue
        src = os.path.join(src_dir, info['file'])
        out = os.path.join(out_dir, info['file'])
        try:
            issues = _translated_tr2(src, db.get_file_strings(finfo['id']), out)
        except Exception as e:
            issues = [str(e)]
        if issues:
            problems.append(f"data/{info['file']}: {issues[0]}")
            continue
        if data_index[info['qpck_index']].hash != info['hash']:
            problems.append(f"data/{info['file']}: hash do data.qpck não confere com o manifest")
            continue
        out_manifest[key] = info
    _write_json(os.path.join(out_dir, 'manifest.json'), {'files': out_manifest})
    return {'tabelas': len(out_manifest)}, problems


def _export_exe(out_path, exe_original):
    with db.get_conn() as conn:
        finfo = conn.execute('SELECT * FROM files WHERE file_kind=?',
                             (exe_text.FILE_KIND,)).fetchone()
        if not finfo or not finfo['reviewed']:
            return {'linhas': 0}, [f'exe: texto do {game_profile.exe_name()} não importado ou não revisado']
        rows = conn.execute("""SELECT address, original, translated FROM strings
                               WHERE file_id=? AND translated != '' AND address IS NOT NULL""",
                            (finfo['id'],)).fetchall()
    translations, problems = {}, []
    for r in rows:
        if r['translated'] == r['original']:
            continue
        issues = exe_text.check_translation(r['original'], r['translated'])
        if issues:
            problems.append(f"exe {r['address']}: {'; '.join(issues)}")
            continue
        translations[r['address']] = r['translated']

    # Dry run against the original exe so a bad address fails here, not on
    # a player's machine.
    with open(exe_original, 'rb') as f:
        patched, _ = exe_text.build_patched(f.read(), translations)
    bad = exe_text.verify_patched(patched, translations)
    if bad:
        raise ValueError(f'exe: verificação falhou em {bad[:5]}')
    _write_json(out_path, {'translations': translations})
    return {'linhas': len(translations)}, problems


def _export_textures(out_dir, bin_qpck, bin_index):
    os.makedirs(out_dir, exist_ok=True)
    manifest = {}
    known = game_profile.get()['textures']
    png_dir = TEXTURE_PNGS
    if known is True:                       # GER: índices de texture_tool.KNOWN
        known = texture_tool.KNOWN
    else:                                   # outros jogos: pasta própria
        png_dir = os.path.join(os.path.dirname(TEXTURE_PNGS), 'textures_' + game_profile.key())
    for index, desc in known.items():
        png = os.path.join(png_dir, f'{index}_ptbr.png')
        if not os.path.exists(png):
            continue
        current = texture_tool.read_entry(bin_qpck, index)
        payload = texture_tool.build_entry(current, png)
        _, dds = texture_tool.split_texture(blz4.unpack(current))
        name = f'{index}.blz4'
        with open(os.path.join(out_dir, name), 'wb') as f:
            f.write(payload)
        manifest[str(index)] = {
            'file': name, 'descricao': desc, 'hash': bin_index[index].hash,
            # The DDS header (size, format, mip count) is the same in the
            # original and in our version, so it identifies the slot.
            'dds_header_sha256': hashlib.sha256(dds[:texture_tool.DDS_HEADER_SIZE]).hexdigest(),
        }
    _write_json(os.path.join(out_dir, 'manifest.json'), manifest)
    return {'texturas': len(manifest)}, []


def _export_pres_textures(out_dir, bin_qpck, bin_index):
    png_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'textures_' + game_profile.key())
    manifest = pres_textures.build_for_mod(bin_qpck, png_dir, out_dir, bin_index)
    return {'texturas': len(manifest)}, []


def export_mod(game_dir, out_dir, version, progress_cb=None):
    """Write <out_dir>/dados from the database. Returns a summary dict with
    the per-part counts and every problem that kept something out."""
    exe = os.path.join(game_dir, game_profile.exe_name())
    exe_original = exe_text.backup_path(exe) if os.path.exists(exe_text.backup_path(exe)) else exe
    with open(exe_original, 'rb') as f:
        if exe_text.Pe(f.read()).section(exe_text.SECTION_NAME):
            raise ValueError(f'{exe_original} já está traduzido e não há {os.path.basename(exe)}.orig')
    bin_qpck = os.path.join(game_dir, 'bin.qpck')
    data_qpck = os.path.join(game_dir, 'data.qpck')
    bin_index = qpck_archive.read_index(bin_qpck)
    data_index = qpck_archive.read_index(data_qpck)

    dados = os.path.join(out_dir, 'dados')
    if os.path.exists(dados):
        shutil.rmtree(dados)
    os.makedirs(dados)

    summary, problems = {}, []
    for part, (fn, args) in {
        'exe': (_export_exe, (os.path.join(dados, 'exe.json'), exe_original)),
        'bin': (_export_bin, (os.path.join(dados, 'bin'), bin_index, progress_cb)),
        'kst': (_export_kst, (os.path.join(dados, 'kst'), bin_index)),
        'pstr': (_export_pstr, (os.path.join(dados, 'pstr'), bin_index)),
        'data': (_export_data, (os.path.join(dados, 'data'), data_index)),
        'texturas': (_export_textures, (os.path.join(dados, 'texturas'), bin_qpck, bin_index)),
        'texturas_pres': (_export_pres_textures, (os.path.join(dados, 'texturas_pres'), bin_qpck, bin_index)),
    }.items():
        summary[part], p = fn(*args)
        problems += p

    _write_json(os.path.join(dados, MOD_VERSION_FILE), {
        'nome': f"{game_profile.get()['name']} - Tradução PT-BR",
        'versao': version,
        'gerado_em': date.today().isoformat(),
        'jogo_chave': game_profile.key(),
        'jogo': {
            'exe_sha256': _sha256(exe_original),
            'bin_entradas': len(bin_index),
            'data_entradas': len(data_index),
        },
        'partes': summary,
    })
    return {'pasta': dados, 'partes': summary, 'problemas': problems}
