"""Gera assets/icone.ico a partir de assets/logo_original.png:
emblema sem o texto, fundo transparente, bandeira maior no canto."""
import os
from PIL import Image, ImageDraw, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
_raw = Image.open(os.path.join(HERE, 'logo_original.png')).convert('RGBA')
src = Image.new('RGB', _raw.size, (255, 255, 255))   # o PNG ja tem fundo transparente
src.paste(_raw, mask=_raw)

FLAG = (660, 650, 850, 820)      # bandeira (caixa na imagem original)
EMBLEM = (140, 80, 880, 830)     # emblema, sem o texto "GOD EATER"


def to_alpha(img):
    """Fundo branco -> transparente (desfaz a mistura com o branco)."""
    out = Image.new('RGBA', img.size)
    px, po = img.load(), out.load()
    for y in range(img.height):
        for x in range(img.width):
            r, g, b = px[x, y]
            a = 255 - min(r, g, b)
            if a == 0:
                po[x, y] = (0, 0, 0, 0)
            else:
                f = 255 / a
                po[x, y] = tuple(max(0, min(255, round(255 - (255 - c) * f))) for c in (r, g, b)) + (a,)
    return out


# emblema: a caixa da bandeira vira branco antes de tirar o fundo
emb = src.copy()
emb.paste((255, 255, 255), FLAG)
emb = to_alpha(emb.crop(EMBLEM))
emb = emb.crop(emb.getbbox())

# bandeira: opaca dentro do contorno (o branco interno nao pode sumir)
flag = src.crop(FLAG)
mask = flag.convert('L').point(lambda v: 255 if v < 235 else 0)
mask = mask.filter(ImageFilter.MaxFilter(7)).filter(ImageFilter.MinFilter(7))
flag = flag.convert('RGBA')
flag.putalpha(mask)
flag = flag.crop(flag.getbbox())
k = 1.7
flag = flag.resize((round(flag.width * k), round(flag.height * k)), Image.LANCZOS)

side = max(emb.width, emb.height)
pad = round(side * 0.04)
canvas = Image.new('RGBA', (side + 2 * pad, side + 2 * pad), (0, 0, 0, 0))
ox = pad + (side - emb.width) // 2
oy = pad + (side - emb.height) // 2
canvas.alpha_composite(emb, (ox, oy))
# bandeira no canto inferior direito, por cima do emblema
fx = canvas.width - pad - flag.width
fy = canvas.height - pad - flag.height
canvas.alpha_composite(flag, (fx, fy))

# selo claro arredondado: o emblema e preto e sumiria em fundo escuro
SIZE = 1024
badge = Image.new('RGBA', (SIZE, SIZE), (0, 0, 0, 0))
ImageDraw.Draw(badge).rounded_rectangle((16, 16, SIZE - 16, SIZE - 16), radius=190, fill=(244, 244, 244, 255))
inner = round(SIZE * 0.82)
art = canvas.resize((inner, inner), Image.LANCZOS)
badge.alpha_composite(art, ((SIZE - inner) // 2, (SIZE - inner) // 2))
big = badge
big.save(os.path.join(HERE, 'icone_1024.png'))
big.save(os.path.join(HERE, 'icone.ico'),
         sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
# previa sobre fundo claro e escuro, em varios tamanhos
prev = Image.new('RGB', (900, 560), (255, 255, 255))
dark = Image.new('RGB', (900, 280), (32, 32, 32))
prev.paste(dark, (0, 280))
x = 10
for s in (256, 128, 64, 48, 32, 16):
    ic = big.resize((s, s), Image.LANCZOS)
    for y0 in (5, 285):
        prev.paste(ic, (x, y0), ic)
    x += s + 20
prev.save(os.path.join(HERE, 'previa_icone.png'))
