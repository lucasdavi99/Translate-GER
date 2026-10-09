import os
import json
import threading
from flask import Flask, request, jsonify, render_template

import db
from tr2_parser import parse_tr2
from tr2_injector import inject_tr2

app = Flask(__name__)
app.config['JSON_AS_ASCII'] = False  # send Japanese/accented chars as-is
db.init_db()

# ── Pages ─────────────────────────────────────────────────────────────────────

@app.route('/')
def index():
    # where `main.py data-extract` put the data.qpck tables (NORN/showpiece)
    data_default_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data_en')
    return render_template('index.html', data_default_dir=data_default_dir)


# ── Native filesystem pickers ─────────────────────────────────────────────────
# The app and browser run on the same machine, and the bin.qpck/data.qpck
# operations need real absolute filesystem paths (not uploaded files — the
# .qpck can be gigabytes). A browser <input webkitdirectory> can't hand back an
# absolute path for security reasons, so instead we pop a native OS dialog from
# the server process itself via tkinter and return whatever the user picked.

def _native_dialog(kind, **kwargs):
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    root.attributes('-topmost', True)
    try:
        if kind == 'dir':
            path = filedialog.askdirectory(**kwargs)
        elif kind == 'open':
            path = filedialog.askopenfilename(**kwargs)
        elif kind == 'save':
            path = filedialog.asksaveasfilename(**kwargs)
        else:
            raise ValueError(f"kind desconhecido: {kind}")
    finally:
        root.destroy()
    return path or None


@app.route('/api/browse/folder')
def api_browse_folder():
    path = _native_dialog('dir', title='Selecione a pasta')
    return jsonify({'path': path})


# ── Stats ─────────────────────────────────────────────────────────────────────

def _req_kinds():
    """file_kinds for the ?source= tab the UI is on (None = all sources)."""
    return db.source_kinds(request.args.get('source', 'all'))


@app.route('/api/stats')
def api_stats():
    return jsonify(db.get_stats(_req_kinds()))


# ── Files list ────────────────────────────────────────────────────────────────

@app.route('/api/files')
def api_files():
    page = int(request.args.get('page', 1))
    per_page = int(request.args.get('per_page', 100))
    search = request.args.get('search', '')
    only_untranslated = request.args.get('only_untranslated', 'false') == 'true'
    # 'hide' (default): only non-archived files. 'only': only archived
    # files. 'all': no filtering on archived status either way.
    archived = request.args.get('archived', 'hide')

    files, total = db.get_files(
        page=page,
        per_page=per_page,
        search=search,
        only_untranslated=only_untranslated,
        only_archived=(archived == 'only'),
        include_archived=(archived == 'all'),
        file_kind=_req_kinds(),
    )
    return jsonify({'files': files, 'total': total, 'page': page, 'per_page': per_page})


# ── Search string content ─────────────────────────────────────────────────────

@app.route('/api/search')
def api_search():
    query = request.args.get('q', '').strip()
    page = int(request.args.get('page', 1))
    per_page = int(request.args.get('per_page', 50))
    if not query:
        return jsonify({'results': [], 'total': 0, 'page': page, 'per_page': per_page})

    results, total = db.search_strings(query, page=page, per_page=per_page, file_kind=_req_kinds())
    return jsonify({'results': results, 'total': total, 'page': page, 'per_page': per_page})


# ── Strings for a file ────────────────────────────────────────────────────────

@app.route('/api/files/<int:file_id>/strings')
def api_strings(file_id):
    strings = db.get_file_strings(file_id)
    file_info = db.get_file_by_id(file_id)
    return jsonify({'strings': strings, 'file': file_info})


# ── Delete a file ─────────────────────────────────────────────────────────────

@app.route('/api/files/<int:file_id>', methods=['DELETE'])
def api_delete_file(file_id):
    ok = db.delete_file(file_id)
    if not ok:
        return jsonify({'error': 'Arquivo não encontrado'}), 404
    stats = db.get_stats(_req_kinds())
    return jsonify({'ok': True, 'stats': stats})


@app.route('/api/files', methods=['DELETE'])
def api_delete_all_files():
    kinds = _req_kinds()
    count = db.delete_all_files(kinds)
    stats = db.get_stats(kinds)
    return jsonify({'ok': True, 'deleted': count, 'stats': stats})


# ── Archive (hide without deleting) ──────────────────────────────────────────

@app.route('/api/files/<int:file_id>/archive', methods=['PUT'])
def api_set_archived(file_id):
    data = request.get_json()
    archived = bool(data.get('archived', True))
    ok = db.set_archived(file_id, archived)
    if not ok:
        return jsonify({'error': 'Arquivo não encontrado'}), 404
    return jsonify({'ok': True, 'stats': db.get_stats(_req_kinds())})


@app.route('/api/files/archive-all', methods=['POST'])
def api_archive_all():
    kinds = _req_kinds()
    count = db.archive_all(kinds)
    return jsonify({'ok': True, 'archived': count, 'stats': db.get_stats(kinds)})


@app.route('/api/files/unarchive-all', methods=['POST'])
def api_unarchive_all():
    kinds = _req_kinds()
    count = db.unarchive_all(kinds)
    return jsonify({'ok': True, 'unarchived': count, 'stats': db.get_stats(kinds)})


# ── Review gate ────────────────────────────────────────────────────────────────

@app.route('/api/files/<int:file_id>/review', methods=['PUT'])
def api_set_reviewed(file_id):
    data = request.get_json()
    reviewed = bool(data.get('reviewed', False))
    ok = db.set_reviewed(file_id, reviewed)
    if not ok:
        return jsonify({'error': 'Arquivo não encontrado'}), 400
    return jsonify({'ok': True, 'stats': db.get_stats(_req_kinds())})


@app.route('/api/files/review-all', methods=['POST'])
def api_review_all():
    kinds = _req_kinds()
    approved = db.review_all_completed(kinds)
    return jsonify({'ok': True, 'approved': approved, 'stats': db.get_stats(kinds)})


# ── Save a translation ────────────────────────────────────────────────────────

@app.route('/api/files/<int:file_id>/strings/<int:string_index>', methods=['PUT'])
def api_save_translation(file_id, string_index):
    data = request.get_json()
    if 'translated' in data:
        db.update_translation(file_id, string_index, data.get('translated', ''))
    if 'duration_ms' in data:
        raw = data.get('duration_ms')
        duration_ms = int(raw) if raw not in (None, '') else None
        db.update_duration_override(file_id, string_index, duration_ms)
    stats = db.get_stats(_req_kinds())
    return jsonify({'ok': True, 'stats': stats})


# ── bin.qpck / .pres pipeline — onde vive o texto real do jogo ───────────────

_pres_state = {'running': False, 'phase': '', 'done': 0, 'total': 0, 'errors': [], 'result': None}
_pres_lock = threading.Lock()


def _pres_progress(phase):
    def cb(done, total):
        with _pres_lock:
            _pres_state['phase'] = phase
            _pres_state['done'] = done
            _pres_state['total'] = total
    return cb


def _do_pres_extract(qpck_path, out_dir, country):
    import pres_archive
    try:
        summary = pres_archive.extract_locale_tr2(
            qpck_path, out_dir, country=country, progress_cb=_pres_progress('extraindo'))
        pres_archive.extract_event_scr_durations(
            qpck_path, out_dir, country=country, progress_cb=_pres_progress('lendo duração das cutscenes'))
        with _pres_lock:
            _pres_state['result'] = summary
        _do_pres_import(out_dir, chain=True)
    except Exception as e:
        with _pres_lock:
            _pres_state['errors'].append(str(e))
    finally:
        with _pres_lock:
            _pres_state['running'] = False


def _do_pres_import(out_dir, chain=False):
    import pres_archive
    if not chain:
        with _pres_lock:
            _pres_state.update({'running': True, 'phase': 'importando', 'done': 0,
                                'total': 0, 'errors': [], 'result': None})
    try:
        manifest = pres_archive.load_manifest(out_dir)['files']
        durations = pres_archive.load_durations(out_dir)
        total = len(manifest)
        imported = skipped = 0
        with db.get_conn() as conn:
            for i, (key, info) in enumerate(manifest.items()):
                path = os.path.join(out_dir, info['file'])
                try:
                    parsed = parse_tr2(path)
                except Exception:
                    skipped += 1
                    continue
                row_durations = durations.get(key, {})
                for s in parsed['strings']:
                    d = row_durations.get(str(s['id']))
                    if d is not None:
                        s['duration_ms'] = d
                meta = parsed['metadata']
                db.upsert_file(
                    filename=info['file'], filepath=path, name_field=meta['name_field'],
                    encoding=meta['encoding'], string_count=meta['string_count'],
                    strings_data=parsed['strings'], is_translatable=True,
                    file_kind='pres_tr2', conn=conn,
                )
                conn.execute(
                    "UPDATE files SET inner_path=?, source_ref=? WHERE filename=?",
                    (info['locale_path'], json.dumps(info['occurrences']), info['file']),
                )
                imported += 1
                if (i + 1) % 200 == 0:
                    conn.commit()
                with _pres_lock:
                    _pres_state['phase'] = 'importando'
                    _pres_state['done'] = i + 1
                    _pres_state['total'] = total
        with _pres_lock:
            _pres_state['result'] = {'imported': imported, 'skipped': skipped}
    except Exception as e:
        with _pres_lock:
            _pres_state['errors'].append(str(e))
    finally:
        if not chain:
            with _pres_lock:
                _pres_state['running'] = False


def _do_pres_apply(qpck_path, out_dir):
    import pres_archive
    import tempfile as _tf
    try:
        manifest = pres_archive.load_manifest(out_dir)['files']
        # include_archived: archiving only hides a file from the list — its
        # translation still has to reach the game.
        files, _ = db.get_files(page=1, per_page=999999, only_untranslated=False,
                                file_kind='pres_tr2', include_archived=True)
        by_name = {f['filename']: f for f in files}

        touched = []
        duration_targets = {}
        for key, info in manifest.items():
            finfo = by_name.get(info['file'])
            if not finfo:
                continue
            strings = db.get_file_strings(finfo['id'])
            row_overrides = {s['string_index']: s['duration_ms_override'] for s in strings
                              if s['duration_ms_override'] is not None}
            if row_overrides:
                duration_targets[key] = {str(row): ms for row, ms in row_overrides.items()}

            text_approved = db.is_file_reviewed(finfo['id'])
            if finfo['translated_count'] and not text_approved:
                with _pres_lock:
                    _pres_state['errors'].append(
                        f"{finfo['filename']}: pendente de revisão"
                    )

            if not (finfo['translated_count'] and text_approved) and not row_overrides:
                continue
            path = os.path.join(out_dir, info['file'])
            # Only carry translated text through when the file passed the
            # review gate — an unreviewed file with a duration override still
            # needs its container touched, but must keep the original text.
            translated_by_index = ({s['string_index']: s['translated'] for s in strings}
                                    if text_approved else {})
            try:
                orig = parse_tr2(path)
                json_data = {
                    'metadata': orig['metadata'],
                    'strings': [{**s, 'translated': translated_by_index.get(s['id'], '')}
                                for s in orig['strings']],
                }
                with _tf.NamedTemporaryFile(suffix='.json', delete=False, mode='w', encoding='utf-8') as jf:
                    json.dump(json_data, jf, ensure_ascii=False)
                    tmp = jf.name
                inject_tr2(tmp, path, path)
                os.unlink(tmp)
            except Exception as e:
                # One malformed .tr2 (e.g. a leftover sample/template table
                # the parser can't handle) must not abort the whole run —
                # every other file still needs to reach apply_locale_tr2.
                with _pres_lock:
                    _pres_state['errors'].append(f"{finfo['filename']}: {e}")
                continue
            touched.append(key)

        if not touched:
            with _pres_lock:
                _pres_state['result'] = {'containers': 0, 'files': 0,
                                         'message': 'nenhuma tradução para aplicar'}
            return

        result = pres_archive.apply_locale_tr2(
            qpck_path, out_dir, keys=touched, durations=duration_targets,
            progress_cb=_pres_progress('aplicando'))
        undo_path = os.path.join(out_dir, 'undo_bin.json')
        with open(undo_path, 'w', encoding='utf-8') as f:
            json.dump(result['undo'], f)
        with _pres_lock:
            _pres_state['result'] = {'files': result['files'],
                                     'containers': result['containers'],
                                     'undo': undo_path}
            _pres_state['errors'].extend(result['errors'][:20])
    except Exception as e:
        with _pres_lock:
            _pres_state['errors'].append(str(e))
    finally:
        with _pres_lock:
            _pres_state['running'] = False


def _start_pres(target, args):
    with _pres_lock:
        if _pres_state['running']:
            return False
        _pres_state.update({'running': True, 'phase': '', 'done': 0, 'total': 0,
                            'errors': [], 'result': None})
    threading.Thread(target=target, args=args, daemon=True).start()
    return True


@app.route('/api/pres/extract', methods=['POST'])
def api_pres_extract():
    data = request.get_json()
    qpck_path = (data.get('qpck_path') or '').strip()
    out_dir = (data.get('output_dir') or '').strip()
    country = int(data.get('country', 0))
    if not qpck_path or not os.path.isfile(qpck_path):
        return jsonify({'error': 'bin.qpck inválido ou não encontrado'}), 400
    if not out_dir:
        return jsonify({'error': 'Pasta de saída não informada'}), 400
    if not _start_pres(_do_pres_extract, (qpck_path, out_dir, country)):
        return jsonify({'error': 'Operação já em andamento'}), 409
    return jsonify({'ok': True})


@app.route('/api/pres/import', methods=['POST'])
def api_pres_import():
    data = request.get_json()
    out_dir = (data.get('folder') or '').strip()
    if not out_dir or not os.path.isdir(out_dir):
        return jsonify({'error': 'Pasta inválida ou não encontrada'}), 400
    if not _start_pres(_do_pres_import, (out_dir,)):
        return jsonify({'error': 'Operação já em andamento'}), 409
    return jsonify({'ok': True})


@app.route('/api/pres/apply', methods=['POST'])
def api_pres_apply():
    data = request.get_json()
    qpck_path = (data.get('qpck_path') or '').strip()
    out_dir = (data.get('folder') or '').strip()
    if not qpck_path or not os.path.isfile(qpck_path):
        return jsonify({'error': 'bin.qpck inválido ou não encontrado'}), 400
    if not out_dir or not os.path.isdir(out_dir):
        return jsonify({'error': 'Pasta de extração inválida'}), 400
    if not _start_pres(_do_pres_apply, (qpck_path, out_dir)):
        return jsonify({'error': 'Operação já em andamento'}), 409
    return jsonify({'ok': True})


def _do_data_apply(qpck_path, out_dir):
    import data_archive
    try:
        result = data_archive.apply_from_db(qpck_path, out_dir,
                                            progress_cb=_pres_progress('aplicando'))
        with _pres_lock:
            _pres_state['errors'].extend(f"{n}: pendente de revisão" for n in result['pending'])
            _pres_state['errors'].extend(result['rejected'])
            _pres_state['result'] = {
                'files': result['files'], 'undo': result['undo_path'],
                'message': (f"Aplicado: {result['files']} tabela(s) no data.qpck"
                            if result['files'] else 'nenhuma tradução revisada para aplicar'),
            }
    except Exception as e:
        with _pres_lock:
            _pres_state['errors'].append(str(e))
    finally:
        with _pres_lock:
            _pres_state['running'] = False


@app.route('/api/data/apply', methods=['POST'])
def api_data_apply():
    data = request.get_json()
    qpck_path = (data.get('qpck_path') or '').strip()
    out_dir = (data.get('folder') or '').strip()
    if not qpck_path or not os.path.isfile(qpck_path):
        return jsonify({'error': 'data.qpck inválido ou não encontrado'}), 400
    if os.path.basename(qpck_path).lower() == 'bin.qpck':
        return jsonify({'error': 'Esse é o bin.qpck — selecione o data.qpck'}), 400
    if not out_dir or not os.path.isfile(os.path.join(out_dir, 'manifest.json')):
        return jsonify({'error': 'Pasta sem manifest.json — use a pasta gerada por data-extract (data_en)'}), 400
    if not _start_pres(_do_data_apply, (qpck_path, out_dir)):
        return jsonify({'error': 'Operação já em andamento'}), 409
    return jsonify({'ok': True})


@app.route('/api/browse/data-qpck-open')
def api_browse_data_qpck_open():
    path = _native_dialog(
        'open', title='Selecione o data.qpck do jogo',
        filetypes=[('data.qpck', 'data.qpck'), ('Arquivos .qpck', '*.qpck'), ('Todos', '*.*')],
    )
    return jsonify({'path': path})


@app.route('/api/pres/status')
def api_pres_status():
    with _pres_lock:
        return jsonify(dict(_pres_state))


@app.route('/api/browse/bin-qpck-open')
def api_browse_bin_qpck_open():
    path = _native_dialog(
        'open', title='Selecione o bin.qpck do jogo',
        filetypes=[('bin.qpck', 'bin.qpck'), ('Arquivos .qpck', '*.qpck'), ('Todos', '*.*')],
    )
    return jsonify({'path': path})


# ── Tradução automática (DeepL) ──────────────────────────────────────────────

_mt_state = {'running': False, 'done': 0, 'total': 0, 'errors': [], 'result': None}
_mt_lock = threading.Lock()


def _do_mt(limit, chars, dry_run, file_id=None):
    import mt_deepl
    def cb(done, total):
        with _mt_lock:
            _mt_state['done'] = done
            _mt_state['total'] = total
    try:
        stats = mt_deepl.run(limit=limit, char_budget=chars, dry_run=dry_run,
                             file_id=file_id, progress_cb=cb)
        with _mt_lock:
            _mt_state['result'] = stats
    except Exception as e:
        with _mt_lock:
            _mt_state['errors'].append(str(e))
    finally:
        with _mt_lock:
            _mt_state['running'] = False


@app.route('/api/mt/run', methods=['POST'])
def api_mt_run():
    data = request.get_json() or {}
    with _mt_lock:
        if _mt_state['running']:
            return jsonify({'error': 'Tradução já em andamento'}), 409
        _mt_state.update({'running': True, 'done': 0, 'total': 0, 'errors': [], 'result': None})
    threading.Thread(
        target=_do_mt,
        args=(data.get('limit'), data.get('chars'), bool(data.get('dry_run')),
              data.get('file_id')),
        daemon=True,
    ).start()
    return jsonify({'ok': True})


@app.route('/api/mt/pending')
def api_mt_pending():
    """How much a run would cost — for the whole corpus or one file."""
    import mt_deepl
    file_id = request.args.get('file_id', type=int)
    rows = db.get_untranslated_originals(file_id=file_id)
    real = [r for r in rows if mt_deepl.is_translatable(r['original'])]
    return jsonify({
        'file_id': file_id,
        'strings': len(real),
        'chars': sum(len(r['original']) for r in real),
        'skipped': len(rows) - len(real),
    })


@app.route('/api/mt/status')
def api_mt_status():
    with _mt_lock:
        return jsonify(dict(_mt_state))


@app.route('/api/mt/usage')
def api_mt_usage():
    """Report DeepL quota. The key is read from the environment by mt_deepl;
    it is never accepted over HTTP or stored."""
    import mt_deepl
    key = os.environ.get('DEEPL_API_KEY')
    if not key:
        return jsonify({'configured': False, 'local': db.get_mt_usage()})
    try:
        usage = mt_deepl.get_usage(key)
    except Exception as e:
        return jsonify({'configured': True, 'error': str(e)})
    used = usage.get('character_count', 0)
    limit = usage.get('character_limit', 0)
    return jsonify({'configured': True, 'used': used, 'limit': limit,
                    'remaining': max(limit - used, 0), 'local': db.get_mt_usage()})


if __name__ == '__main__':
    # use_reloader=False: the auto-reloader spawns a second process on every
    # file save, and in this environment the old one doesn't reliably die —
    # two live processes end up writing to the same SQLite file at once,
    # which is what corrupted translations.db (files table wiped) twice in
    # one session. Restart the server manually after editing code instead.
    app.run(debug=True, port=5000, threaded=True, use_reloader=False)
