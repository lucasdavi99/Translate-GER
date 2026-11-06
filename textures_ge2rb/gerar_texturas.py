"""
Gera as texturas PT-BR do GE2RB a partir dos PNGs originais (*_original.png,
exportados do .pres com `main.py --jogo ge2rb pres-tex-export`).

Cada textura é redesenhada só na região do texto em inglês (o resto do atlas
fica intacto). Se o texto novo não couber na largura do original ele é
comprimido na horizontal, para não vazar do recorte que o layout do jogo faz.

  python textures_ge2rb/gerar_texturas.py
  → textures_ge2rb/<nome>_ptbr.png (+ _preview.png sobre fundo claro)
"""
import os

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
FONTS = os.path.join(os.environ.get('WINDIR', r'C:\Windows'), 'Fonts')
SERIF = os.path.join(FONTS, 'times.ttf')
TECH = os.path.join(FONTS, 'bahnschrift.ttf')

INK = (76, 53, 54, 255)        # marrom das Opções
BLACK = (2, 1, 2, 255)         # preto do "PRESS ANY BUTTON"


def _bbox(im, box, thr=40):
    a = im.crop(box).split()[3].point(lambda v: 255 if v > thr else 0).getbbox()
    return a and (a[0] + box[0], a[1] + box[1], a[2] + box[0], a[3] + box[1])


def _text_mask(text, font, small_font=None, upper=True):
    """Máscara L do texto. Com small_font, minúsculas viram versalete."""
    parts, x = [], 0
    for ch in text:
        f = small_font if (small_font and ch.islower()) else font
        c = ch.upper() if upper else ch
        parts.append((x, c, f))
        x += f.getlength(c) + 1
    mask = Image.new('L', (int(x) + 8, int(font.size * 1.6)), 0)
    d = ImageDraw.Draw(mask)
    base = int(font.size * 1.2)
    for px, c, f in parts:
        d.text((px, base), c, font=f, fill=255, anchor='ls')
    return mask


def redraw(im, box, text, color, font_path, cap_h, small_caps=False, align='left', variation=None, upper=True):
    """Apaga o texto original dentro de `box` (x0,y0,x1,y1) e desenha `text`
    com a altura de maiúscula `cap_h`, preso à largura/altura da caixa."""
    x0, y0, x1, y1 = box
    clear = Image.new('RGBA', (x1 - x0, y1 - y0), (0, 0, 0, 0))
    im.paste(clear, (x0, y0))

    size = round(cap_h / 0.69)
    font = ImageFont.truetype(font_path, size)
    if variation:
        font.set_variation_by_name(variation)
    small = ImageFont.truetype(font_path, round(size * 0.78)) if small_caps else None
    mask = _text_mask(text, font, small, upper)
    ink = mask.getbbox()
    mask = mask.crop(ink)
    max_w, max_h = x1 - x0, y1 - y0
    if mask.width > max_w or mask.height > max_h:    # comprime só o necessário
        mask = mask.resize((min(mask.width, max_w), min(mask.height, max_h)), Image.LANCZOS)
    px = x0 if align == 'left' else x0 + (max_w - mask.width) // 2
    py = y0 + (max_h - mask.height) // 2
    layer = Image.new('RGBA', mask.size, color)
    layer.putalpha(mask)
    im.alpha_composite(layer, (px, py))


def _save(im, name):
    out = os.path.join(HERE, f'{name}_ptbr.png')
    im.save(out)
    prev = Image.new('RGBA', im.size, (235, 232, 215, 255))
    prev.alpha_composite(im)
    prev.convert('RGB').save(os.path.join(HERE, f'{name}_ptbr_preview.png'))


def title_start():
    im = Image.open(os.path.join(HERE, 'Title_Start_original.png')).convert('RGBA')
    box = _bbox(im, (300, 0, 720, 54))                      # só a linha do texto
    redraw(im, (box[0] - 4, box[1] - 4, box[2] + 4, box[3] + 4), 'APERTE UM BOTÃO', BLACK,
           TECH, cap_h=box[3] - box[1] - 2, align='center', variation='Bold')
    _save(im, 'Title_Start')


def options_menu():
    im = Image.open(os.path.join(HERE, 'Options_Menu_Text_original.png')).convert('RGBA')
    rows = [((0, 0, 1024, 80), 'Menu de Opções', True),
            ((0, 260, 1024, 320), 'JOGABILIDADE', False),
            ((0, 325, 1024, 385), 'CONTROLES', False),
            ((0, 390, 1024, 450), 'ÁUDIO/VÍDEO', False)]
    # medir tudo antes de apagar qualquer coisa
    measured = [(_bbox(im, r), t, sc) for r, t, sc in rows]
    for b, text, sc in measured:
        # folga vertical pros acentos (Á, Õ) sem invadir o item vizinho
        redraw(im, (b[0], b[1] - 8, b[2] + 40, b[3] + 8), text, INK, SERIF,
               cap_h=(b[3] - b[1]) * 0.86 if sc else 33, small_caps=sc)   # itens: altura de maiúscula fixa
    _save(im, 'Options_Menu_Text')


BROWN = (76, 53, 54, 255)
WHITE = (239, 239, 239, 255)
ROW = 64


def title_menu():
    """Menu principal (bin.qpck #28867, textura avulsa; faixas de 64 px)."""
    im = Image.open(os.path.join(HERE, 'Title_Menu_Text_original.png')).convert('RGBA')
    # (linha, x_ini, x_fim, texto, cor, versalete?, minúsculas?) — x_fim = onde termina o inglês
    labels = [
        (0, 0, 1024, 'Menu Principal', BROWN, True, True),
        (1, 0, 1024, 'Menu Principal', WHITE, False, False),
        (2, 0, 1024, 'Criação de Personagem', BROWN, True, True),
        (3, 0, 1024, 'Criação de Personagem', WHITE, False, False),
        (4, 0, 400, 'Novo Jogo', BROWN, True, True),
        (4, 400, 1024, 'Opções', BROWN, True, True),
        (5, 0, 400, 'Continuar', BROWN, True, True),
        (6, 0, 400, 'Continuar', BROWN, True, True),
        (7, 0, 1024, 'TROCAR AVATAR NO MODO REPOUSO', WHITE, False, True),
        (8, 0, 1024, 'IMPORTAR DADOS SALVOS', WHITE, False, True),
        (9, 0, 1024, 'INSTALAR DADOS DO JOGO', WHITE, False, True),
        (10, 0, 400, 'Sair do Jogo', BROWN, True, True),
        (11, 0, 1024, 'Enviar/Baixar Dados Salvos', WHITE, True, True),
    ]
    original = im.copy()
    for row, xa, xb, text, color, smallcaps, upper in labels:
        b = _bbox(original, (xa, row * ROW, xb, (row + 1) * ROW))
        h = b[3] - b[1]
        small_row = row in (1, 3)                       # títulos pequenos em caixa mista
        cap = 22 if small_row else (38 if row in (7, 8, 9) else h * 0.86)
        y0, y1 = max(row * ROW + 1, b[1] - 6), min((row + 1) * ROW - 1, b[3] + 6)
        redraw(im, (b[0], y0, b[2], y1), text, color, SERIF, cap_h=cap,
               small_caps=smallcaps and not small_row, upper=not small_row)
    # tarjas: refaz o texto branco dentro da pílula marrom
    for row, text in ((5, 'UM JOGADOR'), (6, 'MULTIJOGADOR')):
        pill = _bbox(original, (400, row * ROW, 1024, (row + 1) * ROW))
        _repaint_pill(im, pill, text)
    _save(im, 'Title_Menu_Text')


def _repaint_pill(im, pill, text):
    x0, y0, x1, y1 = pill
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((x0, y0, x1 - 1, y1 - 1), radius=(y1 - y0) // 2, fill=BROWN)
    font = ImageFont.truetype(TECH, 38)
    try:
        font.set_variation_by_name('Bold Condensed')
    except Exception:
        pass
    mask = Image.new('L', (int(font.getlength(text)) + 8, 70), 0)
    ImageDraw.Draw(mask).text((2, 52), text, font=font, fill=255, anchor='ls')
    mask = mask.crop(mask.getbbox())
    max_w = (x1 - x0) - 40
    if mask.width > max_w:
        mask = mask.resize((max_w, mask.height), Image.LANCZOS)
    layer = Image.new('RGBA', mask.size, (255, 255, 255, 255))
    layer.putalpha(mask)
    im.alpha_composite(layer, (x0 + ((x1 - x0) - mask.width) // 2, y0 + ((y1 - y0) - mask.height) // 2))


if __name__ == '__main__':
    title_start()
    options_menu()
    title_menu()
    print('ok')
