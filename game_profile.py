"""
Perfil do jogo em tradução. As ferramentas servem a mais de um jogo da série;
o que muda de um para o outro fica aqui, e o resto do código só lê o perfil.

Escolha do jogo: variável de ambiente TRANSLATE_GAME ('ger' = padrão, 'ge2rb')
ou `python main.py --jogo ge2rb ...`. Cada jogo tem o seu próprio banco
(translations.db / translations_ge2rb.db); TRANSLATE_DB ainda sobrescreve.
"""
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

PROFILES = {
    'ger': {
        'name': 'God Eater Resurrection',
        'exe': 'GER.exe',
        'folder': 'GOD EATER RESURRECTION',     # pasta em steamapps/common
        'dist': 'GER-PTBR',
        'textures': True,                        # índices de textura conhecidos (texture_tool.KNOWN)
        'db': 'translations.db',
        # .kst que existem só como entrada avulsa do bin.qpck (sem gêmea nos .pres):
        # nome -> índice da entrada em inglês. Achadas pelo texto, ver kst_archive.
        'kst_standalone': {'mission': 28389, 'names': 36916, 'article': 89955},
    },
    'ge2rb': {
        'name': 'God Eater 2 Rage Burst',
        'exe': 'GE2RB.exe',
        'folder': 'GOD EATER 2 Rage Burst',
        'dist': 'GE2RB-PTBR',
        # Texturas avulsas do bin.qpck (índice -> descrição), com PNGs em textures_ge2rb/<índice>_ptbr.png
        'textures': {28867: 'Title_Menu_Text (menu principal)'},
        # Texturas com texto que ficam DENTRO de um .pres (ver pres_textures.py)
        'pres_textures': [
            {'key': 'Title_Start', 'qpck_index': 85185, 'set': 2, 'entry_index': 51,
             'path': 'm001_Title/ssa/pc/ps4_en/fromtga/Title_Start.gnf',
             'desc': 'Tela de título (PRESS ANY BUTTON)'},
            {'key': 'Options_Menu_Text', 'qpck_index': 85185, 'set': 2, 'entry_index': 186,
             'path': 'm001_Title/ssa/pc/ps4_en/fromtga/Options_Menu_Text.gnf',
             'desc': 'Menu de opções'},
        ],
        'db': 'translations_ge2rb.db',
        # skill/skill_effect/mission_tgs/article_ex casam por conteúdo com os .pres;
        # 'article' do GE2RB não tem texto legível (itens ficam em article_ex).
        'kst_standalone': {'mission': 44174, 'names': 140882},
        # Os mesmos .kst nos outros idiomas (entradas avulsas), para os limites de tamanho
        'kst_twins': {'mission.kst': [38573, 64554, 88049, 96238, 138703],
                      'names.kst': [17311, 26809, 37415, 111599, 135725]},
        # Sem layout de colunas conhecido: limite só por string (mais conservador)
        'kst_strict': True,
    },
}

_current = os.environ.get('TRANSLATE_GAME', 'ger').lower()


def set_game(key: str):
    """Troca o jogo em uso (também aponta o db.py para o banco do jogo)."""
    global _current
    key = (key or 'ger').lower()
    if key not in PROFILES:
        raise ValueError(f"Jogo desconhecido: {key!r} (opções: {', '.join(PROFILES)})")
    _current = key
    os.environ['TRANSLATE_GAME'] = key
    import sys
    if 'db' in sys.modules:      # o instalador não usa banco: não importa o db à toa
        sys.modules['db'].DB_PATH = db_path()


def key() -> str:
    return _current if _current in PROFILES else 'ger'


def get() -> dict:
    return PROFILES[key()]


def db_path() -> str:
    return os.environ.get('TRANSLATE_DB') or os.path.join(BASE_DIR, get()['db'])


def exe_name() -> str:
    return get()['exe']
