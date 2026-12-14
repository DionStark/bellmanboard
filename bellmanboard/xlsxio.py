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


# ------------------------------------------- a hotel's own workbook (13.12)
# The report generator keeps the hotel's own file -- its logo, colours,
# merged cells and formulas -- and only writes numbers into the cells it
# learned.  The sheet XML is edited as text, cell by cell, so nothing
# the generator does not understand is ever re-serialised or lost.

def _open(data):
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
    return archive, {i.filename for i in infos}


def _first_sheet(names):
    sheet = "xl/worksheets/sheet1.xml"
    if sheet in names:
        return sheet
    sheets = sorted(n for n in names if n.startswith("xl/worksheets/sheet"))
    if not sheets:
        raise ValueError("the workbook has no worksheet")
    return sheets[0]


def read_cells(data):
    """{ref: (value, has_formula)} of the first sheet, with real cell
    references (empty rows and columns keep their places)."""
    archive, names = _open(data)
    shared = []
    if "xl/sharedStrings.xml" in names:
        root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
        for si in root:
            if _local(si.tag) == "si":
                shared.append("".join(t.text or "" for t in si.iter()
                                      if _local(t.tag) == "t"))
    root = ET.fromstring(archive.read(_first_sheet(names)))
    out = {}
    for c in root.iter():
        if _local(c.tag) != "c" or not c.get("r"):
            continue
        kind, value, formula = c.get("t"), "", False
        for child in c:
            tag = _local(child.tag)
            if tag == "v":
                value = child.text or ""
            elif tag == "f":
                formula = True
            elif tag == "is":
                value = "".join(t.text or "" for t in child.iter()
                                if _local(t.tag) == "t")
        if kind == "s":
            try:
                value = shared[int(value)]
            except (ValueError, IndexError):
                value = ""
        out[c.get("r").upper()] = (value, formula)
        if len(out) > MAX_ROWS * 30:
            break
    return out


def merged_cells(data):
    """Every cell inside a merged area except its first: never a place to
    write a number (it would be hidden or break the layout)."""
    archive, names = _open(data)
    xml = archive.read(_first_sheet(names)).decode("utf-8", "replace")
    out = set()
    for m in re.finditer(r'<mergeCell\b[^>]*\bref="([A-Z]+\d+):([A-Z]+\d+)"',
                         xml):
        c1, r1 = split_ref(m.group(1))
        c2, r2 = split_ref(m.group(2))
        if (c2 - c1 + 1) * (r2 - r1 + 1) > 5000:
            continue
        for r in range(r1, r2 + 1):
            for c in range(c1, c2 + 1):
                if (r, c) != (r1, c1):
                    out.add(_ref(c, r))
    return out


def split_ref(ref):
    m = re.match(r"([A-Z]+)(\d+)$", ref.upper())
    if not m:
        raise ValueError("bad cell reference")
    return _col_index(m.group(1)), int(m.group(2))


def ref_of(col, row):
    return _ref(col, row)


def _new_cell(ref, value, style=""):
    st = ' s="%s"' % style if style else ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return '<c r="%s"%s><v>%s</v></c>' % (ref, st, value)
    return ('<c r="%s"%s t="inlineStr"><is><t xml:space="preserve">%s</t>'
            '</is></c>' % (ref, st, escape(str(value))))


_CELL = r'<c\b[^>]*\br="%s"[^>]*?(?:/>|>.*?</c>)'


def _set_cell(xml, ref, value):
    col, row = split_ref(ref)
    hit = re.search(_CELL % ref, xml, re.S)
    if hit:
        if "<f>" in hit.group(0) or "<f " in hit.group(0):
            return xml                     # a formula of the hotel stays
        style = re.search(r'\bs="(\d+)"', hit.group(0).split(">", 1)[0])
        return xml[:hit.start()] + _new_cell(
            ref, value, style.group(1) if style else "") + xml[hit.end():]
    row_m = re.search(r'<row\b[^>]*\br="%d"[^>]*?(?:/>|>(.*?)</row>)' % row,
                      xml, re.S)
    cell = _new_cell(ref, value)
    if row_m:
        whole = row_m.group(0)
        if whole.endswith("/>"):
            return xml[:row_m.start()] + whole[:-2] + ">" + cell + \
                "</row>" + xml[row_m.end():]
        inner = row_m.group(1) or ""
        # keep the cells in column order
        pos = len(inner)
        for m in re.finditer(r'<c\b[^>]*\br="([A-Z]+)\d+"', inner):
            if _col_index(m.group(1)) > col:
                pos = m.start()
                break
        start = row_m.start(1)
        return xml[:start] + inner[:pos] + cell + inner[pos:] + \
            xml[row_m.end(1):]
    # no such row: add it in row order
    new_row = '<row r="%d">%s</row>' % (row, cell)
    for m in re.finditer(r'<row\b[^>]*\br="(\d+)"', xml):
        if int(m.group(1)) > row:
            return xml[:m.start()] + new_row + xml[m.start():]
    if "</sheetData>" in xml:
        return xml.replace("</sheetData>", new_row + "</sheetData>", 1)
    return xml.replace("<sheetData/>", "<sheetData>%s</sheetData>"
                       % new_row, 1)


def fill_cells(data, values):
    """The hotel's own workbook with {ref: value} written into its first
    sheet.  Every other part of the file is copied byte for byte; Excel
    is asked to recalculate the hotel's formulas when it opens."""
    archive, names = _open(data)
    sheet = _first_sheet(names)
    xml = archive.read(sheet).decode("utf-8")
    for ref, value in values.items():
        xml = _set_cell(xml, ref, value)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for info in archive.infolist():
            if info.filename == sheet:
                z.writestr(info.filename, xml.encode("utf-8"))
            elif info.filename == "xl/workbook.xml":
                wb = archive.read(info.filename).decode("utf-8")
                if "fullCalcOnLoad" not in wb:
                    if "<calcPr" in wb:
                        wb = re.sub(r"<calcPr\b", '<calcPr fullCalcOnLoad="1"',
                                    wb, count=1)
                    else:
                        # calcPr sits before these in the schema order
                        tag = '<calcPr fullCalcOnLoad="1"/>'
                        later = re.search(
                            r"<(?:oleSize|customWorkbookViews|pivotCaches|"
                            r"smartTagPr|smartTagTypes|webPublishing|"
                            r"fileRecoveryPr|webPublishObjects|extLst)\b",
                            wb)
                        wb = (wb[:later.start()] + tag + wb[later.start():]
                              if later else wb.replace(
                                  "</workbook>", tag + "</workbook>", 1))
                z.writestr(info.filename, wb.encode("utf-8"))
            else:
                z.writestr(info, archive.read(info.filename))
    return out.getvalue()
