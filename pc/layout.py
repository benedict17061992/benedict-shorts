from PIL import Image, ImageDraw, ImageFont
from pathlib import Path
import os

def background(game, cover, target):
    fonts = Path(os.environ['WINDIR']) / 'Fonts'
    def face(size, bold=False):
        return ImageFont.truetype(str(fonts / ('arialbd.ttf' if bold else 'arial.ttf')), size)

    canvas = Image.new('RGB', (1080,1920))
    draw = ImageDraw.Draw(canvas)
    for y in range(1920):
        v = round(64 - 49*y/1919)
        draw.line((0,y,1080,y), fill=(v,v+1,v+4))

    def lines(text, font, width):
        result = []
        for word in text.split():
            if result and font.getlength(result[-1]+' '+word)<=width:
                result[-1]+=' '+word
                continue
            result.append('')
            for char in word:
                if font.getlength(result[-1]+char)>width: result.append('')
                result[-1]+=char
        return result

    for size in range(84,25,-2):
        title = face(size,True)
        rows = lines(game['name'].upper(),title,920)
        if len(rows)*(size+10)<=260:break
    # Keep the last visible line 32 px above the gameplay, even for multiline titles.
    bottom = 492 - 32
    for row in reversed(rows):
        draw.text((540, bottom), row, font=title, anchor='mb')
        bottom -= size + 10

    art = None
    if cover:
        try:
            art=Image.open(cover).convert('RGB')
            art.thumbnail((316,410),Image.Resampling.LANCZOS)
        except OSError:pass
    if art:
        canvas.paste(art,(64+(316-art.width)//2,1350-art.height//2))
    x,width=(418,556) if art else (540,880)
    anchor='lm' if art else 'mm'
    fields=[('RELEASE',game['year']),('PUBLISHER',game['publisher']),
            ('DEVELOPER',game['developer']),('PLATFORM',game['platform'])]
    if any(not v for _,v in fields):
        raise ValueError('Ficha incompleta. Confira os dados antes de gerar.')
    for size in range(40,17,-1):
        value=face(size,True)
        blocks=[(k,lines(v,value,width)) for k,v in fields]
        height=sum(38+len(rows)*(size+5) for _,rows in blocks)+20*(len(blocks)-1)
        if height<=428:break
    y=1350-height//2
    for label,rows in blocks:
        draw.text((x,y+13),label,font=face(25,True),fill='#bfc6cf',anchor=anchor)
        y+=38
        for row in rows:
            draw.text((x,y+size//2),row,font=value,anchor=anchor)
            y+=size+5
        y+=20
    draw.text((540,1620),'BenedictPlays',font=face(34,True),anchor='mm',fill='#dadde2')
    canvas.save(target)
