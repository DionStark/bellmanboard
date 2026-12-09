"""Strip metadata (EXIF with GPS, XMP, comments, text chunks) from
uploaded photos before they are stored (QA 09.12 #4).  Standard library
only: the picture data itself is copied untouched.  A file whose
structure cannot be followed is stored as it came: metadata matters for
real phone photos, and those always parse."""
import struct

JPEG_DROP = set(range(0xE1, 0xF0)) | {0xFE}       # APP1..APP15, COM
PNG_DROP = {b"eXIf", b"tEXt", b"zTXt", b"iTXt", b"tIME"}
WEBP_DROP = {b"EXIF", b"XMP "}


def _jpeg(data):
    out, i = bytearray(b"\xff\xd8"), 2
    while i < len(data):
        if data[i] != 0xFF:
            raise ValueError("damaged JPEG")
        marker = data[i + 1]
        if marker == 0xFF:              # padding
            i += 1
            continue
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            out += data[i:i + 2]
            i += 2
            continue
        if marker == 0xD9:              # end of image
            out += data[i:i + 2]
            return bytes(out)
        if i + 4 > len(data):
            raise ValueError("damaged JPEG")
        length = struct.unpack(">H", data[i + 2:i + 4])[0]
        end = i + 2 + length
        if length < 2 or end > len(data):
            raise ValueError("damaged JPEG")
        if marker == 0xDA:              # start of scan: the rest is image
            out += data[i:]
            return bytes(out)
        if marker not in JPEG_DROP:
            out += data[i:end]
        i = end
    raise ValueError("damaged JPEG")


def _png(data):
    out, i = bytearray(data[:8]), 8
    while i + 8 <= len(data):
        length = struct.unpack(">I", data[i:i + 4])[0]
        ctype = data[i + 4:i + 8]
        end = i + 12 + length
        if end > len(data):
            raise ValueError("damaged PNG")
        if ctype not in PNG_DROP:
            out += data[i:end]
        i = end
        if ctype == b"IEND":
            return bytes(out)
    raise ValueError("damaged PNG")


def _webp(data):
    body, i = bytearray(), 12
    while i + 8 <= len(data):
        ctype = data[i:i + 4]
        length = struct.unpack("<I", data[i + 4:i + 8])[0]
        end = i + 8 + length + (length & 1)
        if i + 8 + length > len(data):
            raise ValueError("damaged WebP")
        chunk = bytearray(data[i:min(end, len(data))])
        if ctype == b"VP8X" and len(chunk) >= 9:
            chunk[8] &= ~0x0C & 0xFF    # flags: no EXIF, no XMP any more
        if ctype not in WEBP_DROP:
            body += chunk
        i = end
    return b"RIFF" + struct.pack("<I", len(body) + 4) + b"WEBP" + bytes(body)


def strip(data, ext):
    fn = {".jpg": _jpeg, ".png": _png, ".webp": _webp}.get(ext)
    if fn is None:
        return data
    try:
        return fn(data)
    except (ValueError, struct.error, IndexError):
        return data
