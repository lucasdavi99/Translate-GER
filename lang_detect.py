from langdetect import detect_langs, DetectorFactory, LangDetectException

# langdetect is probabilistic by default; fix the seed for deterministic results.
DetectorFactory.seed = 0

MIN_SAMPLE_CHARS = 40
MAX_SAMPLE_CHARS = 500
MIN_CONFIDENCE = 0.5


def is_english(strings_data: list[dict]) -> bool:
    """Detecta se o conteúdo majoritário de um .tr2 parece estar em inglês.

    Em caso de incerteza (amostra curta demais ou baixa confiança), retorna
    True para não bloquear a importação de conteúdo que poderia ser inglês.
    """
    sample_parts = []
    sample_len = 0
    for s in strings_data:
        text = (s.get('original') or '').strip()
        if len(text) < 2:
            continue
        sample_parts.append(text)
        sample_len += len(text)
        if sample_len >= MAX_SAMPLE_CHARS:
            break

    sample = ' '.join(sample_parts)
    if len(sample) < MIN_SAMPLE_CHARS:
        return True

    try:
        candidates = detect_langs(sample)
    except LangDetectException:
        return True

    if not candidates:
        return True

    top = candidates[0]
    if top.prob < MIN_CONFIDENCE:
        return True

    return top.lang == 'en'
