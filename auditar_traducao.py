"""Procura no banco do GE2RB os problemas de tradução já vistos em jogo (só leitura).

Uso: python auditar_traducao.py   (rodar antes de gerar o mod)
"""
import collections, re, sqlite3, sys
sys.stdout.reconfigure(encoding='utf-8')
c = sqlite3.connect('translations_ge2rb.db')
rows = c.execute("""SELECT s.id, f.name_field, f.file_kind, s.original, s.translated, f.filename FROM strings s
    JOIN files f ON f.id=s.file_id WHERE s.translated!='' AND s.translated!=s.original AND f.archived=0""").fetchall()


def linhas(t):
    return re.split(r'<br>|\n', re.sub(r'(<@>|<br>)+$', '', t.rstrip('\n')))


def limpa(l):
    return re.sub(r'<[^>]*>', '', l)


def mostra(titulo, l, n=8):
    u = {}
    for r in l:
        u.setdefault(r[4], r)
    print(f'== {titulo}: {len(u)} textos distintos')
    for r in list(u.values())[:n]:
        print(f'   {r[0]} {r[1]} | {r[3]!r:.110} => {r[4]!r:.120}')


mostra('Viés', [r for r in rows if re.search(r'[Vv]iés', r[4]) and re.search(r'\bBias\b', r[3])])
mostra('Doutora/senhora onde o inglês diz Doctor sem nome', [r for r in rows if re.search(r'\bDoctor\b', r[3]) and re.search(r'\bDoutora\b|\bDra\.', r[4])], 20)
mostra('Sakaki/Kujo/Soma no feminino', [r for r in rows if re.search(r'(Doutora|Dra\.|senhora)\s+(Sakaki|Kujo|Soma)', r[4])])
mostra('quebras misturadas', [r for r in rows if '<br>' in r[4] and '\n' in r[4] and not ('<br>' in r[3] and '\n' in r[3])])
mostra('estilo de quebra trocado', [r for r in rows if ('<br>' in r[4] and '<br>' not in r[3] and '\n' in r[3]) or ('\n' in r[4] and '\n' not in r[3] and '<br>' in r[3])])
mostra('prefixo entre colchetes que o inglês não tem', [r for r in rows if r[4].startswith('[') and not r[3].lstrip().startswith(('[', '【', '<'))])
# limite de cada campo = o máximo do inglês na mesma tabela
maxl, maxw = collections.Counter(), collections.Counter()
for r in c.execute("SELECT f.name_field, s.original FROM strings s JOIN files f ON f.id=s.file_id WHERE s.original!=''"):
    if not re.search(r'[぀-ヿ一-鿿]', r[1]):
        ls = linhas(r[1])
        maxl[r[0]] = max(maxl[r[0]], len(ls))
        maxw[r[0]] = max(maxw[r[0]], max(len(limpa(x)) for x in ls))
mais = collections.defaultdict(list); largo = collections.defaultdict(list)
for r in rows:
    o, t = linhas(r[3]), linhas(r[4])
    if len(o) > 1 or len(t) > 1:
        if len(t) > maxl[r[1]]:
            mais[r[1]].append(r)
    w = max(len(limpa(x)) for x in t)
    if len(o) > 1 and w > maxw[r[1]] * 1.15 + 2:
        largo[r[1]].append(r)
for nome, d in (('mais linhas que o máximo do inglês', mais), ('linhas bem mais largas que o máximo do inglês', largo)):
    print('###', nome)
    for k, l in sorted(d.items(), key=lambda x: -len(x[1])):
        mostra(f'{k} (máx {maxl[k]} linhas, {maxw[k]} col)', l, 2)
