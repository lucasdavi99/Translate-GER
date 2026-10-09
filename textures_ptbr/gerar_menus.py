"""
Gera as texturas PT-BR do menu principal (bin.qpck #18575, Title_Menu_Text) e
do menu de opções (#20593, Options_Menu_Text) a partir do PNG original
exportado com `main.py tex-export`.

Cada item do atlas é uma faixa de 64 px de altura; o layout do jogo
(Ssa_MainMenu_Category_Main.ssq) recorta um retângulo dela, em unidades de
1/4 de pixel do atlas. O texto novo é desenhado dentro desse retângulo — se
não couber na largura, é comprimido na horizontal em vez de vazar para o
recorte vizinho.

Uso:
  python main.py tex-export <bin.qpck> 18575 textures_ptbr/18575_original.png
  python main.py tex-export <bin.qpck> 20593 textures_ptbr/20593_original.png
  python textures_ptbr/gerar_menus.py
  → textures_ptbr/18575_ptbr.png, textures_ptbr/20593_ptbr.png (+ _preview.png)
"""
import os

from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
FONTS = os.path.join(os.environ.get('WINDIR', r'C:\Windows'), 'Fonts')
SERIF = os.path.join(FONTS, 'times.ttf')
BADGE = os.path.join(FONTS, 'bahnschrift.ttf')

GOLD = (222, 213, 165, 255)
SILVER = (205, 205, 200, 255)
SHADOW = (40, 38, 25, 200)
PILL = (200, 193, 148, 255)

ROW_H = 64
CAP = 62            # tamanho da fonte das maiúsculas cheias (~42 px de altura, como o original)
SMALL = 0.78        # proporção do versalete
BASELINE = 52       # linha de base dentro da faixa (igual ao original)

# (linha, x_inicial, x_limite, texto, cor) — x_limite = fim do recorte do layout
MENU_PRINCIPAL = [
    (0, 14, 1024, 'Menu Principal', GOLD),
    (2, 14, 1024, 'Criação de Personagem', GOLD),
    (3, 68, 384, 'Sair do Jogo', GOLD),
    (4, 68, 368, 'Novo Jogo', GOLD),
    (4, 408, 744, 'Opções', GOLD),
    (5, 68, 400, 'Continuar', GOLD),
    (6, 68, 400, 'Continuar', GOLD),
    (7, 68, 1024, 'Trocar Avatar no Modo Repouso', SILVER),
    (8, 68, 1024, 'Importar Dados Salvos', SILVER),
    (9, 68, 1024, 'Instalar Dados do Jogo', SILVER),
    (10, 68, 400, 'Continuar', GOLD),
]
# Títulos de tela: ficam à esquerda com espaço de sobra, não precisam caber
# na largura do texto em inglês.
TITULOS_PRINCIPAL = {0, 2}
TITULOS_OPCOES = {3}

# (linha, texto da tarja)
TARJAS_PRINCIPAL = [(5, 'UM JOGADOR'), (6, 'MULTIJOGADOR'), (10, 'ONLINE')]
# Linhas que só têm a parte esquerda redesenhada (a tarja é tratada à parte)
COM_TARJA = {5, 6, 10}

MENU_OPCOES = [
    (3, 66, 1024, 'Menu de Opções', GOLD),
    (4, 66, 1024, 'Jogabilidade', GOLD),
    (5, 66, 1024, 'Controles', GOLD),
    (6, 66, 1024, 'Áudio/Vídeo', GOLD),
]


def _smallcaps(text: str, size: int):
    """Máscara (L) do texto em versalete: letras maiúsculas no texto saem em
    tamanho cheio, minúsculas viram maiúscula reduzida, tudo na mesma linha
    de base — 'Criação de Personagem' → C cheio, 'de' todo reduzido, P cheio."""
    big = ImageFont.truetype(SERIF, size)
    small = ImageFont.truetype(SERIF, round(size * SMALL))
    pieces, x = [], 0
    for ch in text:
        if ch == ' ':
            x += big.getlength(' ') * 0.9
            continue
        font = small if ch.islower() else big
        pieces.append((x, ch.upper(), font))
        x += font.getlength(ch.upper()) + 1
    w = int(x) + 4
    mask = Image.new('L', (w, ROW_H), 0)
    d = ImageDraw.Draw(mask)
    for px, ch, font in pieces:
        d.text((px, BASELINE), ch, font=font, fill=255, anchor='ls')
    return mask


INK_TOP, INK_BOTTOM = 8, 54   # faixa usada pelo original (sombra vai até ~57)


def _fit_vertical(mask: Image.Image) -> Image.Image:
    """Acentos de maiúscula (Á, É) e cedilhas passam do topo/base da faixa e
    aparecem no recorte do item vizinho (visto no jogo). Se a tinta sair da
    faixa do original, achata a palavra só o necessário para caber."""
    box = mask.getbbox()
    if box is None or (box[1] >= INK_TOP and box[3] <= INK_BOTTOM):
        return mask
    content = mask.crop((0, box[1], mask.width, box[3]))
    h = min(content.height, INK_BOTTOM - INK_TOP)
    content = content.resize((mask.width, h), Image.LANCZOS)
    out = Image.new('L', mask.size, 0)
    out.paste(content, (0, max(INK_TOP, min(box[1], INK_BOTTOM - h))))
    return out


def _fit(mask: Image.Image, max_w: int) -> Image.Image:
    if mask.width <= max_w:
        return mask
    return mask.resize((max_w, mask.height), Image.LANCZOS)


def _original_right(original, row, x0, x_lim):
    """Onde termina o texto em inglês nesse trecho da faixa. O jogo encosta a
    tarja logo depois dele e alinha o menu à direita da tela, então passar
    desse ponto faz o texto ser cortado (visto no jogo)."""
    y0 = row * ROW_H
    box = original.crop((x0 - 8, y0, x_lim, y0 + ROW_H)).getbbox()
    return x_lim if box is None else x0 - 8 + box[2]


def _draw_label(img, original, row, x0, x_lim, text, color, livre=False):
    y0 = row * ROW_H
    right = x_lim if livre else min(x_lim, _original_right(original, row, x0, x_lim))
    mask = _fit_vertical(_fit(_smallcaps(text, CAP), right - x0 - 3))
    shadow = mask.filter(ImageFilter.MaxFilter(3))
    layer = Image.new('RGBA', img.size, (0, 0, 0, 0))
    layer.paste(Image.new('RGBA', mask.size, SHADOW), (x0 + 3, y0 + 3), shadow)
    layer.paste(Image.new('RGBA', mask.size, color), (x0, y0), mask)
    img.alpha_composite(layer)


def _draw_badge(img, row, text, x0=408, x1=690):
    y0 = row * ROW_H
    d = ImageDraw.Draw(img)
    d.rectangle((x0 - 8, y0, img.width, y0 + ROW_H - 1), fill=(0, 0, 0, 0))
    d.rounded_rectangle((x0, y0 + 12, x1, y0 + 56), radius=22, fill=PILL)
    font = ImageFont.truetype(BADGE, 46)
    try:
        font.set_variation_by_name('Bold Condensed')
    except Exception:
        pass
    tw = font.getlength(text)
    mask = Image.new('L', (int(tw) + 4, ROW_H), 0)
    ImageDraw.Draw(mask).text((0, 50), text, font=font, fill=255, anchor='ls')
    mask = _fit(mask, x1 - x0 - 36)
    tx = x0 + (x1 - x0 - mask.width) // 2
    img.paste(Image.new('RGBA', mask.size, (0, 0, 0, 255)), (tx, y0), mask)


def _clear(img, row, x0, x1):
    ImageDraw.Draw(img).rectangle((x0, row * ROW_H, x1 - 1, row * ROW_H + ROW_H - 1),
                                  fill=(0, 0, 0, 0))


def gerar(original_png, labels, badges, com_tarja, out_png, livres=()):
    original = Image.open(original_png).convert('RGBA')
    img = original.copy()
    for row in {r for r, *_ in labels}:
        _clear(img, row, 0, 400 if row in com_tarja else img.width)
    for row, x0, x_lim, text, color in labels:
        _draw_label(img, original, row, x0, x_lim, text, color, livre=row in livres)
    for row, text in badges:
        _draw_badge(img, row, text)
    img.save(out_png)
    preview = Image.new('RGBA', img.size, (40, 40, 60, 255))
    preview.alpha_composite(img)
    preview.convert('RGB').save(out_png.replace('.png', '_preview.png'))
    return out_png


if __name__ == '__main__':
    jobs = [
        ('18575', MENU_PRINCIPAL, TARJAS_PRINCIPAL, COM_TARJA, TITULOS_PRINCIPAL),
        ('20593', MENU_OPCOES, [], set(), TITULOS_OPCOES),
    ]
    for idx, labels, badges, com_tarja, livres in jobs:
        src = os.path.join(HERE, f'{idx}_original.png')
        if not os.path.exists(src):
            print(f'Falta {src} — rode antes: main.py tex-export <bin.qpck> {idx} {src}')
            continue
        print(gerar(src, labels, badges, com_tarja, os.path.join(HERE, f'{idx}_ptbr.png'), livres))
