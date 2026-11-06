"""
Installer of the PT-BR translation for players: applies the `dados/` folder
made by `main.py export-mod` to the player's own copy of the game (Steam;
God Eater Resurrection or God Eater 2 Rage Burst — mod.json says which, see
game_profile.py). It ships no game files.

Built into a single .exe with PyInstaller (see build_instalador.bat); the
`dados` folder sits next to the .exe. Also runs as a plain script:
    python instalador_ptbr.py [pasta_do_jogo] [--instalar | --desinstalar]

What it changes, and how it is undone:
  GER.exe     rebuilt from GER.exe.orig (created on first install)
  bin.qpck    translated containers appended, index repointed
              (also the .kst tables: missions, skills, item descriptions, and
              the in-mission voice subtitles)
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
from datetime import date

import blz4
import data_archive
import exe_text
import game_profile
import kst_archive
import pstr_archive
import pres_archive
import pres_textures
import qpck_archive
import texture_tool

UNDO_NAME = 'ptbr_desinstalar.json'


def exe_name():
    return game_profile.exe_name()


def game_folder():
    return game_profile.get()['folder']


def base_dir():
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def find_game_dir():
    """Game folder from the folder the installer runs in, or from Steam's
    library list."""
    here = base_dir()
    for cand in (here, os.path.dirname(here)):
        if os.path.exists(os.path.join(cand, exe_name())):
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
        cand = os.path.join(lib, 'steamapps', 'common', game_folder())
        if os.path.exists(os.path.join(cand, exe_name())):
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

    def has(self, part, name='manifest.json', key='files'):
        """True when the mod carries that part (older mods lack kst/ and pstr/)."""
        manifest = self.path(part, name)
        if not os.path.exists(manifest):
            return False
        data = self.json(part, name)
        return bool(data if key is None else data[key])


class Game:
    def __init__(self, folder):
        self.dir = folder
        self.exe = os.path.join(folder, exe_name())
        self.bin = os.path.join(folder, 'bin.qpck')
        self.data = os.path.join(folder, 'data.qpck')
        self.patch = os.path.join(folder, 'bin_patch.qpck')
        self.undo_path = os.path.join(folder, UNDO_NAME)

    def load_undo(self):
        if os.path.exists(self.undo_path):
            with open(self.undo_path, encoding='utf-8') as f:
                return json.load(f)
        return {'bin': {}, 'data': {}}

    def save_undo(self, undo):
        with open(self.undo_path, 'w', encoding='utf-8') as f:
            json.dump(undo, f)

    def state(self):
        """What is installed right now: {'installed', 'version', 'incomplete'}.
        Installs made by older installers carry no version number."""
        if not os.path.exists(self.undo_path):
            return {'installed': False, 'version': None, 'incomplete': False}
        undo = self.load_undo()
        return {'installed': True, 'version': undo.get('versao'),
                'incomplete': bool(undo.get('incompleta'))}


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
        raise SystemExit(f"O jogo está aberto. Feche o {game_profile.get()['name']} e tente de novo.")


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
            problems.append(f'O {exe_name()} já está modificado e o {exe_name()}.orig não existe. '
                            'Use "Verificar integridade dos arquivos" na Steam e rode de novo.')
    want = mod.info['jogo'].get('exe_sha256') or mod.info['jogo'].get('ger_exe_sha256')
    if not problems and _sha256(orig) != want:
        problems.append(f'Esta versão do {exe_name()} é diferente da versão para a qual a tradução foi feita.')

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
    if mod.has('pstr', pstr_archive.MANIFEST_NAME, key='strings'):
        for it in mod.json('pstr', pstr_archive.MANIFEST_NAME)['strings']:
            bad += sum(bin_index[o[0]].hash != o[3] for o in it['occ'])
    for info in mod.json('data', 'manifest.json')['files'].values():
        bad += data_index[info['qpck_index']].hash != info['hash']
    for idx, info in mod.json('texturas', 'manifest.json').items():
        bad += bin_index[int(idx)].hash != info['hash']
    if mod.has('texturas_pres', key=None):
        for info in mod.json('texturas_pres', 'manifest.json').values():
            bad += bin_index[info['qpck_index']].hash != info['hash']
    if bad:
        problems.append(f'{bad} arquivo(s) interno(s) do jogo não conferem com a versão esperada.')
    return orig, problems


def _apply_over_patch(game, mod):
    """bin_patch.qpck holds newer copies of a few bin.qpck containers (same
    hash) and the game reads those instead — so the tables living in them must
    be patched there too, or they stay in English. The mod's bin manifest
    refers to bin.qpck indexes; keep the occurrences whose container exists in
    bin_patch.qpck and repoint them by hash."""
    import tempfile
    patch_index = {e.hash: e.index for e in qpck_archive.read_index(game.patch)}
    manifest = mod.json('bin', 'manifest.json')['files']
    with tempfile.TemporaryDirectory() as tmp:
        keep = {}
        for key, info in manifest.items():
            occ = [{**o, 'qpck_index': patch_index[o['hash']]} for o in info['occurrences']
                   if o['hash'] in patch_index]
            if occ:
                shutil.copyfile(mod.path('bin', info['file']), os.path.join(tmp, info['file']))
                keep[key] = {**info, 'occurrences': occ}
        with open(os.path.join(tmp, 'manifest.json'), 'w', encoding='utf-8') as f:
            json.dump({'files': keep}, f)
        if not keep:
            return {'files': 0, 'containers': 0, 'errors': [], 'undo': {}}
        return pres_archive.apply_locale_tr2(game.patch, tmp, progress_cb=_progress)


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
    undo['incompleta'] = True       # removed only when every step has finished
    game.save_undo(undo)

    print(f'[1/6] {exe_name()} (menus, opções, dicas)...')
    exe_text.ensure_backup(game.exe)
    translations = mod.json('exe.json')['translations']
    with open(orig, 'rb') as f:
        patched, n = exe_text.build_patched(f.read(), translations)
    if exe_text.verify_patched(patched, translations):
        raise SystemExit(f'Falha ao verificar o {exe_name()} gerado; nada foi alterado nele.')
    exe_text.write_exe(game.exe, patched)
    print(f'      {n} linhas')

    print('[2/6] bin.qpck (diálogos, menus, legendas) - pode levar alguns minutos...')
    durations = mod.json('bin', 'durations.json')   # {key: {"row": ms}}, como na interface
    r = pres_archive.apply_locale_tr2(game.bin, mod.path('bin'), durations=durations,
                                      progress_cb=_progress)
    _merge(undo['bin'], r['undo'])
    game.save_undo(undo)
    print(f"\n      {r['files']} tabelas em {r['containers']} containers")
    for e in r['errors'][:10]:
        print(f'      aviso: {e}')

    if os.path.exists(game.patch):
        print('      bin_patch.qpck (cópias atualizadas que o jogo lê no lugar das do bin.qpck)...')
        r = _apply_over_patch(game, mod)
        undo.setdefault('patch', {})
        _merge(undo['patch'], r['undo'])
        game.save_undo(undo)
        print(f"\n      {r['files']} tabelas em {r['containers']} containers")
        for e in r['errors'][:10]:
            print(f'      aviso: {e}')

    if mod.has('kst'):
        print('[3/6] bin.qpck (missões, habilidades, descrições de itens)...')
        r = kst_archive.apply(game.bin, mod.path('kst'))
        _merge(undo['bin'], r['undo'])
        game.save_undo(undo)
        print(f"      {r['files']} tabelas em {r['containers']} containers")
        for e in r['errors'][:10]:
            print(f'      aviso: {e}')
    else:
        print('[3/6] (este mod não traz missões/habilidades)')

    if mod.has('pstr', pstr_archive.MANIFEST_NAME, key='strings'):
        print('[4/6] bin.qpck (falas de missão e combate)...')
        data = mod.json('pstr', pstr_archive.MANIFEST_NAME)['strings']
        r = pstr_archive.apply(game.bin, data, {x['id']: x['translated'] for x in data}, progress_cb=_progress)
        _merge(undo['bin'], r['undo'])
        game.save_undo(undo)
        print(f"\n      {r['lines']} falas em {r['containers']} containers")
        for e in r['errors'][:10]:
            print(f'      aviso: {e}')
    else:
        print('[4/6] (este mod não traz as falas de missão)')

    print('[5/6] data.qpck (itens, enciclopédia)...')
    r = data_archive.apply(game.data, mod.path('data'))
    _merge(undo['data'], r['undo'])
    game.save_undo(undo)
    print(f"      {r['files']} tabelas")

    print('[6/6] Texturas (menu principal, menu de opções)...')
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
    if mod.has('texturas_pres', key=None):
        print('      texturas dentro dos .pres (tela de título, opções)...')
        tex = mod.json('texturas_pres', 'manifest.json')
        r = pres_textures.apply(game.bin, mod.path('texturas_pres'), tex)
        _merge(undo['bin'], r['undo'])
        game.save_undo(undo)
        n = r['files']
        if os.path.exists(game.patch):
            by_hash = {e.hash: e.index for e in qpck_archive.read_index(game.patch)}
            rp = pres_textures.apply(game.patch, mod.path('texturas_pres'), tex, by_hash)
            undo.setdefault('patch', {})
            _merge(undo['patch'], rp['undo'])
            game.save_undo(undo)
            r['errors'] += rp['errors']
            n += rp['files']
        print(f'      {n} texturas')
        for e in r['errors'][:10]:
            print(f'      aviso: {e}')
    undo.pop('incompleta', None)
    undo['versao'] = mod.info['versao']
    undo['instalado_em'] = date.today().isoformat()
    game.save_undo(undo)
    return True


def _ask(question, default=False):
    """Yes/no prompt; anything but an answer starting with s/y means `default`.
    No console (EOF) also means `default`."""
    try:
        answer = input(f'{question} [{"S/n" if default else "s/N"}] ').strip().lower()
    except EOFError:
        return default
    return default if not answer else answer[0] in 'sy'


def install_or_update(game, mod, assume_yes=False):
    """Install, or update an existing install. An update first undoes the
    previous version (restoring the original entries), so nothing stale is
    left behind, then installs the new one. All compatibility checks run
    BEFORE anything is undone, so a refused update leaves the game as it was."""
    check_game_closed(game)
    state = game.state()
    new = mod.info['versao']
    if state['installed']:
        old = state['version'] or 'sem número de versão'
        if state['incomplete']:
            print(f'Foi encontrada uma instalação INCOMPLETA (versão {old}), '
                  'provavelmente interrompida. Ela será refeita do zero.')
        elif state['version'] == new:
            print(f'A tradução v{new} já está instalada.')
            if not assume_yes and not _ask('Reinstalar mesmo assim?'):
                return False
        else:
            print(f'Está instalada a versão {old}; este pacote traz a v{new}.')
        print('A versão atual será desfeita automaticamente e a nova instalada em seguida.\n')

    print('Conferindo a versão do jogo...')
    _, problems = check(game, mod)
    if problems:
        print('\nNada foi alterado. A tradução NÃO pôde ser instalada:')
        for p in problems:
            print(f'  - {p}')
        return False

    if state['installed']:
        print('Desfazendo a versão instalada...')
        uninstall(game)
        print()
        if not assume_yes:
            print('Cada instalação deixa cerca de 2 GB de dados antigos no jogo.')
            if _ask('Liberar esse espaço agora? Demora alguns minutos e usa disco '
                    'temporariamente.'):
                compact(game)
                print()
    return install(game, mod)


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
    if undo.get('patch'):
        print(f"bin_patch.qpck: {qpck_archive.restore_entries(game.patch, undo['patch'])} entradas restauradas")
    if os.path.exists(orig):
        with open(orig, 'rb') as f:
            exe_text.write_exe(game.exe, f.read())
        print(f'{exe_name()} original restaurado')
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
    for path in [p for p in (game.bin, game.data, game.patch) if os.path.exists(p)]:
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
    game_profile.set_game(mod.info.get('jogo_chave', 'ger'))   # mods antigos não têm a chave: GER
    print(f"{mod.info['nome']}  v{mod.info['versao']}\n")

    folder = args[0] if args else find_game_dir()
    if not folder:
        folder = input('Pasta do jogo não encontrada. Cole o caminho da pasta '
                       f'"{game_folder()}": ').strip().strip('"')
    game = Game(folder)
    print(f'Jogo: {game.dir}\n')

    state = game.state()
    if state['installed']:
        ver = f"v{state['version']}" if state['version'] else 'versão anterior (sem número de versão)'
        extra = ' (INCOMPLETA, refaça a instalação)' if state['incomplete'] else ''
        print(f'Tradução instalada neste jogo: {ver}{extra}')
        if state['version'] == mod.info['versao'] and not state['incomplete']:
            print(f"Este pacote é a mesma versão (v{mod.info['versao']}).")
        else:
            print(f"Este pacote traz a v{mod.info['versao']}.")
    else:
        print('Tradução instalada neste jogo: nenhuma.')

    if '--instalar' in flags:
        choice = '1'
    elif '--desinstalar' in flags:
        choice = '2'
    else:
        print('\nO que deseja fazer?')
        if state['installed']:
            print('  1) Atualizar para esta versão   (desfaz a versão atual e instala a nova;')
            print('                                   você NÃO precisa desinstalar antes)')
        else:
            print('  1) Instalar a tradução')
        print('  2) Desinstalar                  (volta o jogo ao inglês original)')
        print('  3) Liberar espaço em disco      (só funciona com a tradução desinstalada)')
        print('\nFeche o jogo e a Steam em segundo plano antes de continuar.')
        choice = input('\nEscolha (1, 2 ou 3): ').strip()

    ok = {'1': lambda: install_or_update(game, mod, assume_yes='--instalar' in flags),
          '2': lambda: uninstall(game),
          '3': lambda: compact(game)}.get(choice, lambda: print('Opção inválida.'))()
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
