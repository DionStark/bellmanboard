"""Fixes for the QA sweep of 09.12 (Miko): junk PMS rows, read-only
database, connection queue, photo metadata."""
import os
import struct
import unittest

from bellmanboard import db, imagemeta, pms, web


def jpeg_with_gps():
    app1 = b"Exif\x00\x00GPSMARKERQA" + b"\x00" * 20
    seg = b"\xff\xe1" + struct.pack(">H", len(app1) + 2) + app1
    app0 = b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    jfif = b"\xff\xe0" + struct.pack(">H", len(app0) + 2) + app0
    com = b"\xff\xfe" + struct.pack(">H", 9) + b"comment"
    sos = b"\xff\xda" + struct.pack(">H", 8) + b"\x01\x01\x00\x00\x3f\x00"
    return b"\xff\xd8" + jfif + seg + com + sos + b"\x12\x34\xff\x00\x56" \
        + b"\xff\xd9"


class QaFixesTest(unittest.TestCase):
    def test_junk_pms_rows_reported(self):
        prof = {"room_field": "room", "kind_field": "state",
                "kind_values": {"VD": "checkout"}}
        entries, problems = pms.map_records(
            [{"room": "101", "state": "VD"}, "stray text", None,
             {"room": "102", "state": "VD"}], prof)
        self.assertEqual([e[0] for e in entries], ["101", "102"])
        self.assertEqual(len(problems), 2)

    def test_jpeg_metadata_removed_picture_kept(self):
        raw = jpeg_with_gps()
        out = imagemeta.strip(raw, ".jpg")
        self.assertNotIn(b"GPSMARKERQA", out)
        self.assertNotIn(b"comment", out)
        self.assertIn(b"JFIF", out)
        self.assertTrue(out.endswith(b"\x12\x34\xff\x00\x56\xff\xd9"))

    def test_png_and_webp_metadata_removed(self):
        def chunk(t, d):
            return struct.pack(">I", len(d)) + t + d + b"\0\0\0\0"
        png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", b"x" * 13) +
               chunk(b"eXIf", b"GPSMARKERQA") + chunk(b"IDAT", b"pix") +
               chunk(b"IEND", b""))
        out = imagemeta.strip(png, ".png")
        self.assertNotIn(b"GPSMARKERQA", out)
        self.assertIn(b"IDAT", out)
        vp8x = b"VP8X" + struct.pack("<I", 10) + bytes([0x0C]) + b"\0" * 9
        exif = b"EXIF" + struct.pack("<I", 11) + b"GPSMARKERQA\0"
        img = b"VP8 " + struct.pack("<I", 4) + b"pix!"
        body = vp8x + exif + img
        webp = b"RIFF" + struct.pack("<I", len(body) + 4) + b"WEBP" + body
        out = imagemeta.strip(webp, ".webp")
        self.assertNotIn(b"GPSMARKERQA", out)
        self.assertIn(b"pix!", out)
        self.assertEqual(out[20] & 0x0C, 0)
        self.assertEqual(struct.unpack("<I", out[4:8])[0], len(out) - 8)

    def test_unparsable_file_stored_as_is(self):
        odd = b"\xff\xd8\xff\xe0" + b"abc" * 10
        self.assertEqual(imagemeta.strip(odd, ".jpg"), odd)

    def test_server_queue_and_migrate_once(self):
        self.assertGreaterEqual(web._Server.request_queue_size, 128)
        import tempfile
        path = os.path.join(tempfile.mkdtemp(), "x.db")
        db.connect(path).close()
        os.chmod(path, 0o444)
        try:
            conn = db.connect(path)        # no write on every connect
            conn.execute("SELECT 1").fetchone()
            conn.close()
        finally:
            os.chmod(path, 0o644)


if __name__ == "__main__":
    unittest.main()
