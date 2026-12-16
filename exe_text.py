"""
Text that is compiled into GER.exe itself (title menu, character creation,
options, the help line at the bottom of menus, combat chatter...) — translated
by patching the executable directly, without the Chinese mod's
dinput8.dll/GECV_STR.dll runtime hook.

How the text is stored (confirmed by reading GER.exe, Steam build):
  - Every line is a static `const char *msg[6]` in the .text section: six
    absolute pointers (ImageBase 0x400000, no relocations) in the order
    EN, FR, IT, DE, ES, RU, each to a null-terminated UTF-8 string in the
    .xcode section. Code references the array by address and indexes it by
    the language setting, so the entries carry no id of their own.
  - All of those arrays sit back to back in one contiguous table (~3600
    entries). The addresses GECV_STR.bin uses are exactly the EN slot of
    these entries (module-relative, e.g. 011A08C8) — the Chinese mod's DLL
    just overwrites that pointer at runtime. We do the same thing on disk.

Patching: the PT-BR strings go into a new read-only section (.ptbr) appended
to the exe, and only the EN slot of each translated entry is repointed to
it. Nothing else in the file moves, the original strings stay in place
(FR/IT/... and any untranslated EN line are untouched), and the result has
no size limit per line.

The pristine exe is kept next to the game's as GER.exe.orig; every apply
rebuilds from that copy, so applying again never stacks patches, and
exe-revert just copies it back.
"""
import os
import re
import shutil
import struct
import tempfile

IMAGE_BASE = 0x400000
LANGS = ('EN', 'FR', 'IT', 'DE', 'ES', 'RU')
ENTRY_SIZE = 4 * len(LANGS)
SECTION_NAME = b'.ptbr'
BACKUP_SUFFIX = '.orig'
FILE_KIND = 'exe_str'
import game_profile


def __getattr__(name):   # DB_FILENAME depende do jogo escolhido (game_profile), não do import
    if name == 'DB_FILENAME':
        return f'{game_profile.exe_name()} [texto do executável]'
    raise AttributeError(name)


# One entry known to sit inside the table, used to find it: the title menu's
# "New Game" array starts with these two strings.
ANCHOR = (b'New Game', b'Nouvelle partie')

_FORMAT_TOKEN = re.compile(r'%[-+0 #]*[0-9]*(?:\.[0-9]+)?[dsfxXcu]')


class Pe:
    """Just enough PE32 parsing to map file offsets <-> VAs and append a
    section."""

    def __init__(self, data: bytes):
        self.data = data
        if data[:2] != b'MZ':
            raise ValueError('Não é um executável (sem cabeçalho MZ)')
        self.pe = struct.unpack_from('<I', data, 0x3C)[0]
        if data[self.pe:self.pe + 4] != b'PE\0\0':
            raise ValueError('Não é um executável PE')
        self.nsec = struct.unpack_from('<H', data, self.pe + 6)[0]
        self.opt = self.pe + 24
        opt_size = struct.unpack_from('<H', data, self.pe + 20)[0]
        if struct.unpack_from('<H', data, self.opt)[0] != 0x10B:
            raise ValueError('Esperado PE32 (32-bit)')
        self.image_base = struct.unpack_from('<I', data, self.opt + 28)[0]
        self.sect_align = struct.unpack_from('<I', data, self.opt + 32)[0]
        self.file_align = struct.unpack_from('<I', data, self.opt + 36)[0]
        self.size_of_headers = struct.unpack_from('<I', data, self.opt + 60)[0]
        self.sec_table = self.opt + opt_size
        self.sections = []
        for i in range(self.nsec):
            o = self.sec_table + i * 40
            name, vsize, va, rsize, raw = struct.unpack_from('<8sIIII', data, o)
            self.sections.append({'name': name.rstrip(b'\0'), 'vsize': vsize, 'va': va,
                                  'rsize': rsize, 'raw': raw})

    def section(self, name: bytes):
        return next((s for s in self.sections if s['name'] == name), None)

    def off_to_va(self, off: int):
        for s in self.sections:
            if s['raw'] <= off < s['raw'] + s['rsize']:
                return self.image_base + s['va'] + off - s['raw']
        return None

    def va_to_off(self, va: int):
        rva = va - self.image_base
        for s in self.sections:
            if s['va'] <= rva < s['va'] + min(s['vsize'], s['rsize']) and s['rsize']:
                return s['raw'] + rva - s['va']
        return None

    def cstr(self, va: int, limit: int = 8192):
        off = self.va_to_off(va)
        if off is None:
            return None
        end = self.data.find(b'\0', off, off + limit)
        if end < 0:
            return None
        try:
            return self.data[off:end].decode('utf-8')
        except UnicodeDecodeError:
            return None


def _align(n: int, a: int) -> int:
    return (n + a - 1) // a * a


def find_table(pe: Pe):
    """(start_offset, end_offset_exclusive) of the message table, found by
    locating the "New Game" entry and walking outward while every slot of
    the neighbouring entries still points at a valid UTF-8 string."""
    def str_va(s: bytes):
        pos = pe.data.find(b'\0' + s + b'\0')
        return None if pos < 0 else pe.off_to_va(pos + 1)

    va0, va1 = (str_va(s) for s in ANCHOR)
    anchor = -1
    if va0 is not None and va1 is not None:
        anchor = pe.data.find(struct.pack('<II', va0, va1))
    if anchor < 0 and va0 is not None:
        # GE2RB.exe: o menu inicial tem só o inglês, com os 6 ponteiros iguais.
        anchor = pe.data.find(struct.pack('<6I', *([va0] * 6)))
    if anchor < 0:
        raise ValueError('Tabela de textos não encontrada — este executável é de outra versão?')

    def valid(off):
        if off < 0 or off + ENTRY_SIZE > len(pe.data):
            return False
        ptrs = struct.unpack_from('<6I', pe.data, off)
        return all(pe.cstr(p) is not None for p in ptrs)

    lo = anchor
    while valid(lo - ENTRY_SIZE):
        lo -= ENTRY_SIZE
    hi = anchor
    while valid(hi + ENTRY_SIZE):
        hi += ENTRY_SIZE
    return lo, hi + ENTRY_SIZE


def _is_text(s: str) -> bool:
    """Skip what isn't a translatable line: the virtual keyboard's
    one-character entries (some are raw UTF-16 code units), placeholders
    and the '[NO TRANSLATION]' marker the game itself uses."""
    if not s or s in ('[NO TRANSLATION]', '<empty>'):
        return False
    if any(ord(c) < 0x20 and c != '\n' for c in s):
        return False
    return re.search(r'[A-Za-z]{2}', s) is not None


def read_entries(exe_path: str):
    """All translatable EN lines of the table, in table order:
    [{'id', 'address', 'original'}]. 'address' is the module-relative VA of
    the entry (= its EN slot), formatted like GECV_STR.bin's addresses."""
    with open(exe_path, 'rb') as f:
        pe = Pe(f.read())
    if pe.section(SECTION_NAME):
        raise ValueError(f'{exe_path} já está traduzido (tem a seção {SECTION_NAME.decode()}); '
                         f'use o {os.path.basename(exe_path)}{BACKUP_SUFFIX}')
    lo, hi = find_table(pe)
    out = []
    for off in range(lo, hi, ENTRY_SIZE):
        en = pe.cstr(struct.unpack_from('<I', pe.data, off)[0])
        if not _is_text(en):
            continue
        out.append({'id': len(out), 'address': f'{pe.off_to_va(off) - IMAGE_BASE:08X}',
                    'original': en})
    return out


def check_translation(original: str, translated: str):
    """Problems that would break the game if this translation were written."""
    issues = []
    if sorted(_FORMAT_TOKEN.findall(original)) != sorted(_FORMAT_TOKEN.findall(translated)):
        issues.append(f'marcadores {_FORMAT_TOKEN.findall(original)} → '
                      f'{_FORMAT_TOKEN.findall(translated)}')
    if '\0' in translated:
        issues.append('contém caractere nulo')
    return issues


def build_patched(src: bytes, translations: dict) -> tuple[bytes, int]:
    """Return (patched exe bytes, number of entries repointed).

    `translations` maps address ('011A08C8') -> PT-BR text. Every address must
    be an entry of the table whose EN slot is repointed; unknown addresses
    raise instead of silently writing somewhere else."""
    pe = Pe(src)
    if pe.section(SECTION_NAME):
        raise ValueError('O executável de origem já contém a seção de tradução')
    if not translations:
        # Uma seção vazia (tamanho 0) deixa o PE inválido: o Windows/Steam
        # recusam abrir ("Plataforma inválida"). Sem textos, o exe fica intacto.
        return bytes(src), 0
    lo, hi = find_table(pe)

    # Overlay data after the last section (signatures, appended payloads)
    # would end up inside the new section — refuse rather than corrupt it.
    last = max(pe.sections, key=lambda s: s['raw'] + s['rsize'])
    if last['raw'] + last['rsize'] != len(src):
        raise ValueError('O executável tem dados extras após a última seção; não é seguro modificar')
    if pe.sec_table + (pe.nsec + 1) * 40 > pe.size_of_headers:
        raise ValueError('Sem espaço no cabeçalho para uma nova seção')

    sec_raw = _align(len(src), pe.file_align)
    sec_rva = _align(max(s['va'] + s['vsize'] for s in pe.sections), pe.sect_align)

    blob = bytearray()
    placed = {}
    patches = []
    for address, text in translations.items():
        off = pe.va_to_off(int(address, 16) + IMAGE_BASE)
        if off is None or not lo <= off < hi or (off - lo) % ENTRY_SIZE:
            raise ValueError(f'Endereço {address} não é uma entrada da tabela de textos')
        if text not in placed:
            placed[text] = len(blob)
            blob += text.encode('utf-8') + b'\0'
        patches.append((off, IMAGE_BASE + sec_rva + placed[text]))

    out = bytearray(src)
    for off, va in patches:
        struct.pack_into('<I', out, off, va)

    raw_size = _align(len(blob), pe.file_align)
    out += b'\0' * (sec_raw - len(out))
    out += bytes(blob) + b'\0' * (raw_size - len(blob))

    hdr = pe.sec_table + pe.nsec * 40
    IMAGE_SCN_CNT_INITIALIZED_DATA, IMAGE_SCN_MEM_READ = 0x40, 0x40000000
    struct.pack_into('<8sIIIIIIHHI', out, hdr, SECTION_NAME, len(blob), sec_rva, raw_size,
                     sec_raw, 0, 0, 0, 0, IMAGE_SCN_CNT_INITIALIZED_DATA | IMAGE_SCN_MEM_READ)
    struct.pack_into('<H', out, pe.pe + 6, pe.nsec + 1)
    struct.pack_into('<I', out, pe.opt + 56, _align(sec_rva + len(blob), pe.sect_align))  # SizeOfImage
    init_data = struct.unpack_from('<I', out, pe.opt + 8)[0]
    struct.pack_into('<I', out, pe.opt + 8, init_data + raw_size)
    return bytes(out), len(patches)


def verify_patched(data: bytes, translations: dict):
    """Re-read the patched exe and confirm every EN slot now resolves to its
    PT-BR text. Returns a list of mismatches (empty = OK)."""
    pe = Pe(data)
    bad = []
    for address, text in translations.items():
        off = pe.va_to_off(int(address, 16) + IMAGE_BASE)
        got = pe.cstr(struct.unpack_from('<I', data, off)[0])
        if got != text:
            bad.append(address)
    return bad


def backup_path(game_exe: str) -> str:
    return game_exe + BACKUP_SUFFIX


def ensure_backup(game_exe: str) -> str:
    """Create GER.exe.orig from the current GER.exe the first time (only if
    that exe is still unmodified). Returns the pristine copy's path."""
    bak = backup_path(game_exe)
    if not os.path.exists(bak):
        with open(game_exe, 'rb') as f:
            if Pe(f.read()).section(SECTION_NAME):
                raise ValueError(f'{game_exe} já está modificado e não existe {bak}; '
                                 'verifique os arquivos do jogo pela Steam para recuperar o original')
        shutil.copy2(game_exe, bak)
    return bak


def write_exe(game_exe: str, data: bytes):
    """Atomically replace the game's exe (fails cleanly if the game is open)."""
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(game_exe), suffix='.tmp')
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
        os.replace(tmp, game_exe)
    except PermissionError:
        os.unlink(tmp)
        raise PermissionError(f'Não foi possível gravar {game_exe} — o jogo está aberto?')
    except Exception:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def import_to_db(exe_path: str) -> int:
    import db
    src = backup_path(exe_path) if os.path.exists(backup_path(exe_path)) else exe_path
    entries = read_entries(src)
    db.upsert_file(__getattr__('DB_FILENAME'), exe_path, name_field=game_profile.exe_name(), encoding='UTF-8',
                   string_count=len(entries), strings_data=entries, is_translatable=True,
                   file_kind=FILE_KIND)
    return len(entries)


def apply_from_db(game_exe: str, require_review: bool = True) -> dict:
    """Patch the game's GER.exe with the database's PT-BR translations."""
    import db
    with db.get_conn() as conn:
        finfo = conn.execute('SELECT * FROM files WHERE file_kind=?', (FILE_KIND,)).fetchone()
        if not finfo:
            raise ValueError('Texto do executável ainda não importado (rode exe-import)')
        if require_review and not finfo['reviewed']:
            return {'pending': True, 'patched': 0, 'rejected': []}
        rows = conn.execute("""SELECT address, original, translated FROM strings
                               WHERE file_id=? AND translated != '' AND address IS NOT NULL""",
                            (finfo['id'],)).fetchall()

    translations, rejected = {}, []
    for r in rows:
        if r['translated'] == r['original']:
            continue
        issues = check_translation(r['original'], r['translated'])
        if issues:
            rejected.append(f"{r['address']} {r['original'][:40]!r}: {'; '.join(issues)}")
            continue
        translations[r['address']] = r['translated']

    bak = ensure_backup(game_exe)
    with open(bak, 'rb') as f:
        src = f.read()
    patched, n = build_patched(src, translations)
    bad = verify_patched(patched, translations)
    if bad:
        raise ValueError(f'Verificação falhou em {len(bad)} entrada(s): {bad[:5]}')
    write_exe(game_exe, patched)
    return {'pending': False, 'patched': n, 'rejected': rejected, 'backup': bak}


def apply_markers(game_exe: str) -> int:
    """Diagnostic build: prefix every line with its string_index ('#2573 Exit
    Game') so a look at any screen tells which text comes from GER.exe (and
    which DB row it is) and which comes from somewhere else (.qpck, texture)."""
    bak = ensure_backup(game_exe)
    markers = {e['address']: f"#{e['id']} {e['original']}" for e in read_entries(bak)}
    with open(bak, 'rb') as f:
        patched, n = build_patched(f.read(), markers)
    write_exe(game_exe, patched)
    return n


def revert(game_exe: str):
    bak = backup_path(game_exe)
    if not os.path.exists(bak):
        raise FileNotFoundError(f'{bak} não existe — nada a reverter')
    with open(bak, 'rb') as f:
        write_exe(game_exe, f.read())
