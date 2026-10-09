import os
import json
import threading
from flask import Flask, request, jsonify, render_template, send_file
import tempfile
from werkzeug.utils import secure_filename

import re

import db
from tr2_parser import parse_tr2
from tr2_injector import inject_tr2
from qpck_archive import extract_all as qpck_extract_all, build_qpck
from lang_detect import is_english
import gecv_str_parser
import packager

# Recovers the "NNNNNNNN_HASH" stem qpck-extract uses for filenames, even out
# of a name that's been mangled by an upload path (e.g. secure_filename()
# collapsing "Arquivos .tr2/00027584_....tr2" into
# "Arquivos_.tr2_00027584_....tr2"). Needed because the file a translation
# was imported from (DB filepath, possibly a temp upload dir) is not
# necessarily the extraction_dir that qpck-build packages from — the two
# must be matched up by the canonical extracted filename, not by path.
_HASH_STEM_RE = re.compile(r'(\d{8}_[0-9A-Fa-f]{16})')


def _extracted_filename_in(extraction_dir, filename, fallback_path):
    """Best-effort: find the file in extraction_dir that corresponds to a
    (possibly mangled) DB filename, by its embedded NNNNNNNN_HASH stem."""
    m = _HASH_STEM_RE.search(filename)
    if m:
        ext = os.path.splitext(filename)[1] or '.tr2'
        candidate = os.path.join(extraction_dir, m.group(1) + ext)
        if os.path.exists(candidate):
            return candidate
    direct = os.path.join(extraction_dir, filename)
    if os.path.exists(direct):
        return direct
    return fallback_path

app = Flask(__name__)
app.config['JSON_AS_ASCII'] = False  # send Japanese/accented chars as-is
# Default Werkzeug/Flask limit is 1000 form parts, but a full .tr2 folder can
# have tens of thousands of files uploaded as one multipart request.
app.config['MAX_FORM_PARTS'] = 200_000
db.init_db()

# ── Import state (shared across requests) ────────────────────────────────────
_import_state = {'running': False, 'done': 0, 'total': 0, 'errors': []}
_import_lock = threading.Lock()


# ── Pages ─────────────────────────────────────────────────────────────────────

@app.route('/')
def index():
    # where `main.py data-extract` put the data.qpck tables (NORN/showpiece)
    data_default_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data_en')
    return render_template('index.html', data_default_dir=data_default_dir)


# ── Native filesystem pickers ─────────────────────────────────────────────────
# The app and browser run on the same machine, and operations like qpck-extract
# / qpck-build need real absolute filesystem paths (not uploaded files — the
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


@app.route('/api/browse/qpck-open')
def api_browse_qpck_open():
    path = _native_dialog(
        'open', title='Selecione o arquivo .qpck',
        filetypes=[('Arquivos .qpck', '*.qpck'), ('Todos os arquivos', '*.*')],
    )
    return jsonify({'path': path})


@app.route('/api/browse/qpck-save')
def api_browse_qpck_save():
    path = _native_dialog(
        'save', title='Salvar .qpck como', defaultextension='.qpck',
        filetypes=[('Arquivos .qpck', '*.qpck'), ('Todos os arquivos', '*.*')],
    )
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


# ── Bulk import from folder ───────────────────────────────────────────────────

_IMPORT_COMMIT_BATCH = 20


def _do_import(folder_path, only_english=False):
    global _import_state
    files = [f for f in os.listdir(folder_path) if f.endswith('.tr2')]
    with _import_lock:
        _import_state = {'running': True, 'done': 0, 'total': len(files), 'errors': [], 'skipped': 0}

    # Reuse one SQLite connection/transaction across the whole batch instead of
    # opening a fresh connection per file — the per-file connection churn was
    # the main reason large imports were slow.
    with db.get_conn() as conn:
        for i, fname in enumerate(files):
            fpath = os.path.join(folder_path, fname)
            try:
                parsed = parse_tr2(fpath)
                meta = parsed['metadata']
                if only_english and not is_english(parsed['strings']):
                    with _import_lock:
                        _import_state['skipped'] += 1
                    continue
                db.upsert_file(
                    filename=meta['filename'],
                    filepath=fpath,
                    name_field=meta['name_field'],
                    encoding=meta['encoding'],
                    string_count=meta['string_count'],
                    strings_data=parsed['strings'],
                    is_translatable=True,
                    conn=conn,
                )
            except ValueError as e:
                if 'não traduzível' in str(e) or 'Pointer table' in str(e):
                    # Non-translatable structural file — register but skip strings
                    db.upsert_file(
                        filename=fname,
                        filepath=fpath,
                        name_field='',
                        encoding='',
                        string_count=0,
                        strings_data=[],
                        is_translatable=False,
                        conn=conn,
                    )
                else:
                    with _import_lock:
                        _import_state['errors'].append(f"{fname}: {e}")
            except Exception as e:
                with _import_lock:
                    _import_state['errors'].append(f"{fname}: {e}")
            finally:
                with _import_lock:
                    _import_state['done'] += 1
                if (i + 1) % _IMPORT_COMMIT_BATCH == 0:
                    conn.commit()

    with _import_lock:
        _import_state['running'] = False


@app.route('/api/import', methods=['POST'])
def api_import():
    data = request.get_json()
    folder = data.get('folder', '').strip()
    only_english = bool(data.get('only_english', False))
    if not folder or not os.path.isdir(folder):
        return jsonify({'error': 'Pasta inválida ou não encontrada'}), 400
    with _import_lock:
        if _import_state['running']:
            return jsonify({'error': 'Importação já em andamento'}), 409
    t = threading.Thread(target=_do_import, args=(folder, only_english), daemon=True)
    t.start()
    return jsonify({'ok': True, 'message': 'Importação iniciada'})


@app.route('/api/import/files', methods=['POST'])
def api_import_files():
    if 'files' not in request.files:
        return jsonify({'error': 'Nenhum arquivo enviado'}), 400

    files = request.files.getlist('files')
    if not files or len(files) == 0:
        return jsonify({'error': 'Nenhum arquivo selecionado'}), 400

    only_english = request.form.get('only_english', 'false').lower() == 'true'

    with _import_lock:
        if _import_state['running']:
            return jsonify({'error': 'Importação já em andamento'}), 409

    # Create a temporary directory to store uploaded files
    temp_folder = tempfile.mkdtemp()

    # Save all uploaded files to temp folder
    for file in files:
        if file.filename.endswith('.tr2'):
            secure_name = secure_filename(file.filename)
            file.save(os.path.join(temp_folder, secure_name))

    # Start import from temp folder
    t = threading.Thread(target=_do_import, args=(temp_folder, only_english), daemon=True)
    t.start()
    return jsonify({'ok': True, 'message': 'Importação iniciada'})


@app.route('/api/import/status')
def api_import_status():
    with _import_lock:
        return jsonify(dict(_import_state))


# ── Export a single translated .tr2 ──────────────────────────────────────────

@app.route('/api/files/<int:file_id>/export')
def api_export_file(file_id):
    file_info = db.get_file_by_id(file_id)
    if not file_info:
        return jsonify({'error': 'Arquivo não encontrado'}), 404
    if not db.is_file_reviewed(file_id):
        return jsonify({'error': 'Arquivo precisa estar revisado para exportar'}), 400

    if file_info['file_kind'] in ('gecv_str', 'gecv_title'):
        return _export_gecv_file(file_info)
    if file_info['file_kind'] == 'exe_str':
        return jsonify({'error': 'Texto do GER.exe é aplicado direto no jogo: python main.py exe-apply <GER.exe>'}), 400

    strings = db.get_file_strings(file_id)
    translated_by_index = {s['string_index']: s['translated'] for s in strings}

    original_path = file_info['filepath']
    if not os.path.exists(original_path):
        return jsonify({'error': f"Arquivo original não encontrado: {original_path}"}), 404

    # Re-parse the original to get authoritative column_id/cell_index per
    # string (not stored in the DB) — the flat 'id' order matches the
    # DB's string_index because both come from the same parse_tr2() call
    # order at import time.
    from tr2_parser import parse_tr2 as _parse
    try:
        orig_parsed = _parse(original_path)
    except Exception as e:
        return jsonify({'error': f"Erro ao re-parsear original: {e}"}), 500

    json_data = {
        'metadata': orig_parsed['metadata'],
        'strings': [
            {
                'id': s['id'],
                'column_id': s['column_id'],
                'cell_index': s['cell_index'],
                'original': s['original'],
                'translated': translated_by_index.get(s['id'], ''),
                'encoding': s['encoding'],
                'size_original': s['size_original'],
            }
            for s in orig_parsed['strings']
        ],
    }

    with tempfile.NamedTemporaryFile(suffix='.json', delete=False, mode='w', encoding='utf-8') as jf:
        json.dump(json_data, jf, ensure_ascii=False)
        json_tmp = jf.name

    out_name = file_info['filename']
    with tempfile.NamedTemporaryFile(suffix='.tr2', delete=False) as tf:
        out_tmp = tf.name

    try:
        inject_tr2(json_tmp, original_path, out_tmp)
    except Exception as e:
        os.unlink(json_tmp)
        return jsonify({'error': str(e)}), 500
    finally:
        os.unlink(json_tmp)

    return send_file(out_tmp, as_attachment=True, download_name=out_name, mimetype='application/octet-stream')


def _export_gecv_file(file_info):
    strings = db.get_file_strings(file_info['id'])
    if file_info['file_kind'] == 'gecv_title':
        text = strings[0]['translated'] or strings[0]['original'] or strings[0]['original_zh'] or ''
        with tempfile.NamedTemporaryFile(suffix='.bin', delete=False) as tf:
            out_tmp = tf.name
        gecv_str_parser.build_gecv_title(text, out_tmp)
        return send_file(out_tmp, as_attachment=True, download_name='GECV_TITLE.bin', mimetype='application/octet-stream')

    entries = [
        {
            'address': s['address'],
            'original': s['translated'] or s['original'] or s['original_zh'] or '',
            'translated': '',
        }
        for s in strings
    ]
    with tempfile.NamedTemporaryFile(suffix='.bin', delete=False) as tf:
        out_tmp = tf.name
    gecv_str_parser.build_gecv_str(entries, out_tmp)
    return send_file(out_tmp, as_attachment=True, download_name='GECV_STR.bin', mimetype='application/octet-stream')


# ── GECV_STR.bin / GECV_TITLE.bin import ─────────────────────────────────────

@app.route('/api/gecv/import', methods=['POST'])
def api_gecv_import():
    data = request.get_json()
    str_path = (data.get('str_path') or '').strip()
    title_path = (data.get('title_path') or '').strip()
    if not str_path and not title_path:
        return jsonify({'error': 'Informe ao menos um dos dois caminhos'}), 400

    imported = []
    try:
        if str_path:
            if not os.path.isfile(str_path):
                return jsonify({'error': f'Arquivo não encontrado: {str_path}'}), 400
            parsed = gecv_str_parser.parse_gecv_str(str_path)
            db.upsert_gecv_file(os.path.basename(str_path), str_path, 'gecv_str', parsed['strings'])
            imported.append({'kind': 'gecv_str', 'count': parsed['metadata']['string_count']})
        if title_path:
            if not os.path.isfile(title_path):
                return jsonify({'error': f'Arquivo não encontrado: {title_path}'}), 400
            parsed = gecv_str_parser.parse_gecv_title(title_path)
            db.upsert_gecv_file(os.path.basename(title_path), title_path, 'gecv_title', parsed['strings'])
            imported.append({'kind': 'gecv_title', 'count': 1})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

    return jsonify({'ok': True, 'imported': imported, 'stats': db.get_stats(_req_kinds())})


@app.route('/api/gecv/harvest-import', methods=['POST'])
def api_gecv_harvest_import():
    """Apply a gecv_harvester.py checkpoint (address -> English text) onto
    the already-imported gecv_str file, filling in 'original' where still
    blank."""
    data = request.get_json()
    checkpoint_path = (data.get('checkpoint_path') or '').strip()
    if not checkpoint_path or not os.path.isfile(checkpoint_path):
        return jsonify({'error': 'Checkpoint não encontrado'}), 400

    files, _ = db.get_files(file_kind='gecv_str', only_translatable=False, per_page=1)
    if not files:
        return jsonify({'error': 'Nenhum GECV_STR.bin importado ainda — importe primeiro'}), 400

    with open(checkpoint_path, encoding='utf-8') as f:
        checkpoint = json.load(f)

    updated = db.apply_harvested_originals(files[0]['id'], checkpoint)
    return jsonify({'ok': True, 'updated': updated, 'stats': db.get_stats(_req_kinds())})


@app.route('/api/browse/gecv-str-open')
def api_browse_gecv_str_open():
    path = _native_dialog(
        'open', title='Selecione o GECV_STR.bin',
        filetypes=[('GECV_STR.bin', 'GECV_STR.bin'), ('Todos os arquivos', '*.*')],
    )
    return jsonify({'path': path})


@app.route('/api/browse/gecv-title-open')
def api_browse_gecv_title_open():
    path = _native_dialog(
        'open', title='Selecione o GECV_TITLE.bin',
        filetypes=[('GECV_TITLE.bin', 'GECV_TITLE.bin'), ('Todos os arquivos', '*.*')],
    )
    return jsonify({'path': path})


@app.route('/api/browse/mod-source-folder')
def api_browse_mod_source_folder():
    path = _native_dialog('dir', title='Selecione a pasta do mod chinês (dinput8.dll, CE_DATA, ...)')
    return jsonify({'path': path})


@app.route('/api/browse/checkpoint-open')
def api_browse_checkpoint_open():
    path = _native_dialog(
        'open', title='Selecione o checkpoint do harvester',
        filetypes=[('JSON', '*.json'), ('Todos os arquivos', '*.*')],
    )
    return jsonify({'path': path})


# ── Package: assemble the final drop-in mod folder ───────────────────────────

_package_state = {'running': False, 'phase': '', 'done': 0, 'total': 0, 'errors': [], 'warnings': []}
_package_lock = threading.Lock()


def _do_package(mod_source_dir, output_dir):
    global _package_state

    def progress_cb(done, total):
        with _package_lock:
            _package_state['done'] = done
            _package_state['total'] = total

    try:
        summary = packager.build_package(mod_source_dir, output_dir, progress_cb=progress_cb)
        with _package_lock:
            _package_state['copied'] = summary['copied']
            _package_state['generated'] = summary['generated']
            _package_state['warnings'] = summary['warnings']
    except Exception as e:
        with _package_lock:
            _package_state['errors'].append(str(e))
    finally:
        with _package_lock:
            _package_state['running'] = False


@app.route('/api/package', methods=['POST'])
def api_package():
    data = request.get_json()
    mod_source_dir = (data.get('mod_source_dir') or '').strip()
    output_dir = (data.get('output_dir') or '').strip()
    if not mod_source_dir or not os.path.isdir(mod_source_dir):
        return jsonify({'error': 'Pasta do mod inválida ou não encontrada'}), 400
    if not output_dir:
        return jsonify({'error': 'Pasta de saída não informada'}), 400
    with _package_lock:
        if _package_state['running']:
            return jsonify({'error': 'Empacotamento já em andamento'}), 409
        _package_state.clear()
        _package_state.update({'running': True, 'phase': 'copying', 'done': 0, 'total': 0, 'errors': [], 'warnings': []})
    t = threading.Thread(target=_do_package, args=(mod_source_dir, output_dir), daemon=True)
    t.start()
    return jsonify({'ok': True, 'message': 'Empacotamento iniciado'})


@app.route('/api/package/status')
def api_package_status():
    with _package_lock:
        return jsonify(dict(_package_state))


# ── Batch export all translated files to a folder ────────────────────────────

_export_state = {'running': False, 'done': 0, 'total': 0, 'errors': []}
_export_lock = threading.Lock()


def _do_batch_export(output_folder):
    global _export_state
    # file_kind in ('tr2', 'pres_tr2'): gecv_str/gecv_title aren't part of the
    # .qpck batch — they have their own export route and their own 'package'
    # assembly step. 'tr2' is the legacy data.qpck import; 'pres_tr2' is the
    # current bin.qpck pipeline — both share the same .tr2 injection format.
    # Only export files marked reviewed — review is a manual sign-off, not
    # gated on 100% translation (some fields are legitimately left untranslated).
    to_export, _total = db.get_files(page=1, per_page=999999,
                                      only_reviewed=True, file_kind=('tr2', 'pres_tr2'))

    with _export_lock:
        _export_state = {'running': True, 'done': 0, 'total': len(to_export), 'errors': []}

    os.makedirs(output_folder, exist_ok=True)

    for file_info in to_export:
        try:
            strings = db.get_file_strings(file_info['id'])
            translated_by_index = {s['string_index']: s['translated'] for s in strings}
            from tr2_parser import parse_tr2 as _parse
            orig_parsed = _parse(file_info['filepath'])

            json_data = {
                'metadata': {**orig_parsed['metadata'], 'filename': file_info['filename']},
                'strings': [
                    {
                        'id': s['id'],
                        'column_id': s['column_id'],
                        'cell_index': s['cell_index'],
                        'original': s['original'],
                        'translated': translated_by_index.get(s['id'], ''),
                        'encoding': s['encoding'],
                        'size_original': s['size_original'],
                    }
                    for s in orig_parsed['strings']
                ],
            }

            with tempfile.NamedTemporaryFile(suffix='.json', delete=False, mode='w', encoding='utf-8') as jf:
                json.dump(json_data, jf, ensure_ascii=False)
                json_tmp = jf.name

            out_path = os.path.join(output_folder, file_info['filename'])
            inject_tr2(json_tmp, file_info['filepath'], out_path)
            os.unlink(json_tmp)
        except Exception as e:
            with _export_lock:
                _export_state['errors'].append(f"{file_info['filename']}: {e}")
        finally:
            with _export_lock:
                _export_state['done'] += 1

    with _export_lock:
        _export_state['running'] = False


@app.route('/api/export/batch', methods=['POST'])
def api_export_batch():
    data = request.get_json()
    output_folder = data.get('output_folder', '').strip()
    if not output_folder:
        return jsonify({'error': 'Pasta de saída não informada'}), 400
    with _export_lock:
        if _export_state['running']:
            return jsonify({'error': 'Exportação já em andamento'}), 409
    t = threading.Thread(target=_do_batch_export, args=(output_folder,), daemon=True)
    t.start()
    return jsonify({'ok': True})


@app.route('/api/export/status')
def api_export_status():
    with _export_lock:
        return jsonify(dict(_export_state))


# ── .qpck extraction ──────────────────────────────────────────────────────────

_qpck_extract_state = {'running': False, 'done': 0, 'total': 0, 'errors': []}
_qpck_extract_lock = threading.Lock()


def _do_qpck_extract(qpck_path, output_dir):
    global _qpck_extract_state

    def progress_cb(done, total):
        with _qpck_extract_lock:
            _qpck_extract_state['done'] = done
            _qpck_extract_state['total'] = total

    try:
        results = qpck_extract_all(qpck_path, output_dir, progress_cb=progress_cb)
        tr2_count = sum(1 for r in results if r['extension'] == '.tr2')
        with _qpck_extract_lock:
            _qpck_extract_state['tr2_count'] = tr2_count
        # Feed extracted .tr2 straight into the translation database
        _do_import(output_dir)
    except Exception as e:
        with _qpck_extract_lock:
            _qpck_extract_state['errors'].append(str(e))
    finally:
        with _qpck_extract_lock:
            _qpck_extract_state['running'] = False


@app.route('/api/qpck/extract', methods=['POST'])
def api_qpck_extract():
    global _qpck_extract_state
    data = request.get_json()
    qpck_path = data.get('qpck_path', '').strip()
    output_dir = data.get('output_dir', '').strip()
    if not qpck_path or not os.path.isfile(qpck_path):
        return jsonify({'error': 'Arquivo .qpck inválido ou não encontrado'}), 400
    if not output_dir:
        return jsonify({'error': 'Pasta de saída não informada'}), 400
    with _qpck_extract_lock:
        if _qpck_extract_state['running']:
            return jsonify({'error': 'Extração já em andamento'}), 409
        _qpck_extract_state = {'running': True, 'done': 0, 'total': 0, 'tr2_count': 0, 'errors': []}
    t = threading.Thread(target=_do_qpck_extract, args=(qpck_path, output_dir), daemon=True)
    t.start()
    return jsonify({'ok': True, 'message': 'Extração iniciada'})


@app.route('/api/qpck/extract/status')
def api_qpck_extract_status():
    with _qpck_extract_lock:
        return jsonify(dict(_qpck_extract_state))


# ── .qpck rebuild ─────────────────────────────────────────────────────────────

_qpck_build_state = {'running': False, 'phase': '', 'done': 0, 'total': 0, 'errors': []}
_qpck_build_lock = threading.Lock()


def _do_qpck_build(extraction_dir, output_qpck):
    global _qpck_build_state

    files, _ = db.get_files(page=1, per_page=999999, only_untranslated=False, file_kind='tr2')
    candidates = [f for f in files if f['translated_count'] > 0]
    to_inject = [f for f in candidates if db.is_file_reviewed(f['id'])]
    skip_errors = [
        f"{f['filename']}: pendente de revisão"
        for f in candidates if f not in to_inject
    ]

    with _qpck_build_lock:
        _qpck_build_state = {
            'running': True, 'phase': 'injecting',
            'done': 0, 'total': len(to_inject), 'errors': list(skip_errors),
        }

    for file_info in to_inject:
        try:
            # The file must be injected in-place inside extraction_dir —
            # that's what build_qpck() below actually reads from. DB
            # filepath (e.g. a temp upload dir from a past import) is only
            # used as a fallback if no match is found in extraction_dir.
            target_path = _extracted_filename_in(
                extraction_dir, file_info['filename'], file_info['filepath']
            )
            if not os.path.exists(target_path):
                raise FileNotFoundError(
                    f"Arquivo correspondente não encontrado em {extraction_dir} "
                    f"(esperado algo como NNNNNNNN_HASH.tr2 para {file_info['filename']})"
                )

            strings = db.get_file_strings(file_info['id'])
            translated_by_index = {s['string_index']: s['translated'] for s in strings}
            orig_parsed = parse_tr2(target_path)

            json_data = {
                'metadata': {**orig_parsed['metadata'], 'filename': file_info['filename']},
                'strings': [
                    {
                        'id': s['id'],
                        'column_id': s['column_id'],
                        'cell_index': s['cell_index'],
                        'original': s['original'],
                        'translated': translated_by_index.get(s['id'], ''),
                        'encoding': s['encoding'],
                        'size_original': s['size_original'],
                    }
                    for s in orig_parsed['strings']
                ],
            }

            with tempfile.NamedTemporaryFile(suffix='.json', delete=False, mode='w', encoding='utf-8') as jf:
                json.dump(json_data, jf, ensure_ascii=False)
                json_tmp = jf.name

            inject_tr2(json_tmp, target_path, target_path)
            os.unlink(json_tmp)
        except Exception as e:
            with _qpck_build_lock:
                _qpck_build_state['errors'].append(f"{file_info['filename']}: {e}")
        finally:
            with _qpck_build_lock:
                _qpck_build_state['done'] += 1

    def progress_cb(done, total):
        with _qpck_build_lock:
            _qpck_build_state['phase'] = 'building'
            _qpck_build_state['done'] = done
            _qpck_build_state['total'] = total

    try:
        build_qpck(extraction_dir, output_qpck, progress_cb=progress_cb)
    except Exception as e:
        with _qpck_build_lock:
            _qpck_build_state['errors'].append(str(e))
    finally:
        with _qpck_build_lock:
            _qpck_build_state['running'] = False


@app.route('/api/qpck/build', methods=['POST'])
def api_qpck_build():
    data = request.get_json()
    extraction_dir = data.get('extraction_dir', '').strip()
    output_qpck = data.get('output_qpck', '').strip()
    if not extraction_dir or not os.path.isdir(extraction_dir):
        return jsonify({'error': 'Pasta de extração inválida ou não encontrada'}), 400
    if not output_qpck:
        return jsonify({'error': 'Caminho de saída do .qpck não informado'}), 400
    with _qpck_build_lock:
        if _qpck_build_state['running']:
            return jsonify({'error': 'Recompilação já em andamento'}), 409
    t = threading.Thread(target=_do_qpck_build, args=(extraction_dir, output_qpck), daemon=True)
    t.start()
    return jsonify({'ok': True, 'message': 'Recompilação iniciada'})


@app.route('/api/qpck/build/status')
def api_qpck_build_status():
    with _qpck_build_lock:
        return jsonify(dict(_qpck_build_state))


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
