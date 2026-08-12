import os
from tr2_parser import parse_tr2
from gecv_str_parser import parse_gecv_str


def validate_tr2(filepath: str) -> list:
    """Structural validation of a .tr2 file: parses it with the real
    column-table format and checks the invariants the game's own loader
    relies on (16-byte column alignment, offsets in range)."""
    if not os.path.exists(filepath):
        return [f"Arquivo não encontrado: {filepath}"]

    try:
        parsed = parse_tr2(filepath)
    except ValueError as e:
        return [str(e)]

    issues = []
    for col in parsed['_internal']['columns']:
        size = col.get('csize')
        if size is None:
            continue
        if size % 16 != 0:
            issues.append(
                f"Coluna id={col['id']} ({col.get('name', '?')}): "
                f"tamanho {size} bytes não é múltiplo de 16 — o jogo pode rejeitar esse bloco."
            )

    return issues


def check_structure(filepath: str) -> list:
    """Checks that a byte-for-byte round-trip cannot catch.

    A malformed file is often self-consistent: rebuilding it reproduces the
    same wrong bytes, so verify_roundtrip() passes while the game still
    crashes. The gap between the offset table and the first string is the
    clearest case — every real table keeps 8 bytes there for last_mark, and a
    file missing them round-trips perfectly but reads as garbage in-game.
    """
    from constants import COLUMN_HEADER_SIZE
    from tr2_parser import parse_tr2

    try:
        parsed = parse_tr2(filepath)
    except ValueError as e:
        if 'não traduzível' in str(e):
            return []
        return [f"Não foi possível analisar: {e}"]
    except Exception as e:
        return [f"Não foi possível analisar: {e}"]

    issues = []
    for col in parsed['_internal']['columns']:
        if not col.get('editable'):
            continue
        gap = col.get('gap')
        if gap is None:
            continue
        if len(gap) < 8:
            issues.append(
                f"Coluna {col['id']} ({col.get('name')}): faltam os {8 - len(gap)} byte(s) do "
                f"last_mark entre a tabela de offsets e as strings — o jogo trava ao carregar "
                f"esta tabela. Reinjete o arquivo para reparar."
            )
    return issues


def verify_roundtrip(filepath: str) -> list:
    """Rebuild a .tr2 from itself with no translations; the result must be
    byte-identical to the input.

    This is the check that catches structural mistakes the other validators
    miss. A file can have the right length, the right string count and pass
    validate_tr2() while every cell pointer is shifted by a few bytes — the
    game then reads garbage and crashes, but only in the scene that happens to
    load that table. Comparing bytes is the only way to catch it without
    playing through the whole game.
    """
    import json
    import tempfile
    from tr2_parser import export_json
    from tr2_injector import inject_tr2

    if not os.path.exists(filepath):
        return [f"Arquivo não encontrado: {filepath}"]

    tmp_json = tmp_out = None
    try:
        fd, tmp_json = tempfile.mkstemp(suffix='.json')
        os.close(fd)
        fd, tmp_out = tempfile.mkstemp(suffix='.tr2')
        os.close(fd)
        export_json(filepath, tmp_json)
        inject_tr2(tmp_json, filepath, tmp_out)
        with open(filepath, 'rb') as f:
            original = f.read()
        with open(tmp_out, 'rb') as f:
            rebuilt = f.read()
    except ValueError as e:
        # Files with no translatable column are not a round-trip failure.
        if 'não traduzível' in str(e):
            return []
        return [f"Falha ao reconstruir: {e}"]
    except Exception as e:
        return [f"Falha ao reconstruir: {e}"]
    finally:
        for p in (tmp_json, tmp_out):
            if p and os.path.exists(p):
                os.unlink(p)

    if original == rebuilt:
        return []

    issues = [f"Round-trip divergente: {len(original)} bytes originais vs {len(rebuilt)} reconstruídos"]
    diffs = [i for i in range(min(len(original), len(rebuilt))) if original[i] != rebuilt[i]]
    if diffs:
        issues.append(f"  primeiro byte diferente em {diffs[0]:#x} ({len(diffs)} bytes divergentes)")
    return issues


def validate_folder(folder: str, progress_cb=None) -> dict:
    """Round-trip every .tr2 in a folder. Run this after touching the parser
    or the injector, and before shipping a translation."""
    files = sorted(f for f in os.listdir(folder) if f.endswith('.tr2'))
    ok, failed = 0, {}
    for i, name in enumerate(files):
        path = os.path.join(folder, name)
        issues = check_structure(path) + verify_roundtrip(path)
        if issues:
            failed[name] = issues
        else:
            ok += 1
        if progress_cb:
            progress_cb(i + 1, len(files))
    return {'total': len(files), 'ok': ok, 'failed': failed}


def validate_gecv_str(filepath: str) -> list:
    """Structural validation of a GECV_STR.bin: parses it (which already
    rejects lines without a comma) and checks the one extra invariant the
    parser doesn't: no duplicate addresses. GECV_STR.dll keys writes off the
    address, so a duplicate means one of the two entries is silently lost."""
    if not os.path.exists(filepath):
        return [f"Arquivo não encontrado: {filepath}"]

    try:
        parsed = parse_gecv_str(filepath)
    except ValueError as e:
        return [str(e)]

    seen = {}
    issues = []
    for s in parsed['strings']:
        addr = s['address']
        if addr in seen:
            issues.append(f"Endereço duplicado: {addr} (linhas {seen[addr] + 1} e {s['id'] + 1})")
        else:
            seen[addr] = s['id']

    return issues
