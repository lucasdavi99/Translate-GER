"""
Tradução em lotes (feita por mim, sem tradução automática) — GE2RB.

  python traduzir_lote.py status
  python traduzir_lote.py show N [--campo caption_text|Event|...] [--kind kst|pres_tr2|data_tr2]
                                 [--arquivo TRECHO] [--depois ID]
        lista os próximos N textos distintos sem tradução, com arquivo, falante e contexto
  python traduzir_lote.py ingest lote.py
        lote.py contém  T = {id: 'tradução PT-BR', ...}  (id = o número mostrado por `show`)
  python traduzir_lote.py duracoes
        legendas de cena traduzidas: grava a duração estendida (strings.duration_ms_override)
  python traduzir_lote.py snapshot | restore
        salva/recarrega as traduções em ge2rb/traducao/<tipo>.json (versionado: o banco não é)

Todos os comandos usam o banco do jogo escolhido por `--jogo` (padrão ge2rb aqui).
O `id` é o strings.id da PRIMEIRA ocorrência do texto; a tradução vale para todo texto
idêntico do mesmo tipo de arquivo. Textos com quebra de linha são reajustados (reflow) se
passarem da largura da caixa.
"""
import argparse
import importlib.util
import json
import os
import re
import sys
import textwrap

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import game_profile  # noqa: E402

TAG = re.compile(r'<[^>]+>|(?<![0-9])%[-+0 #]*[0-9]*(?:\.[0-9]+)?[dsfxXcu]|\{[^}]*\}')
ORIGIN = 'claude'

# Largura máxima de linha (caracteres) por tipo de caixa, medida no inglês do jogo
WIDTH = {'Event': 70, 'anagura_progress': 70, 'character_progress': 70, 'caption_text': 80,
         'mission': 62, 'mission_trial': 62, 'mission_tgs': 62, 'norn_topic': 62,
         'src_voiceevent_text': 62}
MAX_LINES = {'Event': 8, 'caption_text': 3, 'mission': 7, 'mission_trial': 6, 'mission_tgs': 6,
             'src_voiceevent_text': 3}
# campos cuja quebra de linha é '\n' (os demais usam '<br>')
RAW_NEWLINE = {'caption_text', 'mission', 'mission_trial', 'mission_tgs', 'src_voiceevent_text'}


def _kst_limits(conn):
    """{texto original: máximo de bytes UTF-8} das tabelas .kst: o menor entre todas as
    ocorrências, porque a tradução vale para todas (estourar o buffer derruba o jogo)."""
    path = os.path.join(HERE, game_profile.key(), 'kst_en', 'limites.json')
    with open(path, encoding='utf-8') as f:
        limits = json.load(f)
    out = {}
    for r in conn.execute("""SELECT s.original, s.string_index, f.filename FROM strings s
                             JOIN files f ON f.id = s.file_id WHERE f.file_kind='kst'"""):
        lim = limits.get(r['filename'], [])
        i = r['string_index']
        if i < len(lim) and lim[i] is not None:
            cap = lim[i] - 1        # o tamanho guardado inclui o NUL
            out[r['original']] = min(cap, out.get(r['original'], cap))
    return out


def _db():
    import db
    return db


def _load_py(path):
    spec = importlib.util.spec_from_file_location('lote', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.T


def _newline(name_field):
    return '\n' if name_field in RAW_NEWLINE else '<br>'


def _strip_end(text):
    """(corpo, sufixo) — o sufixo são marcadores de fim como <@> que não entram no reflow."""
    m = re.search(r'((?:<@>|<[^>]+>)+)$', text)
    return (text[:m.start()], m.group(1)) if m and not text.endswith('<br>') else (text, '')


def reflow(text, name_field, filename=''):
    """Reajusta a quebra de linha só se alguma linha passar da largura da caixa."""
    width = WIDTH.get(name_field)
    if 'tutorial' in filename:      # legendas de tutorial têm linhas de até ~105 col. no original
        width = 115
    nl = _newline(name_field)
    if not width or (nl == '<br>' and '\n' in text):    # caixa que já usa '\n' (tutorial_text)
        return text
    body, tail = _strip_end(text)
    lines = body.split(nl)
    if all(len(l) <= width for l in lines):
        return text
    # parágrafos (linha em branco) são preservados; só cada parágrafo é requebrado
    paras = [nl.join(textwrap.wrap(p.replace(nl, ' '), width=width, break_long_words=False))
             if any(len(l) > width for l in p.split(nl)) else p
             for p in body.split(nl * 2)]
    return (nl * 2).join(paras) + tail


def check(original, pt, name_field):
    """Lista de problemas de uma tradução."""
    issues = []
    if sorted(TAG.findall(original.replace('<br>', ''))) != sorted(TAG.findall(pt.replace('<br>', ''))):
        issues.append(f'marcadores diferentes: {TAG.findall(original.replace("<br>", ""))} → '
                      f'{TAG.findall(pt.replace("<br>", ""))}')
    nl = _newline(name_field)
    lim = MAX_LINES.get(name_field)
    if lim and pt.count(nl) + 1 > lim:
        issues.append(f'{pt.count(nl) + 1} linhas > {lim}')
    if '\0' in pt:
        issues.append('caractere nulo')
    return issues


def _pending(conn, args):
    where, params = ["s.original != ''", "(s.translated IS NULL OR s.translated = '')"], []
    if args.kind:
        where.append('f.file_kind = ?')
        params.append(args.kind)
    if args.campo:
        where.append('f.name_field = ?')
        params.append(args.campo)
    if args.arquivo:
        where.append('f.filename LIKE ?')
        params.append(f'%{args.arquivo}%')
    sql = f"""SELECT s.id, s.string_index, s.original, f.id file_id, f.filename, f.name_field, f.file_kind
              FROM strings s JOIN files f ON f.id = s.file_id
              WHERE {' AND '.join(where)} AND f.archived = 0
              ORDER BY f.filename, s.string_index"""
    seen, out = set(), []
    for r in conn.execute(sql, params):
        key = (r['file_kind'], r['original'])
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    return out


def cmd_show(args):
    db = _db()
    with db.get_conn() as conn:
        pend = _pending(conn, args)
        if args.depois:
            pend = [r for r in pend if r['id'] > args.depois]
        last_file, last_speaker, shown = None, '', 0
        rows_cache = {}
        limits = _kst_limits(conn) if any(r['file_kind'] == 'kst' for r in pend) else {}
        for r in pend:
            if shown >= args.n:
                break
            if r['file_id'] not in rows_cache:
                rows_cache = {r['file_id']: [x['original'] for x in conn.execute(
                    'SELECT original FROM strings WHERE file_id=? ORDER BY string_index', (r['file_id'],))]}
            rows = rows_cache[r['file_id']]
            if r['filename'] != last_file:
                short = r['filename'].replace('data-GameData-', '').replace('.tr2', '')
                print(f'\n## {short}  ({r["name_field"]})')
                last_file, last_speaker = r['filename'], ''
            speaker = ''
            for j in range(r['string_index'] - 1, max(-1, r['string_index'] - 12), -1):
                t = rows[j]
                if 0 < len(t) <= 24 and '<' not in t and not t.endswith(('.', '!', '?', '…')):
                    speaker = t
                    break
            tag = f'[{speaker}] ' if speaker and speaker != last_speaker else ''
            last_speaker = speaker or last_speaker
            cap = ''
            if r['file_kind'] == 'kst':
                tag, cap = '', f"(max {limits.get(r['original'], '?')}) "
            print(f"{r['id']}\t{cap}{tag}{r['original']}".replace('\n', '⏎'))
            shown += 1
        print(f'\n-- {shown} de {len(pend)} pendentes (textos distintos) --')


def cmd_ingest(args):
    db = _db()
    T = _load_py(args.lote)
    ok = bad = 0
    pairs, by_kind = [], {}
    with db.get_conn() as conn:
        limits = None
        for sid, pt in T.items():
            r = conn.execute("""SELECT s.original, f.name_field, f.file_kind, f.filename FROM strings s
                                JOIN files f ON f.id = s.file_id WHERE s.id=?""", (int(sid),)).fetchone()
            if not r:
                print(f'id {sid}: não existe'); bad += 1
                continue
            pt = reflow(pt, r['name_field'], r['filename'])
            issues = check(r['original'], pt, r['name_field'])
            if r['file_kind'] == 'kst':
                limits = _kst_limits(conn) if limits is None else limits
                cap, size = limits.get(r['original']), len(pt.encode('utf-8'))
                if cap is None:
                    issues.append('sem limite conhecido')
                elif size > cap:
                    issues.append(f'{size} bytes > {cap}')
            if issues:
                print(f"id {sid}: {'; '.join(issues)}  | {r['original'][:60]!r}"); bad += 1
                continue
            by_kind.setdefault(r['file_kind'], []).append((r['original'], pt))
            ok += 1
    applied = 0
    for kind, kp in by_kind.items():
        applied += db.apply_translations_bulk(kp, origin=ORIGIN, overwrite=True, kinds=(kind,))
    print(f'gravados {ok} textos ({applied} linhas no banco); {bad} recusados')


def cmd_status(args):
    db = _db()
    with db.get_conn() as conn:
        print(f"{'tipo / campo':38} {'distintos':>9} {'feitos':>8} {'linhas pend.':>13}")
        for r in conn.execute("""SELECT f.file_kind k, f.name_field nf FROM files f WHERE f.archived=0
                                 GROUP BY 1,2 ORDER BY 1,2"""):
            tot = conn.execute("""SELECT COUNT(DISTINCT s.original), SUM(s.translated!=''), SUM(s.translated='')
                                  FROM strings s JOIN files f ON f.id=s.file_id
                                  WHERE f.file_kind=? AND f.name_field=? AND s.original!=''""",
                               (r['k'], r['nf'])).fetchone()
            dist_done = conn.execute("""SELECT COUNT(DISTINCT s.original) FROM strings s JOIN files f ON f.id=s.file_id
                                        WHERE f.file_kind=? AND f.name_field=? AND s.original!='' AND s.translated!=''""",
                                     (r['k'], r['nf'])).fetchone()[0]
            if (tot[2] or 0) or args.tudo:
                print(f"{r['k'] + ' / ' + str(r['nf']):38} {tot[0]:>9} {dist_done:>8} {tot[2] or 0:>13}")


# Quanto a legenda pode ficar além do tempo do estúdio. A voz passa do tempo do inglês (visto em
# jogo na cena de abertura), então a legenda deve ficar até a próxima; o teto vale para pausas
# longas, e o export nunca deixa passar do início da legenda seguinte (event_scr._cap_duration).
SOBRA_MS = 2500


def cmd_duracoes(args):
    db = _db()
    pres_dir = os.path.join(HERE, 'ge2rb', 'pres')
    with open(os.path.join(pres_dir, 'durations.json'), encoding='utf-8') as f:
        durations = json.load(f)
    with open(os.path.join(pres_dir, 'manifest.json'), encoding='utf-8') as f:
        manifest = json.load(f)['files']
    file_of = {k: v['file'] for k, v in manifest.items()}
    set_n = tight = 0
    report = []
    with db.get_conn() as conn:
        for key, rows in durations.items():
            fn = file_of.get(key)
            f = conn.execute('SELECT id FROM files WHERE filename=?', (fn,)).fetchone() if fn else None
            if not f:
                continue
            for row, ms in rows.items():
                s = conn.execute("""SELECT original, translated FROM strings WHERE file_id=? AND string_index=?""",
                                 (f['id'], int(row))).fetchone()
                if not s or not s['translated'] or not s['original']:
                    continue
                en, pt = len(s['original'].replace('\n', ' ')), len(s['translated'].replace('\n', ' '))
                ratio = pt / max(1, en)
                new = max(int(round(ms * min(ratio, 2.5))), ms + SOBRA_MS)
                conn.execute('UPDATE strings SET duration_ms_override=? WHERE file_id=? AND string_index=?',
                             (new, f['id'], int(row)))
                set_n += 1
                if ratio > 1.4:
                    tight += 1
                    report.append((round(ratio, 2), fn[-50:], row, ms, new))
    print(f'{set_n} legendas com duração estendida; {tight} com texto >40% maior que o inglês')
    for x in sorted(report, reverse=True)[:args.top]:
        print('  razão', x[0], x[1], '#', x[2], f'{x[3]}ms → {x[4]}ms')


SNAP_DIR = os.path.join(HERE, 'ge2rb', 'traducao')


def cmd_snapshot(args):
    db = _db()
    os.makedirs(SNAP_DIR, exist_ok=True)
    with db.get_conn() as conn:
        kinds = [r[0] for r in conn.execute('SELECT DISTINCT file_kind FROM files')]
        for kind in kinds:
            data = {}
            for r in conn.execute("""SELECT s.original, s.translated FROM strings s JOIN files f ON f.id=s.file_id
                                     WHERE f.file_kind=? AND s.translated!='' AND s.original!=''
                                     AND s.translated != s.original ORDER BY s.id""", (kind,)):
                data[r['original']] = r['translated']
            with open(os.path.join(SNAP_DIR, f'{kind}.json'), 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=0, sort_keys=True)
            print(f'{kind}: {len(data)} textos')


def cmd_restore(args):
    db = _db()
    for name in sorted(os.listdir(SNAP_DIR)):
        kind = name[:-5]
        with open(os.path.join(SNAP_DIR, name), encoding='utf-8') as f:
            data = json.load(f)
        n = db.apply_translations_bulk(list(data.items()), origin='snapshot', overwrite=False, kinds=(kind,))
        print(f'{kind}: {n} linhas')


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--jogo', default='ge2rb', choices=['ger', 'ge2rb'])
    sub = p.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('status'); s.add_argument('--tudo', action='store_true'); s.set_defaults(f=cmd_status)
    s = sub.add_parser('show')
    s.add_argument('n', type=int)
    s.add_argument('--campo'); s.add_argument('--kind'); s.add_argument('--arquivo')
    s.add_argument('--depois', type=int, help='só ids maiores que este')
    s.set_defaults(f=cmd_show)
    s = sub.add_parser('ingest'); s.add_argument('lote'); s.set_defaults(f=cmd_ingest)
    s = sub.add_parser('duracoes'); s.add_argument('--top', type=int, default=15); s.set_defaults(f=cmd_duracoes)
    sub.add_parser('snapshot').set_defaults(f=cmd_snapshot)
    sub.add_parser('restore').set_defaults(f=cmd_restore)
    args = p.parse_args()
    game_profile.set_game(args.jogo)
    import db
    db.init_db()
    sys.stdout.reconfigure(encoding='utf-8')
    args.f(args)


if __name__ == '__main__':
    main()
