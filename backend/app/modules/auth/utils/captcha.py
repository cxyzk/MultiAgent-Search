"""生成图形验证码图片。"""
import base64
import math
import secrets
from io import BytesIO

from PIL import Image, ImageDraw, ImageFont

rng = secrets.SystemRandom()


def render(code: str, theme: str = "light") -> str:
    width, height = 280, 90
    dark = theme == "dark"
    background = (34, 34, 34) if dark else (245, 245, 245)
    foreground = (240, 240, 240) if dark else (25, 25, 25)
    noise = (105, 105, 105) if dark else (175, 175, 175)
    colors = (
        [(240, 240, 240), (205, 205, 205), (225, 225, 225)]
        if dark else
        [(25, 25, 25), (65, 65, 65), (45, 45, 45)]
    )

    image = Image.new("RGB", (width, height), background)
    draw = ImageDraw.Draw(image)
    for _ in range(180):
        draw.point((rng.randrange(width), rng.randrange(height)), fill=noise)

    font = ImageFont.load_default(size=52)
    cell = (width - 20) / len(code)
    for index, char in enumerate(code):
        glyph = Image.new("RGBA", (76, 80), (0, 0, 0, 0))
        ImageDraw.Draw(glyph).text(
            (38, 40), char, font=font, anchor="mm",
            fill=(*rng.choice(colors), 255), stroke_width=1,
            stroke_fill=(*foreground, 255),
        )
        glyph = glyph.rotate(rng.uniform(-14, 14), resample=Image.Resampling.BICUBIC)
        bounds = glyph.getbbox()
        if bounds:
            glyph = glyph.crop(bounds)
        glyph.thumbnail((int(cell) - 4, 62), Image.Resampling.LANCZOS)
        x = int(10 + index * cell + (cell - glyph.width) / 2)
        y = (height - glyph.height) // 2 + rng.randint(-5, 5)
        image.paste(glyph, (x, y), glyph)

    for _ in range(2):
        base = rng.randint(20, height - 20)
        amplitude = rng.uniform(5, 12)
        phase = rng.uniform(0, math.tau)
        points = [(x, base + amplitude * math.sin(x / 35 + phase)) for x in range(width)]
        draw.line(points, fill=noise, width=1)

    output = BytesIO()
    image.save(output, format="PNG")
    return "data:image/png;base64," + base64.b64encode(output.getvalue()).decode("ascii")
