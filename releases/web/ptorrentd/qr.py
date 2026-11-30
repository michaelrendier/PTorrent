"""QR codes with the Ptolemy mark in the middle, and reading a QR code from a picture.

Making: ``qr_png(text)`` draws the code at error-correction level H (about 30 % of the modules can be lost and it still reads), then puts the PTorrent / Ptolemy mark
(``site/qr-logo.png``: the blue circle and the red line) on a white tile in the centre. The tile covers about 5 % of the code's area, well inside what level H repairs, so a phone
photo, a screenshot or a code sent through a messenger still reads. ``tests`` decode the finished picture to prove it, also after shrinking and JPEG compression.

Reading: ``decode(image_bytes)`` finds a QR code in a picture file (PNG, JPEG, ...) with zxing-cpp, no camera needed: the picture can arrive by a messenger, a network copy or
a USB stick. The browser has its own reader (js/vendor/jsQR.js) so a picture need not leave the device that holds it.
"""
import base64
import io
import os

import segno
import zxingcpp
from PIL import Image, ImageDraw

LOGO = os.path.join(os.path.dirname(__file__), "..", "site", "qr-logo.png")
MAX_IMAGE_BYTES = 8_000_000
MAX_PIXELS = 40_000_000
LOGO_FRACTION = 0.20            # of the code's width: about 4 % of its area, plus the white tile


class QrError(ValueError):
    pass


def qr_png(text: str, logo: str = LOGO, scale: int = 10, border: int = 4) -> bytes:
    if not isinstance(text, str) or not text or len(text) > 700:
        raise QrError("nothing to encode (or longer than 700 characters)")
    buf = io.BytesIO()
    segno.make(text, error="h", micro=False).save(buf, kind="png", scale=scale, border=border, dark="#000000", light="#ffffff")
    img = Image.open(io.BytesIO(buf.getvalue())).convert("RGBA")
    if logo and os.path.isfile(logo):
        side = int(img.width * LOGO_FRACTION)
        mark = Image.open(logo).convert("RGBA").resize((side, side), Image.LANCZOS)
        pad = max(4, side // 8)
        tile = Image.new("RGBA", (side + 2 * pad, side + 2 * pad), (255, 255, 255, 255))
        ImageDraw.Draw(tile).rectangle([0, 0, tile.width - 1, tile.height - 1], outline=(255, 255, 255, 255))
        tile.alpha_composite(mark, (pad, pad))
        img.alpha_composite(tile, ((img.width - tile.width) // 2, (img.height - tile.height) // 2))
    out = io.BytesIO()
    img.convert("RGB").save(out, "PNG")
    return out.getvalue()


def data_uri(png: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def decode(data: bytes) -> str:
    """The text of the QR code in a picture. Raises QrError if there is none or the file is not a picture."""
    if not isinstance(data, (bytes, bytearray)) or not data or len(data) > MAX_IMAGE_BYTES:
        raise QrError(f"a picture of up to {MAX_IMAGE_BYTES // 1_000_000} MB is required")
    try:
        Image.MAX_IMAGE_PIXELS = MAX_PIXELS
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception:
        raise QrError("that file is not a picture this reader can open (PNG, JPEG, GIF, WebP, BMP)") from None
    for im in (img, img.convert("L")):
        for r in zxingcpp.read_barcodes(im, formats=zxingcpp.BarcodeFormat.QRCode, try_rotate=True, try_downscale=True):
            if r.valid and r.text:
                return r.text
    raise QrError("no QR code found in that picture (try a sharper or larger photo)")
