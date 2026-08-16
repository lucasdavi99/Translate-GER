#!/usr/bin/env python3
import argparse
import json
import sys
import os

from tr2_parser import export_json, parse_tr2
from tr2_injector import inject_tr2, validate_injection
from validators import validate_tr2, validate_gecv_str
from qpck_archive import extract_all, build_qpck, restore_entries as qpck_restore_entries
import gecv_str_parser
from gecv_harvester import harvest
import packager
import pres_archive
import data_archive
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


def cmd_qpck_extract(args):
    try:
        results = extract_all(args.qpck, args.output_dir)
        tr2_count = sum(1 for r in results if r['extension'] == '.tr2')
        print(f"Extraído: {len(results)} arquivo(s) → {args.output_dir}")
        print(f"  .tr2 (traduzíveis): {tr2_count}")
    except Exception as e:
        print(f"ERRO na extração do .qpck: {e}", file=sys.stderr)
        sys.exit(1)


def cmd_qpck_build(args):
    try:
        summary = build_qpck(args.folder, args.output)
        print(f"Recompilado: {summary['file_count']} arquivo(s) → {summary['output_path']}")
        print(f"  Tamanho total: {summary['total_size']} bytes")
    except Exception as e:
        print(f"ERRO ao recompilar .qpck: {e}", file=sys.stderr)
        sys.exit(1)


def cmd_gecv_extract(args):
    output = args.output or (os.path.splitext(args.input)[0] + '.json')
    try:
        kind = args.kind or gecv_str_parser._detect_kind(args.input)
        parsed = gecv_str_parser.parse_gecv_str(args.input) if kind == 'str' else gecv_str_parser.parse_gecv_title(args.input)
        gecv_str_parser.export_json(args.input, output, kind=kind)
        print(f"Extraído ({kind}): {parsed['metadata']['string_count']} strings → {output}")
    except Exception as e:
        print(f"ERRO na extração: {e}", file=sys.stderr)
        sys.exit(1)


def cmd_gecv_inject(args):
    import json
    try:
        with open(args.json, encoding='utf-8') as f:
            data = json.load(f)
        kind = data['metadata'].get('kind', 'gecv_str')
        if kind == 'gecv_title':
            text = data['strings'][0]['translated'] or data['strings'][0]['original']
            gecv_str_parser.build_gecv_title(text, args.output)
        else:
            gecv_str_parser.build_gecv_str(data['strings'], args.output)
        print(f"Gerado → {args.output}")
    except Exception as e:
        print(f"ERRO na injeção: {e}", file=sys.stderr)
        sys.exit(1)


def cmd_gecv_validate(args):
    issues = validate_gecv_str(args.input)
    if issues:
        print(f"Arquivo: {args.input}  →  {len(issues)} problema(s):")
        for issue in issues:
            print(f"  • {issue}")
        sys.exit(1)
    else:
        print(f"Arquivo: {args.input}  →  OK")


def cmd_harvest(args):
    parsed = gecv_str_parser.parse_gecv_str(args.gecv_str)
    addresses = [s['address'] for s in parsed['strings']]
    harvest(addresses, args.checkpoint)


def cmd_package(args):
    try:
        summary = packager.build_package(args.mod_source_dir, args.output_dir)
        print(f"Pacote montado → {args.output_dir}")
        print(f"  Copiados verbatim: {len(summary['copied'])}")
        print(f"  Gerados: {', '.join(summary['generated'])}")
        if summary['warnings']:
            print(f"  Avisos:")
            for w in summary['warnings']:
                print(f"    • {w}")
    except Exception as e:
        print(f"ERRO ao montar pacote: {e}", file=sys.stderr)
        sys.exit(1)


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
    manifest = data_archive.load_manifest(args.folder)
    files, _ = db.get_files(page=1, per_page=999999, only_untranslated=False, file_kind='data_tr2')
    by_name = {f['filename']: f for f in files}

    touched = []
    for key, info in manifest.items():
        finfo = by_name.get(info['file'])
        if not finfo or not finfo['translated_count']:
            continue
        path = os.path.join(args.folder, info['file'])
        strings = db.get_file_strings(finfo['id'])
        translated_by_index = {s['string_index']: s['translated'] for s in strings}
        orig = parse_tr2(path)
        json_data = {'metadata': orig['metadata'],
                     'strings': [{**s, 'translated': translated_by_index.get(s['id'], '')}
                                 for s in orig['strings']]}
        import tempfile
        with tempfile.NamedTemporaryFile(suffix='.json', delete=False, mode='w', encoding='utf-8') as jf:
            json.dump(json_data, jf, ensure_ascii=False)
            tmp = jf.name
        inject_tr2(tmp, path, path)
        os.unlink(tmp)
        touched.append(key)

    if not touched:
        print("Nenhuma tabela com tradução — nada a aplicar.")
        return

    result = data_archive.apply(args.qpck, args.folder, keys=touched, progress_cb=_progress('aplicando'))
    undo_path = args.undo or (args.folder + os.sep + 'undo_data.json')
    with open(undo_path, 'w', encoding='utf-8') as f:
        json.dump(result['undo'], f)
    print(f"Aplicado: {result['files']} tabela(s) | undo → {undo_path}")
    for r in result['rejected']:
        print(f"  REJEITADO: {r}")


def cmd_data_revert(args):
    with open(args.undo, encoding='utf-8') as f:
        undo = json.load(f)
    from qpck_archive import restore_entries
    n = restore_entries(args.qpck, undo)
    print(f"Revertidas {n} tabela(s) em {args.qpck}")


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
        description='Ferramenta de tradução de arquivos .tr2 – God Eater Resurrection',
    )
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

    # qpck-extract
    p_qx = sub.add_parser('qpck-extract', help='Extrair todos os arquivos de um .qpck')
    p_qx.add_argument('qpck', help='Arquivo .qpck de entrada')
    p_qx.add_argument('output_dir', help='Pasta de saída para os arquivos extraídos')
    p_qx.set_defaults(func=cmd_qpck_extract)

    # qpck-build
    p_qb = sub.add_parser('qpck-build', help='Recompilar um .qpck a partir de uma pasta extraída')
    p_qb.add_argument('folder', help='Pasta com os arquivos extraídos (nomes NNNNNNNN_HASH...)')
    p_qb.add_argument('output', help='Arquivo .qpck de saída')
    p_qb.set_defaults(func=cmd_qpck_build)

    # gecv-extract
    p_gx = sub.add_parser('gecv-extract', help='Extrair strings de GECV_STR.bin/GECV_TITLE.bin para JSON')
    p_gx.add_argument('input', help='Arquivo GECV_STR.bin ou GECV_TITLE.bin')
    p_gx.add_argument('output', nargs='?', help='Arquivo JSON de saída (padrão: mesmo nome)')
    p_gx.add_argument('--kind', choices=['str', 'title'], help='Forçar tipo (padrão: autodetectado pelo nome do arquivo)')
    p_gx.set_defaults(func=cmd_gecv_extract)

    # gecv-inject
    p_gi = sub.add_parser('gecv-inject', help='Gerar GECV_STR.bin/GECV_TITLE.bin traduzido a partir do JSON')
    p_gi.add_argument('json', help='Arquivo JSON com traduções (gerado por gecv-extract)')
    p_gi.add_argument('output', help='Arquivo de saída (GECV_STR.bin ou GECV_TITLE.bin)')
    p_gi.set_defaults(func=cmd_gecv_inject)

    # gecv-validate
    p_gv = sub.add_parser('gecv-validate', help='Validar estrutura de um GECV_STR.bin')
    p_gv.add_argument('input', help='Arquivo GECV_STR.bin a validar')
    p_gv.set_defaults(func=cmd_gecv_validate)

    # harvest-gecv-originals
    p_hv = sub.add_parser('harvest-gecv-originals',
                           help='Ler a memória do GER.exe (inglês, sem mod) para descobrir o texto original de cada endereço do GECV_STR.bin')
    p_hv.add_argument('gecv_str', help='GECV_STR.bin (do mod chinês) — só usado para a lista de endereços')
    p_hv.add_argument('checkpoint', help='Arquivo JSON de checkpoint (mesclado a cada execução)')
    p_hv.set_defaults(func=cmd_harvest)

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
    p_da.add_argument('--undo', help='Onde salvar o manifesto de reversão')
    p_da.set_defaults(func=cmd_data_apply)

    p_dr = sub.add_parser('data-revert', help='Desfazer um data-apply usando o manifesto de undo')
    p_dr.add_argument('qpck', help='Caminho do data.qpck')
    p_dr.add_argument('undo', help='Arquivo undo_data.json')
    p_dr.set_defaults(func=cmd_data_revert)

    p_vf = sub.add_parser('verify', help='Conferir round-trip byte a byte de um .tr2 ou de uma pasta inteira')
    p_vf.add_argument('target', help='Arquivo .tr2 ou pasta com os .tr2 extraídos')
    p_vf.set_defaults(func=cmd_verify)

    p_mt = sub.add_parser('mt-run', help='Traduzir automaticamente (DeepL free) as strings pendentes')
    p_mt.add_argument('--file', help='Traduzir apenas um arquivo (trecho do nome)')
    p_mt.add_argument('--limit', type=int, help='Traduzir no máximo N strings distintas')
    p_mt.add_argument('--chars', type=int, help='Teto de caracteres nesta execução')
    p_mt.add_argument('--dry-run', action='store_true', help='Só contabiliza, não chama a API')
    p_mt.set_defaults(func=cmd_mt_run)

    p_pc = sub.add_parser('qpck-compact', help='Remover espaço morto deixado por patches sucessivos')
    p_pc.add_argument('qpck', help='Arquivo .qpck a compactar')
    p_pc.add_argument('output', nargs='?', help='Saída (padrão: compacta no lugar)')
    p_pc.set_defaults(func=cmd_qpck_compact)

    # package
    p_pkg = sub.add_parser('package', help='Montar a pasta final do mod (dinput8.dll + CE_DATA + GECV_STR/TITLE traduzidos)')
    p_pkg.add_argument('mod_source_dir', help='Pasta do mod chinês original (dinput8.dll, CE_DATA/*.dll, GECV_BIN)')
    p_pkg.add_argument('output_dir', help='Pasta de saída pronta para colar na instalação do jogo')
    p_pkg.set_defaults(func=cmd_package)

    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == '__main__':
    main()
