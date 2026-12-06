"""生成「本地宝小天客服 Ops」品牌图标。

图形规则（Material 3）：
- 圆角方形（squircle 近似）作为应用底板，主色 #1A73E8；
- 只用圆、圆环、四角星三种几何元素，不做渐变、阴影和描边堆叠；
- 中间一个“天”字，白色，字面居中，保证 16px 下仍可辨认。
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
BUILD.mkdir(parents=True, exist_ok=True)

SIZE = 2048
BLUE = (26, 115, 232, 255)
BLUE_DEEP = (23, 78, 166, 255)
PALE = (210, 227, 252, 255)
WHITE = (255, 255, 255, 255)


def font(size: int) -> ImageFont.FreeTypeFont:
    for candidate in (
        r"C:\Windows\Fonts\msyhbd.ttc",
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
        "/System/Library/Fonts/PingFang.ttc",
    ):
        path = Path(candidate)
        if path.exists():
            return ImageFont.truetype(str(path), size)
    raise SystemExit("找不到中文字体，无法生成“天”字图标。")


def main() -> None:
    image = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image, "RGBA")

    # 底板：M3 大圆角方形。
    margin = 72
    draw.rounded_rectangle(
        (margin, margin, SIZE - margin, SIZE - margin),
        radius=430,
        fill=BLUE,
    )

    # 右上：浅色圆，作为品牌记忆点。
    draw.ellipse((1290, 250, 1750, 710), fill=(210, 227, 252, 225))
    # 右下：四角星（M3 常用的 sparkle），用两个菱形叠出来。
    cx, cy, r = 1580, 1500, 96
    draw.polygon([(cx, cy - r), (cx + r * 0.34, cy), (cx, cy + r), (cx - r * 0.34, cy)], fill=WHITE)
    draw.polygon([(cx - r, cy), (cx, cy - r * 0.34), (cx + r, cy), (cx, cy + r * 0.34)], fill=WHITE)

    # 中心“天”字：按实际 bbox 居中，避免字体自带行高导致偏上。
    text = "天"
    text_font = font(720)
    bbox = draw.textbbox((0, 0), text, font=text_font)
    text_w = bbox[2] - bbox[0]
    text_h = bbox[3] - bbox[1]
    x = (SIZE - text_w) / 2 - bbox[0]
    y = (SIZE - text_h) / 2 - bbox[1] - 12
    draw.text((x, y), text, font=text_font, fill=WHITE)

    icon = image.resize((1024, 1024), Image.Resampling.LANCZOS)
    icon.save(BUILD / "icon.png")
    icon.save(BUILD / "icon-512.png", sizes=[(512, 512)])
    icon.save(
        BUILD / "icon.ico",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print("icon:", BUILD / "icon.png")
    print("ico :", BUILD / "icon.ico")


if __name__ == "__main__":
    main()
