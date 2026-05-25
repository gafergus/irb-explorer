from io import BytesIO

from PIL import Image

from branding.palette import sample_palette


def _solid_image(color: tuple[int, int, int], size=(64, 64)) -> bytes:
    img = Image.new("RGB", size, color)
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_sample_palette_returns_dominant_color():
    png = _solid_image((165, 28, 48))  # crimson
    palette = sample_palette(png, k=3)
    assert any(c.lower() == "#a51c30" for c in palette)


def test_sample_palette_returns_k_colors():
    png = _solid_image((255, 255, 255))
    palette = sample_palette(png, k=5)
    assert len(palette) == 5
