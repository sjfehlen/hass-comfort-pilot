"""Draw the brand icon (brand/icon.png 256 px, icon@2x.png 512 px).

Same flat palette as the medication tracker and dishwasher icons.
Run: python3 tools/make_icon.py
"""

from pathlib import Path

from PIL import Image, ImageDraw

TEAL = (27, 138, 156)
DARK = (20, 110, 125)
LIGHT = (42, 167, 187)
RED = (233, 74, 82)
BLUE = (84, 160, 255)
WHITE = (255, 255, 255)

S = 1024
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)

# house: roof + body
d.polygon([(512, 110), (920, 470), (104, 470)], fill=DARK)
d.rounded_rectangle((190, 430, 834, 910), radius=70, fill=TEAL)
d.rectangle((190, 430, 834, 520), fill=TEAL)
# chimney
d.rectangle((700, 190, 780, 360), fill=DARK)

# thermometer
cx = 512
d.rounded_rectangle((cx - 70, 300, cx + 70, 760), radius=70, fill=WHITE)
d.ellipse((cx - 130, 650, cx + 130, 910), fill=WHITE)
d.rounded_rectangle((cx - 34, 420, cx + 34, 760), radius=34, fill=RED)
d.ellipse((cx - 92, 688, cx + 92, 872), fill=RED)
for y in (390, 470, 550, 630):
    d.rounded_rectangle((cx + 92, y - 10, cx + 162, y + 10), radius=10, fill=WHITE)

# learning badge: snowflake/flame split circle
d.ellipse((690, 690, 960, 960), fill=WHITE)
d.pieslice((714, 714, 936, 936), 90, 270, fill=BLUE)
d.pieslice((714, 714, 936, 936), 270, 90, fill=RED)
d.ellipse((790, 790, 860, 860), fill=WHITE)

out = Path(__file__).parent.parent / "custom_components" / "comfort_pilot" / "brand"
out.mkdir(exist_ok=True)
img.resize((512, 512), Image.LANCZOS).save(out / "icon@2x.png")
img.resize((256, 256), Image.LANCZOS).save(out / "icon.png")
print("written", out)
