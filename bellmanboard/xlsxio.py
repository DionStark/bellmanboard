"""Minimal, safe .xlsx reading and writing (stdlib only).

Reading takes the first worksheet as rows of strings.  Defences against
hostile uploads: archive size, member size and member count limits
(zip bombs); XML is parsed by expat, whose bundled version rejects
entity-expansion attacks; no external entities are ever resolved.

Writing emits a one-sheet workbook with inline strings and numbers.
"""
import io
import re
import zipfile
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

MAX_ARCHIVE = 5 * 1024 * 1024
MAX_MEMBER = 20 * 1024 * 1024
MAX_MEMBERS = 200
MAX_ROWS = 2000


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _col_index(ref):
    letters = re.match(r"[A-Z]+", ref or "A")
    n = 0
    for ch in letters.group(0) if letters else "A":
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def read_rows(data):
    if len(data) > MAX_ARCHIVE:
        raise ValueError("the file is too large")
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ValueError("not an .xlsx file")
    infos = archive.infolist()
    if len(infos) > MAX_MEMBERS or any(i.file_size > MAX_MEMBER
                                       for i in infos):
        raise ValueError("the file is not a normal spreadsheet")
    names = {i.filename for i in infos}
    shared = []
    if "xl/sharedStrings.xml" in names:
        root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
        for si in root:
            if _local(si.tag) == "si":
                shared.append("".join(t.text or "" for t in si.iter()
                                      if _local(t.tag) == "t"))
    sheet = "xl/worksheets/sheet1.xml"
    if sheet not in names:
        sheets = sorted(n for n in names
                        if n.startswith("xl/worksheets/sheet"))
        if not sheets:
            raise ValueError("the workbook has no worksheet")
        sheet = sheets[0]
    root = ET.fromstring(archive.read(sheet))
    rows = []
    for row in root.iter():
        if _local(row.tag) != "row":
            continue
        cells = {}
        for c in row:
            if _local(c.tag) != "c":
                continue
            kind = c.get("t")
            value = ""
            for child in c:
                tag = _local(child.tag)
                if tag == "v":
                    value = child.text or ""
                elif tag == "is":
                    value = "".join(t.text or "" for t in child.iter()
                                    if _local(t.tag) == "t")
            if kind == "s":
                try:
                    value = shared[int(value)]
                except (ValueError, IndexError):
                    value = ""
            cells[_col_index(c.get("r"))] = value
        if cells:
            width = max(cells) + 1
            rows.append([cells.get(i, "") for i in range(width)])
        if len(rows) >= MAX_ROWS:
            break
    return rows


def _cell(ref, value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return '<c r="%s"><v>%s</v></c>' % (ref, value)
    return ('<c r="%s" t="inlineStr"><is><t xml:space="preserve">%s</t>'
            '</is></c>' % (ref, escape(str(value))))


def _ref(col, row):
    letters = ""
    col += 1
    while col:
        col, rem = divmod(col - 1, 26)
        letters = chr(65 + rem) + letters
    return "%s%d" % (letters, row)


def write_rows(rows, sheet_name="Report"):
    body = []
    for r, row in enumerate(rows, start=1):
        body.append('<row r="%d">%s</row>' % (r, "".join(
            _cell(_ref(c, r), v) for c, v in enumerate(row)
            if v not in (None, ""))))
    sheet = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<worksheet xmlns="http://schemas.openxmlformats.org/'
             'spreadsheetml/2006/main"><cols><col min="1" max="1" '
             'width="48" customWidth="1"/><col min="2" max="6" width="18" '
             'customWidth="1"/></cols><sheetData>%s</sheetData></worksheet>'
             % "".join(body))
    files = {
        "[Content_Types].xml":
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/'
            'content-types"><Default Extension="rels" ContentType='
            '"application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/'
            'vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"'
            '/><Override PartName="/xl/worksheets/sheet1.xml" ContentType='
            '"application/vnd.openxmlformats-officedocument.spreadsheetml.'
            'worksheet+xml"/></Types>',
        "_rels/.rels":
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/'
            'package/2006/relationships"><Relationship Id="rId1" Type='
            '"http://schemas.openxmlformats.org/officeDocument/2006/'
            'relationships/officeDocument" Target="xl/workbook.xml"/>'
            '</Relationships>',
        "xl/workbook.xml":
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/'
            'spreadsheetml/2006/main" xmlns:r="http://schemas.'
            'openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="%s" sheetId="1" r:id="rId1"/></sheets>'
            '</workbook>' % escape(sheet_name[:31]),
        "xl/_rels/workbook.xml.rels":
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/'
            'package/2006/relationships"><Relationship Id="rId1" Type='
            '"http://schemas.openxmlformats.org/officeDocument/2006/'
            'relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            '</Relationships>',
        "xl/worksheets/sheet1.xml": sheet,
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, content in files.items():
            z.writestr(name, content)
    return buf.getvalue()
