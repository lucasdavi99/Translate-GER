"""
Assemble the final drop-in mod folder: the Chinese mod's proven proxy/loader
infrastructure (dinput8.dll, GECV_PROXY.ini, CE_DATA/*.dll, the non-text
GECV_BIN patches), copied verbatim, plus our own PT-BR GECV_STR.bin /
GECV_TITLE.bin generated from the database. Never touches data.qpck /
bin.qpck / bin_patch.qpck — those are a separate, unrelated flow.
"""
import os
import shutil

import db
import gecv_str_parser

# Relative to mod_source_dir / output_dir. The whole GECV_BIN folder is
# copied recursively — it holds one-off raw byte patches (bugfixes), not
# text, so there's nothing for us to translate or regenerate there.
VERBATIM_FILES = [
    'dinput8.dll',
    'GECV_PROXY.ini',
    'steam_appid.txt',
    os.path.join('CE_DATA', 'GECV_BIN.dll'),
    os.path.join('CE_DATA', 'GECV_FILE.dll'),
    os.path.join('CE_DATA', 'GECV_HELLO.bin'),
    os.path.join('CE_DATA', 'GECV_HELLO.dll'),
    os.path.join('CE_DATA', 'GECV_STR.dll'),
    os.path.join('CE_DATA', 'GECV_TITLE.dll'),
]
VERBATIM_DIRS = [
    os.path.join('CE_DATA', 'GE1', 'GECV_BIN'),
]

GECV_STR_REL = os.path.join('CE_DATA', 'GE1', 'GECV_STR.bin')
GECV_TITLE_REL = os.path.join('CE_DATA', 'GE1', 'GECV_TITLE.bin')


def build_package(mod_source_dir: str, output_dir: str, progress_cb=None) -> dict:
    """Copy VERBATIM_FILES/VERBATIM_DIRS from mod_source_dir into output_dir
    (preserving relative structure), then regenerate GECV_STR.bin/
    GECV_TITLE.bin in output_dir from the database. Returns a summary dict;
    missing verbatim items are reported as warnings, not fatal — the caller
    decides whether that's acceptable."""
    if not os.path.isdir(mod_source_dir):
        raise FileNotFoundError(f"Pasta do mod não encontrada: {mod_source_dir}")

    copied = []
    warnings = []
    total_steps = len(VERBATIM_FILES) + len(VERBATIM_DIRS) + 2  # +2 for the two generated files
    done = 0

    for rel in VERBATIM_FILES:
        src = os.path.join(mod_source_dir, rel)
        dst = os.path.join(output_dir, rel)
        if not os.path.isfile(src):
            warnings.append(f"Item ausente na pasta do mod (não copiado): {rel}")
        else:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
            copied.append(rel)
        done += 1
        if progress_cb:
            progress_cb(done, total_steps)

    for rel in VERBATIM_DIRS:
        src = os.path.join(mod_source_dir, rel)
        dst = os.path.join(output_dir, rel)
        if not os.path.isdir(src):
            warnings.append(f"Pasta ausente na pasta do mod (não copiada): {rel}")
        else:
            shutil.copytree(src, dst, dirs_exist_ok=True)
            copied.append(rel)
        done += 1
        if progress_cb:
            progress_cb(done, total_steps)

    generated = []

    str_files, _ = db.get_files(file_kind='gecv_str', only_translatable=False, per_page=1)
    if str_files:
        strings = db.get_file_strings(str_files[0]['id'])
        out_path = os.path.join(output_dir, GECV_STR_REL)
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        gecv_str_parser.build_gecv_str(_with_fallback(strings), out_path)
        generated.append(GECV_STR_REL)
    else:
        warnings.append("Nenhum GECV_STR.bin importado no banco — não foi gerado.")
    done += 1
    if progress_cb:
        progress_cb(done, total_steps)

    title_files, _ = db.get_files(file_kind='gecv_title', only_translatable=False, per_page=1)
    if title_files:
        strings = db.get_file_strings(title_files[0]['id'])
        text = _fallback_text(strings[0])
        out_path = os.path.join(output_dir, GECV_TITLE_REL)
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        gecv_str_parser.build_gecv_title(text, out_path)
        generated.append(GECV_TITLE_REL)
    else:
        warnings.append("Nenhum GECV_TITLE.bin importado no banco — não foi gerado.")
    done += 1
    if progress_cb:
        progress_cb(done, total_steps)

    return {'copied': copied, 'generated': generated, 'warnings': warnings}


def _fallback_text(s: dict) -> str:
    """translated > original (English, harvested) > original_zh (Chinese,
    last resort so an untranslated/unharvested line never ships blank)."""
    return s.get('translated') or s.get('original') or s.get('original_zh') or ''


def _with_fallback(strings: list) -> list:
    return [
        {'address': s['address'], 'original': _fallback_text(s), 'translated': ''}
        for s in strings
    ]
