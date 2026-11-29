"""Mostra as falas de voz pendentes do GE2RB por personagem.

O texto fica na tabela src_voiceevent_text (data.qpck); a linha N corresponde ao
id src_voiceevent_text_N guardado junto do áudio, e é o manifest do pstr que diz
quem fala. Uso: python falas_voz.py <personagem> [quantas] | python falas_voz.py --resumo
Depois: python traduzir_lote.py --jogo ge2rb ingest lote.py
"""
import glob
import json
import os
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def donos():
    path = glob.glob(os.path.join(HERE, 'ge2rb', 'pstr_en', '*.json'))[0]
    with open(path, encoding='utf-8') as f:
        itens = json.load(f)['strings']
    return {int(m['text'].rsplit('_', 1)[1]): m['owner'] for m in itens
            if m['text'].startswith('src_voiceevent_text_')}


def pendentes():
    """[(dono, linha, id no banco, original)], sem textos repetidos."""
    own = donos()
    conn = sqlite3.connect(os.path.join(HERE, 'translations_ge2rb.db'))
    vistos, saida = set(), []
    for sid, idx, original in conn.execute("""
            SELECT s.id, s.string_index, s.original FROM strings s JOIN files f ON f.id = s.file_id
            WHERE f.name_field = 'src_voiceevent_text' AND (s.translated IS NULL OR s.translated = '')
            ORDER BY f.filename, s.string_index"""):
        if original not in vistos:
            vistos.add(original)
            saida.append((own.get(idx, '(sem dono)'), idx, sid, original))
    return saida


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    todas = pendentes()
    if sys.argv[1] == '--resumo':
        cont = {}
        for dono, *_ in todas:
            cont[dono] = cont.get(dono, 0) + 1
        print(len(todas), 'falas distintas pendentes')
        print(', '.join(f'{d} {n}' for d, n in sorted(cont.items(), key=lambda x: -x[1])))
        return
    dono = sys.argv[1]
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 150
    suas = [x for x in todas if x[0] == dono]
    for _, _, sid, original in suas[:n]:
        print(sid, original.replace('\n', ' '), sep='\t')
    print(f'-- {min(n, len(suas))} de {len(suas)} ({dono})')


if __name__ == '__main__':
    main()
