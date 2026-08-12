import json
import os

GECV_STR_LINE_SEP = '\r\n'


def parse_gecv_str(filepath: str) -> dict:
    """Parse a GECV_STR.bin file: one entry per line, 'ADDRESS_HEX,text\\r\\n',
    UTF-8, no BOM. The address is a variable-width hex string (no '0x'
    prefix) that GECV_STR.dll uses as a fixed in-process pointer slot — the
    same address always corresponds to the same in-game line, independent
    of language. Split on the FIRST comma only: the text itself may contain
    commas. Empty text after the comma is valid (blank line placeholder)."""
    if not os.path.exists(filepath):
        raise FileNotFoundError(f"Arquivo não encontrado: {filepath}")

    with open(filepath, 'rb') as f:
        raw = f.read()

    text = raw.decode('utf-8')
    lines = text.split(GECV_STR_LINE_SEP)
    # A trailing separator produces one empty element at the end; drop it,
    # but keep any deliberate empty *entries* (which have a comma).
    if lines and lines[-1] == '':
        lines = lines[:-1]

    strings = []
    for i, line in enumerate(lines):
        if ',' not in line:
            raise ValueError(
                f"Linha {i + 1} sem vírgula (formato esperado 'ENDERECO,texto'): {line!r}"
            )
        address, _, value = line.partition(',')
        strings.append({
            'id': i,
            'address': address,
            'original': value,
            'translated': '',
            'encoding': 'UTF-8',
        })

    return {
        'metadata': {
            'filename': os.path.basename(filepath),
            'string_count': len(strings),
            'encoding': 'UTF-8',
            'total_size': len(raw),
            'kind': 'gecv_str',
        },
        'strings': strings,
    }


def build_gecv_str(strings: list, output_path: str) -> str:
    """Rebuild a GECV_STR.bin from a list of {'address','original','translated'}
    dicts (same shape parse_gecv_str produces). Uses 'translated' when
    non-empty, otherwise falls back to 'original'. Preserves entry order and
    NEVER adds/removes addresses — GECV_STR.dll reads this line-by-line and
    keys everything off the address, so the set of addresses must match the
    game's expectations exactly."""
    # The original file terminates EVERY line with \r\n, including the last
    # one — not just a separator between entries. Match that exactly, or a
    # round-trip without translation silently drops 2 bytes off the end.
    with open(output_path, 'wb') as f:
        for s in strings:
            value = s['translated'] if s.get('translated') else s['original']
            f.write(f"{s['address']},{value}{GECV_STR_LINE_SEP}".encode('utf-8'))

    return output_path


def parse_gecv_title(filepath: str) -> dict:
    """Parse a GECV_TITLE.bin file: the ENTIRE file is one raw UTF-8 string
    (the game window title), no address prefix, no separator, no trailing
    terminator. Returned as a single-entry 'strings' list so it fits the
    same JSON shape as parse_gecv_str."""
    if not os.path.exists(filepath):
        raise FileNotFoundError(f"Arquivo não encontrado: {filepath}")

    with open(filepath, 'rb') as f:
        raw = f.read()

    text = raw.decode('utf-8')
    return {
        'metadata': {
            'filename': os.path.basename(filepath),
            'string_count': 1,
            'encoding': 'UTF-8',
            'total_size': len(raw),
            'kind': 'gecv_title',
        },
        'strings': [{
            'id': 0,
            'address': None,
            'original': text,
            'translated': '',
            'encoding': 'UTF-8',
        }],
    }


def build_gecv_title(text: str, output_path: str) -> str:
    """Write a GECV_TITLE.bin: raw UTF-8 bytes of `text`, no trailing
    separator, matching the original file's exact shape."""
    with open(output_path, 'wb') as f:
        f.write(text.encode('utf-8'))
    return output_path


def export_json(filepath: str, output_path: str, kind: str = None) -> str:
    """Parse a GECV_STR.bin or GECV_TITLE.bin and write a JSON translation
    file, mirroring tr2_parser.export_json(). `kind` forces 'str' or
    'title'; if omitted, autodetected from the filename."""
    kind = kind or _detect_kind(filepath)
    parsed = parse_gecv_str(filepath) if kind == 'str' else parse_gecv_title(filepath)
    exportable = {'metadata': parsed['metadata'], 'strings': parsed['strings']}
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(exportable, f, indent=2, ensure_ascii=False)
    return output_path


def _detect_kind(filepath: str) -> str:
    name = os.path.basename(filepath).upper()
    if 'TITLE' in name:
        return 'title'
    return 'str'
