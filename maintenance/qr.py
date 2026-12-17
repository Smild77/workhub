import qrcode
import qrcode.image.svg


def qr_svg(data: str) -> str:
    """Return an <svg> element (no XML header) for `data`. Scales with CSS."""
    img = qrcode.make(data, image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2)
    svg = img.to_string(encoding="unicode")
    if svg.startswith("<?xml"):
        svg = svg[svg.index("?>") + 2 :].lstrip()
    return svg
