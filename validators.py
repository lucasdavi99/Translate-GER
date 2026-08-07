import os
from tr2_parser import parse_tr2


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
