"""A small QR code encoder (byte mode, error correction M, versions 1-10)
drawn as SVG -- for the staff invitation cards (owner, 12.12: a
housekeeper scans the card with her phone camera and chooses her own
password; nobody reads a password out loud).  Standard library only,
like the rest of BellmanBoard.  The layout follows ISO/IEC 18004.
"""

# (total codewords, ec codewords per block, [(blocks, data cw per block)])
_M = {
    1: (26, 10, [(1, 16)]),
    2: (44, 16, [(1, 28)]),
    3: (70, 26, [(1, 44)]),
    4: (100, 18, [(2, 32)]),
    5: (134, 24, [(2, 43)]),
    6: (172, 16, [(4, 27)]),
    7: (196, 18, [(4, 31)]),
    8: (242, 22, [(2, 38), (2, 39)]),
    9: (292, 22, [(3, 36), (2, 37)]),
    10: (346, 26, [(4, 43), (1, 44)]),
}
_ALIGN = {1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30],
          6: [6, 34], 7: [6, 22, 38], 8: [6, 24, 42], 9: [6, 26, 46],
          10: [6, 28, 50]}

# GF(256) with the QR polynomial 0x11D
_EXP = [0] * 512
_LOG = [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _mul(a, b):
    return 0 if a == 0 or b == 0 else _EXP[_LOG[a] + _LOG[b]]


def _generator(n):
    g = [1]
    for i in range(n):
        g = [a ^ b for a, b in zip(g + [0], [0] + [_mul(c, _EXP[i])
                                                   for c in g])]
    return g


def _ec(data, n):
    gen = _generator(n)
    msg = list(data) + [0] * n
    for i in range(len(data)):
        coef = msg[i]
        if coef:
            for j in range(1, len(gen)):
                msg[i + j] ^= _mul(gen[j], coef)
    return msg[len(data):]


def _bits(value, length):
    return [(value >> (length - 1 - i)) & 1 for i in range(length)]


def _codewords(data, version):
    total, ec_n, groups = _M[version]
    capacity = sum(b * d for b, d in groups)
    bits = [0, 1, 0, 0] + _bits(len(data), 8 if version < 10 else 16)
    for byte in data:
        bits += _bits(byte, 8)
    bits += [0] * min(4, capacity * 8 - len(bits))
    bits += [0] * (-len(bits) % 8)
    cws = [int("".join(map(str, bits[i:i + 8])), 2)
           for i in range(0, len(bits), 8)]
    pad = [0xEC, 0x11]
    while len(cws) < capacity:
        cws.append(pad[(len(cws) - len(bits) // 8) % 2])
    blocks, pos = [], 0
    for count, size in groups:
        for _ in range(count):
            blocks.append(cws[pos:pos + size])
            pos += size
    ecs = [_ec(b, ec_n) for b in blocks]
    out = []
    for i in range(max(len(b) for b in blocks)):
        out += [b[i] for b in blocks if i < len(b)]
    for i in range(ec_n):
        out += [e[i] for e in ecs]
    return out


def _version_for(length):
    for v in range(1, 11):
        cap = sum(b * d for b, d in _M[v][2])
        if length + (2 if v < 10 else 3) <= cap:
            return v
    raise ValueError("text too long for a QR card")


def _format_bits(mask):
    data = (0b00 << 3) | mask            # level M is 00
    rem = data << 10
    for i in range(14, 9, -1):
        if rem & (1 << i):
            rem ^= 0b10100110111 << (i - 10)
    return ((data << 10) | rem) ^ 0b101010000010010


def _version_bits(version):
    rem = version << 12
    for i in range(17, 11, -1):
        if rem & (1 << i):
            rem ^= 0b1111100100101 << (i - 12)
    return (version << 12) | rem


_MASKS = [
    lambda r, c: (r + c) % 2 == 0,
    lambda r, c: r % 2 == 0,
    lambda r, c: c % 3 == 0,
    lambda r, c: (r + c) % 3 == 0,
    lambda r, c: (r // 2 + c // 3) % 2 == 0,
    lambda r, c: (r * c) % 2 + (r * c) % 3 == 0,
    lambda r, c: ((r * c) % 2 + (r * c) % 3) % 2 == 0,
    lambda r, c: ((r + c) % 2 + (r * c) % 3) % 2 == 0,
]


def _base(version):
    n = 17 + 4 * version
    grid = [[None] * n for _ in range(n)]

    def finder(r, c):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                rr, cc = r + dr, c + dc
                if 0 <= rr < n and 0 <= cc < n:
                    inside = 0 <= dr <= 6 and 0 <= dc <= 6
                    ring = dr in (0, 6) or dc in (0, 6)
                    core = 2 <= dr <= 4 and 2 <= dc <= 4
                    grid[rr][cc] = 1 if inside and (ring or core) else 0
    finder(0, 0)
    finder(0, n - 7)
    finder(n - 7, 0)
    for i in range(8, n - 8):
        grid[6][i] = grid[i][6] = 1 if i % 2 == 0 else 0
    centres = _ALIGN[version]
    last = centres[-1] if centres else 0
    for r in centres:
        for c in centres:
            if (r, c) in ((6, 6), (6, last), (last, 6)):
                continue                  # those are the finders
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    grid[r + dr][c + dc] = 1 if max(abs(dr), abs(dc)) != 1 \
                        else 0
    grid[n - 8][8] = 1                    # the dark module
    # reserve format and version areas
    for i in range(9):
        if grid[8][i] is None:
            grid[8][i] = 0
        if grid[i][8] is None:
            grid[i][8] = 0
    for i in range(8):
        grid[8][n - 1 - i] = 0
        grid[n - 1 - i][8] = 0 if grid[n - 1 - i][8] is None \
            else grid[n - 1 - i][8]
    if version >= 7:
        for i in range(6):
            for j in range(3):
                grid[i][n - 11 + j] = 0
                grid[n - 11 + j][i] = 0
    return grid


def _place(grid, data_bits, mask):
    n = len(grid)
    reserved = [[v is not None for v in row] for row in grid]
    g = [row[:] for row in grid]
    i, col, up = 0, n - 1, True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(n - 1, -1, -1) if up else range(n)
        for r in rows:
            for c in (col, col - 1):
                if reserved[r][c]:
                    continue
                bit = data_bits[i] if i < len(data_bits) else 0
                i += 1
                if _MASKS[mask](r, c):
                    bit ^= 1
                g[r][c] = bit
        col -= 2
        up = not up
    return g, reserved


def _write_format(g, mask, version):
    n = len(g)
    f = _format_bits(mask)
    bits = [(f >> i) & 1 for i in range(15)]      # bit 0 = least
    # around the top-left finder
    spots = [(8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7),
             (8, 8), (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8),
             (0, 8)]
    for k, (r, c) in enumerate(spots):
        g[r][c] = bits[14 - k]
    for k in range(8):                    # top right, bits 0..7
        g[8][n - 1 - k] = bits[k]
    for k in range(7):                    # bottom left, bits 14..8
        g[n - 1 - k][8] = bits[14 - k]
    if version >= 7:
        v = _version_bits(version)
        for k in range(18):
            bit = (v >> k) & 1
            r, c = k // 3, k % 3
            g[r][n - 11 + c] = bit
            g[n - 11 + c][r] = bit


def _penalty(g):
    n = len(g)
    score = 0
    for lines in (g, [list(x) for x in zip(*g)]):
        for row in lines:
            run, prev = 0, None
            for v in row:
                if v == prev:
                    run += 1
                else:
                    if run >= 5:
                        score += run - 2
                    run, prev = 1, v
            if run >= 5:
                score += run - 2
            s = "".join(map(str, row))
            score += 40 * (s.count("10111010000") + s.count("00001011101"))
    for r in range(n - 1):
        for c in range(n - 1):
            if g[r][c] == g[r][c + 1] == g[r + 1][c] == g[r + 1][c + 1]:
                score += 3
    dark = sum(map(sum, g))
    score += abs(dark * 20 // (n * n) - 10) * 10
    return score


def matrix(text):
    """The QR modules for `text` as a list of rows of 0/1."""
    data = text.encode("utf-8")
    version = _version_for(len(data))
    bits = []
    for cw in _codewords(data, version):
        bits += _bits(cw, 8)
    base = _base(version)
    best = None
    for mask in range(8):
        g, _r = _place(base, bits, mask)
        _write_format(g, mask, version)
        p = _penalty(g)
        if best is None or p < best[0]:
            best = (p, g)
    return best[1]


def svg(text, size=220, quiet=4):
    """An SVG picture of the QR code, `size` pixels wide, black on white
    with the standard quiet zone."""
    g = matrix(text)
    n = len(g) + 2 * quiet
    path = "".join("M%d %dh1v1h-1z" % (c + quiet, r + quiet)
                   for r, row in enumerate(g) for c, v in enumerate(row)
                   if v)
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" '
            'width="%d" height="%d" shape-rendering="crispEdges" role="img">'
            '<rect width="%d" height="%d" fill="#fff"/><path d="%s" '
            'fill="#000"/></svg>' % (n, n, size, size, n, n, path))
