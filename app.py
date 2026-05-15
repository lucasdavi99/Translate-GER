import os
import json
import threading
from flask import Flask, request, jsonify, render_template, send_file
import tempfile
from werkzeug.utils import secure_filename

import db
from tr2_parser import parse_tr2
from tr2_injector import inject_tr2

app = Flask(__name__)
app.config['JSON_AS_ASCII'] = False  # send Japanese/accented chars as-is
db.init_db()

# ── Import state (shared across requests) ────────────────────────────────────
_import_state = {'running': False, 'done': 0, 'total': 0, 'errors': []}
_import_lock = threading.Lock()


# ── Pages ─────────────────────────────────────────────────────────────────────

@app.route('/')
def index():
    return render_template('index.html')


# ── Stats ─────────────────────────────────────────────────────────────────────

@app.route('/api/stats')
def api_stats():
    return jsonify(db.get_stats())


# ── Files list ────────────────────────────────────────────────────────────────

@app.route('/api/files')
def api_files():
    page = int(request.args.get('page', 1))
    per_page = int(request.args.get('per_page', 100))
    search = request.args.get('search', '')
    only_untranslated = request.args.get('only_untranslated', 'false') == 'true'

    files, total = db.get_files(
        page=page,
        per_page=per_page,
        search=search,
        only_untranslated=only_untranslated,
    )
    return jsonify({'files': files, 'total': total, 'page': page, 'per_page': per_page})


# ── Strings for a file ────────────────────────────────────────────────────────

@app.route('/api/files/<int:file_id>/strings')
def api_strings(file_id):
    strings = db.get_file_strings(file_id)
    file_info = db.get_file_by_id(file_id)
    return jsonify({'strings': strings, 'file': file_info})


# ── Save a translation ────────────────────────────────────────────────────────

@app.route('/api/files/<int:file_id>/strings/<int:string_index>', methods=['PUT'])
def api_save_translation(file_id, string_index):
    data = request.get_json()
    translated = data.get('translated', '')
    db.update_translation(file_id, string_index, translated)
    stats = db.get_stats()
    return jsonify({'ok': True, 'stats': stats})


# ── Bulk import from folder ───────────────────────────────────────────────────

def _do_import(folder_path):
    global _import_state
    files = [f for f in os.listdir(folder_path) if f.endswith('.tr2')]
    with _import_lock:
        _import_state = {'running': True, 'done': 0, 'total': len(files), 'errors': []}

    for fname in files:
        fpath = os.path.join(folder_path, fname)
        try:
            parsed = parse_tr2(fpath)
            meta = parsed['metadata']
            db.upsert_file(
                filename=meta['filename'],
                filepath=fpath,
                name_field=meta['name_field'],
                encoding=meta['encoding'],
                string_count=meta['string_count'],
                strings_data=parsed['strings'],
                is_translatable=True,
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

    with _import_lock:
        _import_state['running'] = False


@app.route('/api/import', methods=['POST'])
def api_import():
    data = request.get_json()
    folder = data.get('folder', '').strip()
    if not folder or not os.path.isdir(folder):
        return jsonify({'error': 'Pasta inválida ou não encontrada'}), 400
    with _import_lock:
        if _import_state['running']:
            return jsonify({'error': 'Importação já em andamento'}), 409
    t = threading.Thread(target=_do_import, args=(folder,), daemon=True)
    t.start()
    return jsonify({'ok': True, 'message': 'Importação iniciada'})


@app.route('/api/import/files', methods=['POST'])
def api_import_files():
    if 'files' not in request.files:
        return jsonify({'error': 'Nenhum arquivo enviado'}), 400

    files = request.files.getlist('files')
    if not files or len(files) == 0:
        return jsonify({'error': 'Nenhum arquivo selecionado'}), 400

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
    t = threading.Thread(target=_do_import, args=(temp_folder,), daemon=True)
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

    strings = db.get_file_strings(file_id)

    # Build the JSON structure that inject_tr2 expects
    json_data = {
        'metadata': {
            'filename': file_info['filename'],
            'name_field': file_info['name_field'],
            'string_count': file_info['string_count'],
            'encoding': file_info['encoding'],
            'total_size': 0,
            'data_block_base': None,
            'data_block_size': None,
            'pointer_table_offset': None,
        },
        'strings': [
            {
                'id': s['string_index'],
                'original': s['original'],
                'translated': s['translated'],
                'encoding': file_info['encoding'],
                'size_original': len(s['original'].encode(file_info['encoding'] or 'utf-8', errors='replace')),
            }
            for s in strings
        ],
    }

    original_path = file_info['filepath']
    if not os.path.exists(original_path):
        return jsonify({'error': f"Arquivo original não encontrado: {original_path}"}), 404

    # We need pointer_table_offset from the original file
    from tr2_parser import parse_tr2 as _parse
    try:
        orig_parsed = _parse(original_path)
        json_data['metadata'].update({
            'total_size': orig_parsed['metadata']['total_size'],
            'data_block_base': orig_parsed['metadata']['data_block_base'],
            'data_block_size': orig_parsed['metadata']['data_block_size'],
            'pointer_table_offset': orig_parsed['metadata']['pointer_table_offset'],
        })
    except Exception as e:
        return jsonify({'error': f"Erro ao re-parsear original: {e}"}), 500

    with tempfile.NamedTemporaryFile(suffix='.json', delete=False, mode='w', encoding='utf-8') as jf:
        json.dump(json_data, jf, ensure_ascii=False)
        json_tmp = jf.name

    out_name = file_info['filename'].replace('.tr2', '_ptbr.tr2')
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


# ── Batch export all translated files to a folder ────────────────────────────

_export_state = {'running': False, 'done': 0, 'total': 0, 'errors': []}
_export_lock = threading.Lock()


def _do_batch_export(output_folder):
    global _export_state
    files, total = db.get_files(page=1, per_page=999999, only_untranslated=False)
    # Only export files that have at least one translation
    to_export = [f for f in files if f['translated_count'] > 0]

    with _export_lock:
        _export_state = {'running': True, 'done': 0, 'total': len(to_export), 'errors': []}

    os.makedirs(output_folder, exist_ok=True)

    for file_info in to_export:
        try:
            strings = db.get_file_strings(file_info['id'])
            from tr2_parser import parse_tr2 as _parse
            orig_parsed = _parse(file_info['filepath'])

            json_data = {
                'metadata': {**orig_parsed['metadata'], 'filename': file_info['filename']},
                'strings': [
                    {
                        'id': s['string_index'],
                        'original': s['original'],
                        'translated': s['translated'],
                        'encoding': file_info['encoding'],
                        'size_original': 0,
                    }
                    for s in strings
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


if __name__ == '__main__':
    app.run(debug=True, port=5000)
