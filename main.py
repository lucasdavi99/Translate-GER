#!/usr/bin/env python3
import argparse
import sys
import os

from tr2_parser import export_json, parse_tr2
from tr2_injector import inject_tr2, validate_injection
from validators import validate_tr2
from qpck_archive import extract_all, build_qpck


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

    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == '__main__':
    main()
