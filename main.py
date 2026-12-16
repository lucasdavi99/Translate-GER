#!/usr/bin/env python3
import argparse
import json
import sys
import os

from tr2_parser import export_json, parse_tr2
from tr2_injector import inject_tr2, validate_injection
from validators import validate_tr2
from qpck_archive import restore_entries as qpck_restore_entries
import pres_archive
import data_archive
import kst_archive
import pstr_archive
from kst_parser import parse_kst
import exe_text
import texture_tool
import db


def cmd_extract(args):
    output = args.output or (os.path.splitext(args.input)[0] + '.json')
    try:
        result = export_json(args.input, output)
        parsed = parse_tr2(args.input)
        meta = parsed['metadata']
        print(f"Extraído: {meta['string_count']} strings → {result}")
        print(f"  Nome: {meta['name_field']}  |  Encoding: {meta['encoding']}  |  Tamanho: {meta['total_size']} bytes")
    except Exception as e:
        print(f"ERRO na extração: {e}", file=sys.stderr)
        sys.exit(1)


def cmd_inject(args):
    output = args.output or (os.path.splitext(args.original)[0] + '_traduzido.tr2')
    try:
        inject_tr2(args.json, args.original, output)
        print(f"Injeção concluída → {output}")

        if not args.no_validate:
            print("Validando arquivo gerado...")
            errors = validate_injection(args.json, output)
            if errors:
                print(f"  {len(errors)} discrepância(s) encontrada(s):")
                for e in errors:
                    print(f"    • {e}")
                sys.exit(1)
            else:
                print("  Validação OK — todas as strings conferem.")
    except Exception as e:
        print(f"ERRO na injeção: {e}", file=sys.stderr)
        sys.exit(1)


def cmd_validate(args):
    issues = validate_tr2(args.input)
    if issues:
        print(f"Arquivo: {args.input}  →  {len(issues)} problema(s):")
        for issue in issues:
            print(f"  • {issue}")
        sys.exit(1)
    else:
        print(f"Arquivo: {args.input}  →  OK")


def _progress(label):
    def cb(done, total):
        if total and (done % max(total // 20, 1) == 0 or done == total):
            print(f"  {label}: {done}/{total}", flush=True)
    return cb


def cmd_pres_extract(args):
    try:
        summary = pres_archive.extract_locale_tr2(
            args.qpck, args.output_dir, country=args.country,
            progress_cb=_progress('varrendo'),
        )
        print(f"Extraído → {args.output_dir}")
        print(f"  arquivos únicos: {summary['unique_files']}  |  ocorrências: {summary['occurrences']}")
        if summary['mismatches']:
            print(f"  ATENÇÃO: {len(summary['mismatches'])} chave(s) com conteúdo divergente entre containers")
    except Exception as e:
        print(f"ERRO na extração do .pres: {e}", file=sys.stderr)
        sys.exit(1)


def cmd_pres_import(args):
    import json as _json
    manifest = pres_archive.load_manifest(args.folder)['files']
    total = len(manifest)
    ok = skipped = 0
    print(f"Importando {total} arquivo(s)...")
    with db.get_conn() as conn:
        for i, (key, info) in enumerate(manifest.items()):
            path = os.path.join(args.folder, info['file'])
            try:
                parsed = parse_tr2(path)
            except Exception:
                skipped += 1
                continue
            meta = parsed['metadata']
            db.upsert_file(
                filename=info['file'], filepath=path, name_field=meta['name_field'],
                encoding=meta['encoding'], string_count=meta['string_count'],
                strings_data=parsed['strings'], is_translatable=True,
                file_kind='pres_tr2', conn=conn,
            )
            conn.execute(
                "UPDATE files SET inner_path=?, source_ref=? WHERE filename=?",
                (info['locale_path'], _json.dumps(info['occurrences']), info['file']),
            )
            ok += 1
            if (i + 1) % 200 == 0:
                conn.commit()
                print(f"  {i + 1}/{total}", flush=True)
    print(f"Importados: {ok}  |  sem texto traduzível: {skipped}")
    print(f"  {db.get_stats()}")


def cmd_pres_apply(args):
    import json as _json
    manifest = pres_archive.load_manifest(args.folder)['files']

    # write current translations back out to the extracted .tr2 files
    written = 0
    touched = []
    files, _ = db.get_files(page=1, per_page=999999, only_untranslated=False, file_kind='pres_tr2')
    by_name = {f['filename']: f for f in files}
    for key, info in manifest.items():
        finfo = by_name.get(info['file'])
        if not finfo or not finfo['translated_count']:
            continue
        touched.append(key)
        path = os.path.join(args.folder, info['file'])
        strings = db.get_file_strings(finfo['id'])
        translated_by_index = {s['string_index']: s['translated'] for s in strings}
        orig = parse_tr2(path)
        json_data = {
            'metadata': orig['metadata'],
            'strings': [
                {**s, 'translated': translated_by_index.get(s['id'], '')}
                for s in orig['strings']
            ],
        }
        import tempfile
        with tempfile.NamedTemporaryFile(suffix='.json', delete=False, mode='w', encoding='utf-8') as jf:
            _json.dump(json_data, jf, ensure_ascii=False)
            tmp = jf.name
        inject_tr2(tmp, path, path)
        os.unlink(tmp)
        written += 1

    if not touched and not args.all:
        print("Nenhum arquivo com tradução — nada a aplicar. (--all força reescrever tudo.)")
        return

    # Only rewrite containers that actually changed. patch_entries appends, so
    # rewriting all 1523 containers each run grew bin.qpck by ~1.8 GB per pass.
    keys = None if args.all else touched
    print(f"{written} arquivo(s) com tradução regravados; aplicando no {os.path.basename(args.qpck)}...")
    result = pres_archive.apply_locale_tr2(
        args.qpck, args.folder, keys=keys, progress_cb=_progress('aplicando'))
    undo_path = args.undo or (args.folder + os.sep + 'undo_bin.json')
    with open(undo_path, 'w', encoding='utf-8') as f:
        _json.dump(result['undo'], f)
    print(f"Aplicado: {result['containers']} container(es) | undo → {undo_path}")
    for err in result['errors'][:10]:
        print(f"  ERRO: {err}")


def cmd_pres_revert(args):
    import json as _json
    with open(args.undo, encoding='utf-8') as f:
        undo = _json.load(f)
    n = qpck_restore_entries(args.qpck, undo)
    print(f"Revertidas {n} entrada(s) em {args.qpck}")


def cmd_pres_tex_export(args):
    import pres_textures
    try:
        info = pres_textures.export_png(args.qpck, args.nome, args.png)
    except Exception as e:
        print(f"ERRO: {e}", file=sys.stderr)
        sys.exit(1)
    print(f"{args.nome} → {args.png}  ({info['width']}x{info['height']})")


def cmd_reuse(args):
    import reuse
    kinds = [k.strip() for k in args.tipos.split(',') if k.strip()]
    bad = [k for k in kinds if k not in reuse.GROUP]
    if bad:
        print(f"Tipo(s) desconhecido(s): {', '.join(bad)} (opções: {', '.join(reuse.GROUP)})", file=sys.stderr)
        sys.exit(1)
    try:
        r = reuse.reuse(args.origem, kinds, extra_check=reuse.DEFAULT_CHECKS, kst_limits_file=args.limites)
    except ValueError as e:
        print(f"ERRO: {e}", file=sys.stderr)
        sys.exit(1)
    for k, v in r.items():
        print(f"  {k}: {v['copied']} linha(s) copiadas em {v['files']} arquivo(s); {v['skipped']} recusada(s)")


def cmd_kst_limits(args):
    import json
    import kst_limits
    limits = kst_limits.compute_limits(args.qpck, args.folder)
    out = os.path.join(args.folder, kst_archive.LIMITS_NAME)
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(limits, f)
    print(f"Limites gravados em {out}: {', '.join(f'{k} ({len(v)})' for k, v in limits.items())}")


def cmd_kst_extract(args):
    try:
        r = kst_archive.extract(args.qpck, args.output_dir, country=args.country,
                                progress_cb=_progress('varrendo'))
    except Exception as e:
        print(f"ERRO na extração dos .kst: {e}", file=sys.stderr)
        sys.exit(1)
    print(f"Extraído → {args.output_dir}")
    print(f"  tabelas: {r['tables']}  |  ocorrências: {r['occurrences']}")
    if not args.sem_avulsas:
        try:
            found = kst_archive.add_standalone(args.qpck, args.output_dir)
        except Exception as e:
            print(f"ERRO ao localizar os .kst avulsos: {e}", file=sys.stderr)
            sys.exit(1)
        print(f"  entradas avulsas: {', '.join(f'{k}={v}' for k, v in sorted(found.items()))}")
    if r['skipped']:
        print(f"  sem texto legível (ignoradas): {', '.join(r['skipped'])}")


def cmd_kst_import(args):
    manifest = kst_archive.load_manifest(args.folder)
    with db.get_conn() as conn:
        for key, info in manifest.items():
            path = os.path.join(args.folder, info['file'])
            with open(path, 'rb') as f:
                parsed = parse_kst(f.read())
            strings = [{'id': i, 'original': s['text']} for i, s in enumerate(parsed['strings'])]
            db.upsert_file(
                filename=info['file'], filepath=path, name_field=key, encoding='UTF-8',
                string_count=len(strings), strings_data=strings, is_translatable=True,
                file_kind='kst', conn=conn,
            )
            conn.execute("UPDATE files SET inner_path=?, source_ref=? WHERE filename=?",
                         (info['locale_path'], json.dumps(info['occurrences']), info['file']))
            print(f"  {info['file']}: {len(strings)} strings")
    print(f"  {db.get_stats()}")


def cmd_kst_apply(args):
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        r = kst_archive.translated_files(args.folder, tmp, require_review=not args.sem_revisao)
        for name in r['pending']:
            print(f"  PENDENTE DE REVISÃO: {name}")
        for p in r['problems']:
            print(f"  REJEITADO: {p}")
        if not r['manifest']:
            print("Nenhuma tabela .kst traduzida e revisada — nada a aplicar.")
            return
        result = kst_archive.apply(args.qpck, tmp, progress_cb=_progress('aplicando'))
    undo_path = args.undo or os.path.join(args.folder, 'undo_kst.json')
    with open(undo_path, 'w', encoding='utf-8') as f:
        json.dump(result['undo'], f)
    print(f"Aplicado: {result['files']} tabela(s) em {result['containers']} container(es) | undo → {undo_path}")
    for err in result['errors'][:10]:
        print(f"  ERRO: {err}")


def cmd_kst_revert(args):
    with open(args.undo, encoding='utf-8') as f:
        undo = json.load(f)
    n = qpck_restore_entries(args.qpck, undo)
    print(f"Revertidas {n} entrada(s) em {args.qpck}")


def cmd_pstr_extract(args):
    r = pstr_archive.extract(args.qpck, args.output_dir, progress_cb=_progress('varrendo'))
    print(f"Falas distintas: {r['strings']}  |  ocorrências (containers): {r['occurrences']}")


def cmd_pstr_import(args):
    import re
    items = pstr_archive.load_manifest(args.folder)
    groups = {}
    for it in items:
        owner = re.sub(r'[^A-Za-z0-9_]+', '_', it['owner'] or 'sem_dono')
        groups.setdefault(owner, []).append(it)
    with db.get_conn() as conn:
        for owner, lst in groups.items():
            fname = f'pstr-{owner}.pstr'
            strings = [{'id': n, 'original': it['text']} for n, it in enumerate(lst)]
            for n, it in enumerate(lst):
                it['file'], it['index'] = fname, n
            db.upsert_file(filename=fname, filepath=os.path.join(args.folder, pstr_archive.MANIFEST_NAME),
                           name_field='String_str', encoding='UTF-8', string_count=len(strings),
                           strings_data=strings, is_translatable=True, file_kind='pstr', conn=conn)
    with open(os.path.join(args.folder, pstr_archive.MANIFEST_NAME), 'w', encoding='utf-8') as f:
        json.dump({'strings': items}, f, ensure_ascii=False)
    print(f"{len(items)} falas importadas em {len(groups)} arquivos (um por personagem)")
    print(f"  {db.get_stats()}")


def cmd_pstr_load(args):
    """Grava no banco as traduções de um JSON {id: texto} (ids de pstr.json)."""
    items = {it['id']: it for it in pstr_archive.load_manifest(args.folder)}
    with open(args.json, encoding='utf-8') as f:
        translations = {int(k): v for k, v in json.load(f).items()}
    n = bad = 0
    files = set()
    with db.get_conn() as conn:
        for i, text in translations.items():
            it = items.get(i)
            if not it or pstr_archive.problems(text):
                bad += 1
                continue
            conn.execute("""UPDATE strings SET translated=?, updated_at=datetime('now')
                            WHERE string_index=? AND file_id=(SELECT id FROM files WHERE filename=?)""",
                         (text, it['index'], it['file']))
            files.add(it['file'])
            n += 1
        for fn in files:
            fid = conn.execute("SELECT id FROM files WHERE filename=?", (fn,)).fetchone()['id']
            db._update_translated_count(conn, fid)
            if args.revisado:
                conn.execute("UPDATE files SET reviewed=1 WHERE id=?", (fid,))
    print(f"{n} fala(s) gravadas em {len(files)} arquivo(s); {bad} ignorada(s) (limite/ID)")


def cmd_data_extract(args):
    try:
        r = data_archive.extract(args.qpck, args.output_dir, progress_cb=_progress('varrendo'))
        print(f"Extraído(s) {r['tables']} tabela(s) → {args.output_dir}")
    except Exception as e:
        print(f"ERRO na extração: {e}", file=sys.stderr)
        sys.exit(1)


def cmd_data_import(args):
    manifest = data_archive.load_manifest(args.folder)
    ok = 0
    with db.get_conn() as conn:
        for key, info in manifest.items():
            path = os.path.join(args.folder, info['file'])
            parsed = parse_tr2(path)
            meta = parsed['metadata']
            db.upsert_file(
                filename=info['file'], filepath=path, name_field=meta['name_field'],
                encoding=meta['encoding'], string_count=meta['string_count'],
                strings_data=parsed['strings'], is_translatable=True,
                file_kind='data_tr2', conn=conn,
            )
            conn.execute("UPDATE files SET source_ref=? WHERE filename=?",
                        (json.dumps({'qpck_index': info['qpck_index']}), info['file']))
            ok += 1
    print(f"Importadas {ok} tabela(s) de item/enciclopédia")
    print(f"  {db.get_stats()}")


def cmd_data_apply(args):
    result = data_archive.apply_from_db(args.qpck, args.folder,
                                        require_review=not args.sem_revisao,
                                        progress_cb=_progress('aplicando'))
    for name in result['pending']:
        print(f"  PENDENTE DE REVISÃO: {name}")
    for r in result['rejected']:
        print(f"  REJEITADO: {r}")
    if not result['files']:
        print("Nenhuma tabela traduzida e revisada — nada a aplicar.")
        return
    print(f"Aplicado: {result['files']} tabela(s) | undo → {result['undo_path']}")


def cmd_data_revert(args):
    with open(args.undo, encoding='utf-8') as f:
        undo = json.load(f)
    from qpck_archive import restore_entries
    n = restore_entries(args.qpck, undo)
    print(f"Revertidas {n} tabela(s) em {args.qpck}")


def cmd_exe_import(args):
    n = exe_text.import_to_db(args.exe)
    print(f"Importadas {n} linha(s) de texto do executável ({exe_text.DB_FILENAME})")
    print(f"  {db.get_stats(db.source_kinds('exe'))}")


def cmd_exe_apply(args):
    if args.marcar:
        try:
            n = exe_text.apply_markers(args.exe)
        except (ValueError, PermissionError) as e:
            print(f"ERRO: {e}", file=sys.stderr)
            sys.exit(1)
        print(f"Diagnóstico: {n} linha(s) marcadas com '#número' no {args.exe} "
              f"(desfaça com exe-revert ou rodando exe-apply sem --marcar)")
        return
    try:
        result = exe_text.apply_from_db(args.exe, require_review=not args.sem_revisao)
    except (ValueError, PermissionError, FileNotFoundError) as e:
        print(f"ERRO: {e}", file=sys.stderr)
        sys.exit(1)
    if result['pending']:
        print("Texto do executável ainda não marcado como revisado — nada aplicado "
              "(use --sem-revisao para aplicar mesmo assim).")
        return
    for r in result['rejected']:
        print(f"  REJEITADO: {r}")
    print(f"Aplicado: {result['patched']} entrada(s) no {args.exe} | original -> {result['backup']}")


def cmd_exe_revert(args):
    try:
        exe_text.revert(args.exe)
    except (PermissionError, FileNotFoundError) as e:
        print(f"ERRO: {e}", file=sys.stderr)
        sys.exit(1)
    print(f"Restaurado o executável original em {args.exe}")


def cmd_tex_export(args):
    info = texture_tool.export_png(args.qpck, args.index, args.png)
    print(f"Exportado: entrada {args.index} -> {args.png} "
          f"({info['width']}x{info['height']}, {info['mips']} mipmaps)")


def cmd_tex_import(args):
    undo = args.undo or os.path.join(os.path.dirname(os.path.abspath(args.qpck)), 'undo_textures.json')
    try:
        r = texture_tool.import_png(args.qpck, args.index, args.png, undo)
    except (ValueError, IndexError, PermissionError) as e:
        print(f"ERRO: {e}", file=sys.stderr)
        sys.exit(1)
    print(f"Textura {args.index} substituída por {args.png} | undo -> {r['undo']}")


def cmd_tex_revert(args):
    n = texture_tool.revert(args.qpck, args.undo, args.index)
    print(f"Revertida(s) {n} textura(s) em {args.qpck}")


def cmd_export_mod(args):
    import mod_export
    try:
        r = mod_export.export_mod(args.pasta_jogo, args.saida, args.versao,
                                  progress_cb=_progress('exportando'))
    except (ValueError, FileNotFoundError) as e:
        print(f"ERRO: {e}", file=sys.stderr)
        sys.exit(1)
    print(f"\nMod exportado em {r['pasta']}")
    for part, info in r['partes'].items():
        print(f"  {part}: {info}")
    for p in r['problemas']:
        print(f"  FICOU DE FORA: {p}")


def cmd_verify(args):
    from validators import validate_folder, verify_roundtrip, check_structure
    if os.path.isfile(args.target):
        issues = check_structure(args.target) + verify_roundtrip(args.target)
        if issues:
            print(f"FALHOU: {args.target}")
            for i in issues:
                print(f"  {i}")
            sys.exit(1)
        print(f"OK (round-trip byte a byte): {args.target}")
        return

    r = validate_folder(args.target, progress_cb=_progress('verificando'))
    print(f"\nVerificação de integridade: {r['ok']}/{r['total']} arquivos reproduzem byte a byte")
    if r['failed']:
        print(f"  {len(r['failed'])} PROBLEMA(S):")
        for name, issues in list(r['failed'].items())[:20]:
            print(f"   - {name}")
            for i in issues:
                print(f"       {i}")
        sys.exit(1)
    print("  Nenhum problema estrutural encontrado.")


def cmd_mt_run(args):
    import mt_deepl
    file_id = None
    if args.file:
        files, _ = db.get_files(search=args.file, only_translatable=False, per_page=5)
        if not files:
            print(f"ERRO: nenhum arquivo casa com {args.file!r}", file=sys.stderr)
            sys.exit(1)
        if len(files) > 1:
            print(f"{len(files)} arquivos casam com {args.file!r} — seja mais específico:", file=sys.stderr)
            for f in files[:5]:
                print(f"  {f['filename']}", file=sys.stderr)
            sys.exit(1)
        file_id = files[0]['id']
        print(f"Escopo: {files[0]['filename']}")

    usage = db.get_mt_usage()
    print(f"Já traduzido em {usage['month']}: {usage['chars']:,} caracteres ({usage['strings']:,} strings)")

    try:
        stats = mt_deepl.run(
            limit=args.limit, char_budget=args.chars, dry_run=args.dry_run,
            file_id=file_id, progress_cb=_progress('traduzindo'),
        )
    except Exception as e:
        print(f"ERRO na tradução automática: {e}", file=sys.stderr)
        sys.exit(1)
    modo = ' (simulação)' if args.dry_run else ''
    print(f"Tradução automática concluída{modo}:")
    print(f"  strings enviadas: {stats['sent']}  |  caracteres: {stats['chars']:,}")
    print(f"  ocorrências preenchidas no banco: {stats['applied']}")
    print(f"  puladas (identificadores/vazias): {stats['skipped']}")
    if stats['stopped_on_quota']:
        print("  PAROU na cota — rode de novo depois para continuar de onde parou.")
    depois = db.get_mt_usage()
    print(f"  total no mês {depois['month']}: {depois['chars']:,} caracteres")


def cmd_qpck_compact(args):
    from qpck_archive import compact_qpck
    r = compact_qpck(args.qpck, args.output, progress_cb=_progress('compactando'))
    print(f"Compactado: {r['file_count']} arquivo(s)")
    print(f"  {r['old_size']} → {r['new_size']} bytes (liberado: {r['reclaimed']})")


def build_parser():
    parser = argparse.ArgumentParser(
        prog='main.py',
        description='Ferramentas de tradução PT-BR – God Eater Resurrection e God Eater 2 Rage Burst',
    )
    parser.add_argument('--jogo', choices=['ger', 'ge2rb'],
                        help='Jogo em tradução (padrão: TRANSLATE_GAME ou ger); cada jogo usa seu próprio banco')
    sub = parser.add_subparsers(dest='command', required=True)

    # extract
    p_extract = sub.add_parser('extract', help='Extrair strings de um .tr2 para JSON')
    p_extract.add_argument('input', help='Arquivo .tr2 de entrada')
    p_extract.add_argument('output', nargs='?', help='Arquivo JSON de saída (padrão: mesmo nome do .tr2)')
    p_extract.set_defaults(func=cmd_extract)

    # inject
    p_inject = sub.add_parser('inject', help='Injetar traduções de um JSON em um .tr2')
    p_inject.add_argument('json', help='Arquivo JSON com traduções')
    p_inject.add_argument('original', help='Arquivo .tr2 original (para preservar header)')
    p_inject.add_argument('output', nargs='?', help='Arquivo .tr2 de saída (padrão: <original>_traduzido.tr2)')
    p_inject.add_argument('--no-validate', action='store_true', help='Pular validação pós-injeção')
    p_inject.set_defaults(func=cmd_inject)

    # validate
    p_val = sub.add_parser('validate', help='Validar estrutura de um arquivo .tr2')
    p_val.add_argument('input', help='Arquivo .tr2 a validar')
    p_val.set_defaults(func=cmd_validate)

    # ── pipeline .pres (bin.qpck) — é aqui que vive o texto real do jogo ──
    p_px = sub.add_parser('pres-extract', help='Extrair os .tr2 de idioma de dentro do bin.qpck')
    p_px.add_argument('qpck', help='Caminho do bin.qpck')
    p_px.add_argument('output_dir', help='Pasta de saída (um .tr2 por tabela + manifest.json)')
    p_px.add_argument('--country', type=int, default=0, help='Bloco de idioma (0=en, padrão)')
    p_px.set_defaults(func=cmd_pres_extract)

    p_pi = sub.add_parser('pres-import', help='Importar para o banco os .tr2 extraídos do bin.qpck')
    p_pi.add_argument('folder', help='Pasta gerada por pres-extract')
    p_pi.set_defaults(func=cmd_pres_import)

    p_pa = sub.add_parser('pres-apply', help='Gravar as traduções do banco de volta no bin.qpck')
    p_pa.add_argument('qpck', help='Caminho do bin.qpck')
    p_pa.add_argument('folder', help='Pasta gerada por pres-extract')
    p_pa.add_argument('--undo', help='Onde salvar o manifesto de reversão')
    p_pa.add_argument('--all', action='store_true',
                      help='Reescrever todos os containers, inclusive sem tradução (teste estrutural)')
    p_pa.set_defaults(func=cmd_pres_apply)

    p_pr = sub.add_parser('pres-revert', help='Desfazer um pres-apply usando o manifesto de undo')
    p_pr.add_argument('qpck', help='Caminho do bin.qpck')
    p_pr.add_argument('undo', help='Arquivo undo_bin.json')
    p_pr.set_defaults(func=cmd_pres_revert)

    # ── .kst (bin.qpck): missões, habilidades e descrições de itens ──
    p_kx = sub.add_parser('kst-extract', help='Extrair os .kst com texto de dentro do bin.qpck')
    p_kx.add_argument('qpck', help='Caminho do bin.qpck')
    p_kx.add_argument('output_dir', help='Pasta de saída (um .kst por tabela + manifest.json)')
    p_kx.add_argument('--country', type=int, default=0, help='Bloco de idioma (0=en, padrão)')
    p_kx.add_argument('--sem-avulsas', action='store_true',
                      help='Não procurar as entradas .kst avulsas do bin.qpck (mission, names...)')
    p_kx.set_defaults(func=cmd_kst_extract)

    p_kl = sub.add_parser('kst-limits', help='Calcular os limites de tamanho dos .kst (compara com os outros idiomas) e gravar limites.json')
    p_kl.add_argument('qpck', help='Caminho do bin.qpck')
    p_kl.add_argument('folder', help='Pasta do kst-extract (inglês)')
    p_kl.set_defaults(func=cmd_kst_limits)

    p_ki = sub.add_parser('kst-import', help='Importar para o banco os .kst extraídos')
    p_ki.add_argument('folder', help='Pasta gerada por kst-extract')
    p_ki.set_defaults(func=cmd_kst_import)

    p_ka = sub.add_parser('kst-apply', help='Gravar as traduções .kst do banco no bin.qpck')
    p_ka.add_argument('qpck', help='Caminho do bin.qpck')
    p_ka.add_argument('folder', help='Pasta gerada por kst-extract')
    p_ka.add_argument('--undo', help='Onde salvar o manifesto de reversão')
    p_ka.add_argument('--sem-revisao', action='store_true',
                      help='Aplicar também tabelas traduzidas ainda não revisadas')
    p_ka.set_defaults(func=cmd_kst_apply)

    p_kr = sub.add_parser('kst-revert', help='Desfazer um kst-apply usando o manifesto de undo')
    p_kr.add_argument('qpck', help='Caminho do bin.qpck')
    p_kr.add_argument('undo', help='Arquivo undo_kst.json')
    p_kr.set_defaults(func=cmd_kst_revert)

    # ── falas de missão (legendas de voz): String_str dentro dos .pres ──
    p_sx = sub.add_parser('pstr-extract', help='Extrair as falas de missão (String_str) do bin.qpck')
    p_sx.add_argument('qpck', help='Caminho do bin.qpck')
    p_sx.add_argument('output_dir', help='Pasta de saída (pstr.json)')
    p_sx.set_defaults(func=cmd_pstr_extract)

    p_si = sub.add_parser('pstr-import', help='Importar as falas no banco (um arquivo por personagem)')
    p_si.add_argument('folder', help='Pasta gerada por pstr-extract')
    p_si.set_defaults(func=cmd_pstr_import)

    p_sl = sub.add_parser('pstr-load', help='Gravar no banco as traduções das falas (JSON {id: texto})')
    p_sl.add_argument('folder', help='Pasta gerada por pstr-extract')
    p_sl.add_argument('json', help='Arquivo JSON com as traduções')
    p_sl.add_argument('--revisado', action='store_true', help='Marcar os arquivos como revisados')
    p_sl.set_defaults(func=cmd_pstr_load)

    # ── data.qpck: itens/armas (showpiece) e enciclopédia (norn_topic) ──
    p_dx = sub.add_parser('data-extract', help='Extrair as tabelas de item/enciclopédia lidas direto do data.qpck')
    p_dx.add_argument('qpck', help='Caminho do data.qpck')
    p_dx.add_argument('output_dir', help='Pasta de saída')
    p_dx.set_defaults(func=cmd_data_extract)

    p_di = sub.add_parser('data-import', help='Importar para o banco as tabelas extraídas do data.qpck')
    p_di.add_argument('folder', help='Pasta gerada por data-extract')
    p_di.set_defaults(func=cmd_data_import)

    p_da = sub.add_parser('data-apply', help='Gravar as traduções do banco de volta no data.qpck')
    p_da.add_argument('qpck', help='Caminho do data.qpck')
    p_da.add_argument('folder', help='Pasta gerada por data-extract')
    p_da.add_argument('--sem-revisao', action='store_true',
                      help='Aplicar também tabelas traduzidas ainda não marcadas como revisadas')
    p_da.set_defaults(func=cmd_data_apply)

    p_dr = sub.add_parser('data-revert', help='Desfazer um data-apply usando o manifesto de undo')
    p_dr.add_argument('qpck', help='Caminho do data.qpck')
    p_dr.add_argument('undo', help='Arquivo undo_data.json')
    p_dr.set_defaults(func=cmd_data_revert)

    # ── GER.exe: texto embutido no executável (menu inicial, opções, dicas) ──
    p_ei = sub.add_parser('exe-import', help='Importar para o banco o texto embutido no GER.exe')
    p_ei.add_argument('exe', help='Caminho do GER.exe')
    p_ei.set_defaults(func=cmd_exe_import)

    p_ea = sub.add_parser('exe-apply', help='Gravar as traduções do banco direto no GER.exe (sem o mod chinês)')
    p_ea.add_argument('exe', help='Caminho do GER.exe (o original é guardado como GER.exe.orig)')
    p_ea.add_argument('--sem-revisao', action='store_true',
                      help='Aplicar mesmo sem o arquivo estar marcado como revisado')
    p_ea.add_argument('--marcar', action='store_true',
                      help='Diagnóstico: prefixar cada linha com seu número (#123) para ver no jogo o que vem do exe')
    p_ea.set_defaults(func=cmd_exe_apply)

    p_er = sub.add_parser('exe-revert', help='Restaurar o GER.exe original a partir do GER.exe.orig')
    p_er.add_argument('exe', help='Caminho do GER.exe')
    p_er.set_defaults(func=cmd_exe_revert)

    # ── Texturas com texto (menu inicial, opções) no bin.qpck ──
    p_tx = sub.add_parser('tex-export', help='Exportar uma textura do bin.qpck para PNG (18575 = menu principal, 20593 = opções)')
    p_tx.add_argument('qpck', help='Caminho do bin.qpck')
    p_tx.add_argument('index', type=int, help='Índice da entrada no bin.qpck')
    p_tx.add_argument('png', help='PNG de saída')
    p_tx.set_defaults(func=cmd_tex_export)

    p_ti = sub.add_parser('tex-import', help='Gravar um PNG editado (mesmo tamanho) de volta como textura no bin.qpck')
    p_ti.add_argument('qpck', help='Caminho do bin.qpck')
    p_ti.add_argument('index', type=int, help='Índice da entrada no bin.qpck')
    p_ti.add_argument('png', help='PNG editado')
    p_ti.add_argument('--undo', help='Arquivo de undo (padrão: undo_textures.json ao lado do bin.qpck)')
    p_ti.set_defaults(func=cmd_tex_import)

    p_tr = sub.add_parser('tex-revert', help='Restaurar texturas originais usando o arquivo de undo')
    p_tr.add_argument('qpck', help='Caminho do bin.qpck')
    p_tr.add_argument('undo', help='Arquivo undo_textures.json')
    p_tr.add_argument('--index', type=int, help='Reverter só esta entrada')
    p_tr.set_defaults(func=cmd_tex_revert)

    p_em = sub.add_parser('export-mod', help='Gerar a pasta dados/ do mod distribuível (só traduções revisadas)')
    p_em.add_argument('pasta_jogo', help='Pasta do jogo (lê GER.exe.orig, bin.qpck, data.qpck)')
    p_em.add_argument('saida', help='Pasta do mod (dados/ é criada dentro dela)')
    p_em.add_argument('--versao', default='0.1', help='Versão do mod (padrão 0.1)')
    p_em.set_defaults(func=cmd_export_mod)

    p_vf = sub.add_parser('verify', help='Conferir round-trip byte a byte de um .tr2 ou de uma pasta inteira')
    p_vf.add_argument('target', help='Arquivo .tr2 ou pasta com os .tr2 extraídos')
    p_vf.set_defaults(func=cmd_verify)

    p_mt = sub.add_parser('mt-run', help='Traduzir automaticamente (DeepL free) as strings pendentes')
    p_mt.add_argument('--file', help='Traduzir apenas um arquivo (trecho do nome)')
    p_mt.add_argument('--limit', type=int, help='Traduzir no máximo N strings distintas')
    p_mt.add_argument('--chars', type=int, help='Teto de caracteres nesta execução')
    p_mt.add_argument('--dry-run', action='store_true', help='Só contabiliza, não chama a API')
    p_mt.set_defaults(func=cmd_mt_run)

    p_pt = sub.add_parser('pres-tex-export', help='Exportar para PNG uma textura que fica dentro de um .pres (perfil do jogo)')
    p_pt.add_argument('qpck', help='Caminho do bin.qpck')
    p_pt.add_argument('nome', help='Nome da textura (ex.: Title_Start, Options_Menu_Text)')
    p_pt.add_argument('png', help='PNG de saída')
    p_pt.set_defaults(func=cmd_pres_tex_export)

    p_ru = sub.add_parser('reuse', help='Copiar traduções de outro banco (ex.: do GER) para linhas com o MESMO texto em inglês')
    p_ru.add_argument('origem', help='Banco de origem (ex.: translations.db)')
    p_ru.add_argument('--tipos', default='exe_str,pres_tr2,data_tr2',
                      help='Tipos de arquivo, separados por vírgula (padrão: exe_str,pres_tr2,data_tr2; kst só com limites conhecidos)')
    p_ru.add_argument('--limites', help='limites.json do kst-limits (obrigatório para o tipo kst)')
    p_ru.set_defaults(func=cmd_reuse)

    p_pc = sub.add_parser('qpck-compact', help='Remover espaço morto deixado por patches sucessivos')
    p_pc.add_argument('qpck', help='Arquivo .qpck a compactar')
    p_pc.add_argument('output', nargs='?', help='Saída (padrão: compacta no lugar)')
    p_pc.set_defaults(func=cmd_qpck_compact)

    return parser


def main():
    import game_profile
    parser = build_parser()
    args = parser.parse_args()
    if args.jogo:
        game_profile.set_game(args.jogo)
    db.init_db()   # cria o banco do jogo na primeira vez (idempotente)
    args.func(args)


if __name__ == '__main__':
    main()
