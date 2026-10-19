"""
Installer of the PT-BR translation for players: applies the `dados/` folder
made by `main.py export-mod` to the player's own copy of God Eater
Resurrection (Steam). It ships no game files.

Built into a single .exe with PyInstaller (see build_instalador.bat); the
`dados` folder sits next to the .exe. Also runs as a plain script:
    python instalador_ptbr.py [pasta_do_jogo] [--instalar | --desinstalar]

What it changes, and how it is undone:
  GER.exe     rebuilt from GER.exe.orig (created on first install)
  bin.qpck    translated containers appended, index repointed
              (also the .kst tables: missions, skills, item descriptions)
  data.qpck   translated tables appended, index repointed
  ptbr_desinstalar.json in the game folder keeps the original index entries
  (oldest wins across installs), so "Desinstalar" restores the exact original
  game. Steam's "Verify integrity of game files" also undoes everything.

Nothing is written until every check passes: game closed, GER.exe is the
version the mod was made for, and every .qpck entry the mod touches has the
expected path hash.
"""
import json
import os
import re
import shutil
import sys

import blz4
import data_archive
import exe_text
import kst_archive
import pres_archive
import qpck_archive
import texture_tool

GAME_FOLDER = 'GOD EATER RESURRECTION'
UNDO_NAME = 'ptbr_desinstalar.json'


def base_dir():
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def find_game_dir():
    """Game folder from the folder the installer runs in, or from Steam's
    library list."""
    here = base_dir()
    for cand in (here, os.path.dirname(here)):
        if os.path.exists(os.path.join(cand, 'GER.exe')):
            return cand
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Valve\Steam') as k:
            steam = winreg.QueryValueEx(k, 'SteamPath')[0]
    except OSError:
        return None
    libraries = [steam]
    vdf = os.path.join(steam, 'steamapps', 'libraryfolders.vdf')
    if os.path.exists(vdf):
        with open(vdf, encoding='utf-8', errors='replace') as f:
            libraries += [p.replace('\\\\', '\\') for p in re.findall(r'"path"\s+"([^"]+)"', f.read())]
    for lib in libraries:
        cand = os.path.join(lib, 'steamapps', 'common', GAME_FOLDER)
        if os.path.exists(os.path.join(cand, 'GER.exe')):
            return cand
    return None


class Mod:
    def __init__(self, dados):
        self.dir = dados
        with open(os.path.join(dados, 'mod.json'), encoding='utf-8') as f:
            self.info = json.load(f)

    def path(self, *p):
        return os.path.join(self.dir, *p)

    def json(self, *p):
        with open(self.path(*p), encoding='utf-8') as f:
            return json.load(f)

    def has(self, part):
        """True when the mod carries that part (older mods have no kst/)."""
        manifest = self.path(part, 'manifest.json')
        return os.path.exists(manifest) and bool(self.json(part, 'manifest.json')['files'])


class Game:
    def __init__(self, folder):
        self.dir = folder
        self.exe = os.path.join(folder, 'GER.exe')
        self.bin = os.path.join(folder, 'bin.qpck')
        self.data = os.path.join(folder, 'data.qpck')
        self.undo_path = os.path.join(folder, UNDO_NAME)

    def load_undo(self):
        if os.path.exists(self.undo_path):
            with open(self.undo_path, encoding='utf-8') as f:
                return json.load(f)
        return {'bin': {}, 'data': {}}

    def save_undo(self, undo):
        with open(self.undo_path, 'w', encoding='utf-8') as f:
            json.dump(undo, f)


def _sha256(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def _merge(undo_part, new):
    """Keep the oldest location per index: it is always the untouched
    original (patches only append)."""
    for k, v in new.items():
        undo_part.setdefault(str(k), v)


def check_game_closed(game):
    try:
        with open(game.exe, 'r+b'):
            pass
    except PermissionError:
        raise SystemExit('O jogo está aberto. Feche o God Eater Resurrection e tente de novo.')


def check(game, mod):
    """Every compatibility check, before anything is written. Returns the
    path of the original GER.exe."""
    problems = []
    for p in (game.exe, game.bin, game.data):
        if not os.path.exists(p):
            problems.append(f'Arquivo não encontrado: {p}')
    if problems:
        return None, problems

    orig = exe_text.backup_path(game.exe)
    if not os.path.exists(orig):
        orig = game.exe
    with open(orig, 'rb') as f:
        if exe_text.Pe(f.read()).section(exe_text.SECTION_NAME):
            problems.append('O GER.exe já está modificado e o GER.exe.orig não existe. '
                            'Use "Verificar integridade dos arquivos" na Steam e rode de novo.')
    if not problems and _sha256(orig) != mod.info['jogo']['ger_exe_sha256']:
        problems.append('Esta versão do GER.exe é diferente da versão para a qual a tradução foi feita.')

    bin_index = qpck_archive.read_index(game.bin)
    data_index = qpck_archive.read_index(game.data)
    if len(bin_index) != mod.info['jogo']['bin_entradas']:
        problems.append('bin.qpck de uma versão diferente do jogo.')
    if len(data_index) != mod.info['jogo']['data_entradas']:
        problems.append('data.qpck de uma versão diferente do jogo.')
    if problems:
        return orig, problems

    bad = 0
    for info in mod.json('bin', 'manifest.json')['files'].values():
        bad += sum(bin_index[o['qpck_index']].hash != o['hash'] for o in info['occurrences'])
    if mod.has('kst'):
        for info in mod.json('kst', 'manifest.json')['files'].values():
            bad += sum(bin_index[o['qpck_index']].hash != o['hash'] for o in info['occurrences'])
    for info in mod.json('data', 'manifest.json')['files'].values():
        bad += data_index[info['qpck_index']].hash != info['hash']
    for idx, info in mod.json('texturas', 'manifest.json').items():
        bad += bin_index[int(idx)].hash != info['hash']
    if bad:
        problems.append(f'{bad} arquivo(s) interno(s) do jogo não conferem com a versão esperada.')
    return orig, problems


def install(game, mod):
    import hashlib
    check_game_closed(game)
    print('Conferindo a versão do jogo...')
    orig, problems = check(game, mod)
    if problems:
        print('\nA tradução NÃO foi instalada:')
        for p in problems:
            print(f'  - {p}')
        return False

    undo = game.load_undo()

    print('[1/5] GER.exe (menus, opções, dicas)...')
    exe_text.ensure_backup(game.exe)
    translations = mod.json('exe.json')['translations']
    with open(orig, 'rb') as f:
        patched, n = exe_text.build_patched(f.read(), translations)
    if exe_text.verify_patched(patched, translations):
        raise SystemExit('Falha ao verificar o GER.exe gerado; nada foi alterado nele.')
    exe_text.write_exe(game.exe, patched)
    print(f'      {n} linhas')

    print('[2/5] bin.qpck (diálogos, menus, legendas) - pode levar alguns minutos...')
    durations = mod.json('bin', 'durations.json')   # {key: {"row": ms}}, como na interface
    r = pres_archive.apply_locale_tr2(game.bin, mod.path('bin'), durations=durations,
                                      progress_cb=_progress)
    _merge(undo['bin'], r['undo'])
    game.save_undo(undo)
    print(f"\n      {r['files']} tabelas em {r['containers']} containers")
    for e in r['errors'][:10]:
        print(f'      aviso: {e}')

    if mod.has('kst'):
        print('[3/5] bin.qpck (missões, habilidades, descrições de itens)...')
        r = kst_archive.apply(game.bin, mod.path('kst'))
        _merge(undo['bin'], r['undo'])
        game.save_undo(undo)
        print(f"      {r['files']} tabelas em {r['containers']} containers")
        for e in r['errors'][:10]:
            print(f'      aviso: {e}')
    else:
        print('[3/5] (este mod não traz missões/habilidades)')

    print('[4/5] data.qpck (itens, enciclopédia)...')
    r = data_archive.apply(game.data, mod.path('data'))
    _merge(undo['data'], r['undo'])
    game.save_undo(undo)
    print(f"      {r['files']} tabelas")

    print('[5/5] Texturas (menu principal, menu de opções)...')
    patches = {}
    for idx, info in mod.json('texturas', 'manifest.json').items():
        current = texture_tool.read_entry(game.bin, int(idx))
        _, dds = texture_tool.split_texture(blz4.unpack(current))
        if hashlib.sha256(dds[:texture_tool.DDS_HEADER_SIZE]).hexdigest() != info['dds_header_sha256']:
            print(f'      aviso: textura {idx} diferente do esperado, pulada')
            continue
        with open(mod.path('texturas', info['file']), 'rb') as f:
            patches[int(idx)] = f.read()
    if patches:
        _merge(undo['bin'], qpck_archive.patch_entries(game.bin, patches))
        game.save_undo(undo)
    print(f'      {len(patches)} texturas')
    return True


def uninstall(game):
    check_game_closed(game)
    orig = exe_text.backup_path(game.exe)
    if not os.path.exists(game.undo_path) and not os.path.exists(orig):
        print('A tradução não está instalada nesta pasta.')
        return False
    undo = game.load_undo()
    if undo['bin']:
        print(f"bin.qpck: {qpck_archive.restore_entries(game.bin, undo['bin'])} entradas restauradas")
    if undo['data']:
        print(f"data.qpck: {qpck_archive.restore_entries(game.data, undo['data'])} entradas restauradas")
    if os.path.exists(orig):
        with open(orig, 'rb') as f:
            exe_text.write_exe(game.exe, f.read())
        print('GER.exe original restaurado')
    if os.path.exists(game.undo_path):
        os.remove(game.undo_path)
    return True


def compact(game):
    """Reclaim the space left by installs (each one appends ~2 GB to
    bin.qpck). Only allowed while the translation is NOT installed: compacting
    moves data and would invalidate the uninstall file."""
    if os.path.exists(game.undo_path):
        print('Desinstale a tradução antes de compactar (a compactação invalida a desinstalação).')
        return False
    check_game_closed(game)
    for path in (game.bin, game.data):
        free = shutil.disk_usage(game.dir).free
        if free < os.path.getsize(path) * 1.05:
            print(f'Espaço em disco insuficiente para compactar {os.path.basename(path)}.')
            return False
        print(f'Compactando {os.path.basename(path)}...')
        r = qpck_archive.compact_qpck(path, progress_cb=_progress)
        print(f"\n      {r['reclaimed'] / 1e9:.2f} GB liberados")
    return True


def _progress(done, total):
    if total and (done == total or done % max(1, total // 50) == 0):
        print(f'\r      {done * 100 // total}%', end='', flush=True)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    flags = {a for a in sys.argv[1:] if a.startswith('--')}
    dados = os.path.join(base_dir(), 'dados')
    if not os.path.exists(os.path.join(dados, 'mod.json')):
        raise SystemExit(f'Pasta "dados" não encontrada ao lado do instalador ({dados}).')
    mod = Mod(dados)
    print(f"{mod.info['nome']}  v{mod.info['versao']}\n")

    folder = args[0] if args else find_game_dir()
    if not folder:
        folder = input('Pasta do jogo não encontrada. Cole o caminho da pasta '
                       f'"{GAME_FOLDER}": ').strip().strip('"')
    game = Game(folder)
    print(f'Jogo: {game.dir}\n')

    if '--instalar' in flags:
        choice = '1'
    elif '--desinstalar' in flags:
        choice = '2'
    else:
        print('1) Instalar / atualizar a tradução')
        print('2) Desinstalar (voltar ao inglês original)')
        print('3) Compactar arquivos do jogo (libera espaço; só com a tradução desinstalada)')
        choice = input('\nEscolha: ').strip()

    ok = {'1': lambda: install(game, mod), '2': lambda: uninstall(game),
          '3': lambda: compact(game)}.get(choice, lambda: False)()
    if ok and choice == '1':
        print('\nPronto! Abra o jogo com o idioma em INGLÊS para ver a tradução.')
    elif ok:
        print('\nPronto!')


if __name__ == '__main__':
    try:
        main()
    except SystemExit as e:
        if e.code not in (None, 0):
            print(e.code)
    except Exception as e:
        print(f'\nERRO: {e}')
    if getattr(sys, 'frozen', False):
        try:
            input('\nPressione Enter para sair.')
        except EOFError:
            pass
