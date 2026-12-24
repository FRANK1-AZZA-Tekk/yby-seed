"""QR Code byte-mode (ECC M) em SVG, só com stdlib. Tema YBY ZERO com contraste de câmera."""

from __future__ import annotations

# Tabelas ISO/IEC 18004 — ECC M, versões 1–40.
_ECC_M_PER_BLOCK = [
    0, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26, 30, 22, 22, 24, 24, 28, 28, 26, 26, 26,
    26, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28,
]
_ECC_M_BLOCKS = [
    0, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5, 5, 8, 9, 9, 10, 10, 11, 13, 14, 16,
    17, 17, 18, 20, 21, 23, 25, 26, 28, 29, 31, 33, 35, 37, 38, 40, 43, 45, 47, 49,
]
_TOTAL_CODEWORDS = [
    0, 26, 44, 70, 100, 134, 172, 196, 242, 292, 346, 404, 466, 532, 581, 655, 733,
    815, 901, 991, 1085, 1156, 1258, 1364, 1474, 1588, 1706, 1828, 1921, 2051, 2185,
    2323, 2465, 2611, 2761, 2876, 3034, 3196, 3362, 3532, 3706,
]

_ALIGN = {
    1: [],
    2: [6, 18],
    3: [6, 22],
    4: [6, 26],
    5: [6, 30],
    6: [6, 34],
    7: [6, 22, 38],
    8: [6, 24, 42],
    9: [6, 26, 46],
    10: [6, 28, 50],
    11: [6, 30, 54],
    12: [6, 32, 58],
    13: [6, 34, 62],
    14: [6, 26, 46, 66],
    15: [6, 26, 48, 70],
    16: [6, 26, 50, 74],
    17: [6, 30, 54, 78],
    18: [6, 30, 56, 82],
    19: [6, 30, 58, 86],
    20: [6, 34, 62, 90],
    21: [6, 28, 50, 72, 94],
    22: [6, 26, 50, 74, 98],
    23: [6, 30, 54, 78, 102],
    24: [6, 28, 54, 80, 106],
    25: [6, 32, 58, 84, 110],
    26: [6, 30, 58, 86, 114],
    27: [6, 34, 62, 90, 118],
    28: [6, 26, 50, 74, 98, 122],
    29: [6, 30, 54, 78, 102, 126],
    30: [6, 26, 52, 78, 104, 130],
    31: [6, 30, 56, 82, 108, 134],
    32: [6, 34, 60, 86, 112, 138],
    33: [6, 30, 58, 86, 114, 142],
    34: [6, 34, 62, 90, 118, 146],
    35: [6, 30, 54, 78, 102, 126, 150],
    36: [6, 24, 50, 76, 102, 128, 154],
    37: [6, 28, 54, 80, 106, 132, 158],
    38: [6, 32, 58, 84, 110, 136, 162],
    39: [6, 26, 54, 82, 110, 138, 166],
    40: [6, 30, 58, 86, 114, 142, 170],
}

_BG = "#F5F5F2"
_FG = "#0D0D0D"
_ACCENT = "#00FF66"

# GF(256)
_EXP = [0] * 512
_LOG = [0] * 256


def _init_gf() -> None:
    x = 1
    for i in range(255):
        _EXP[i] = x
        _LOG[x] = i
        x <<= 1
        if x & 0x100:
            x ^= 0x11D
    for i in range(255, 512):
        _EXP[i] = _EXP[i - 255]


_init_gf()


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]


def _rs_generator(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        nxt = [0] * (len(poly) + 1)
        for j, coef in enumerate(poly):
            nxt[j] ^= coef
            nxt[j + 1] ^= _gf_mul(coef, _EXP[i])
        poly = nxt
    return poly


def _rs_remainder(data: list[int], degree: int) -> list[int]:
    gen = _rs_generator(degree)
    ecc = [0] * degree
    for byte in data:
        factor = byte ^ ecc[0]
        ecc = ecc[1:] + [0]
        if factor != 0:
            for i in range(degree):
                ecc[i] ^= _gf_mul(gen[i + 1], factor)
    return ecc


def _data_capacity_bytes(version: int) -> int:
    total = _TOTAL_CODEWORDS[version]
    ecc = _ECC_M_PER_BLOCK[version] * _ECC_M_BLOCKS[version]
    data_cw = total - ecc
    bits = data_cw * 8
    # modo (4) + contagem (8 se v<=9 senão 16) + dados
    count_bits = 8 if version <= 9 else 16
    usable = bits - 4 - count_bits
    return max(0, usable // 8)


def _choose_version(nbytes: int) -> int:
    for version in range(1, 41):
        if nbytes <= _data_capacity_bytes(version):
            return version
    raise ValueError("payload grande demais para QR Code versão 40 ECC M")


def _encode_data(payload: bytes, version: int) -> list[int]:
    bits: list[int] = []

    def append(val: int, n: int) -> None:
        for i in range(n - 1, -1, -1):
            bits.append((val >> i) & 1)

    append(0b0100, 4)  # byte mode
    count_bits = 8 if version <= 9 else 16
    append(len(payload), count_bits)
    for b in payload:
        append(b, 8)

    total = _TOTAL_CODEWORDS[version]
    ecc_total = _ECC_M_PER_BLOCK[version] * _ECC_M_BLOCKS[version]
    data_cw = total - ecc_total
    capacity_bits = data_cw * 8
    # terminator
    term = min(4, capacity_bits - len(bits))
    bits.extend([0] * term)
    while len(bits) % 8:
        bits.append(0)
    pad_bytes = [0xEC, 0x11]
    pi = 0
    data = []
    for i in range(0, len(bits), 8):
        byte = 0
        for bit in bits[i : i + 8]:
            byte = (byte << 1) | bit
        data.append(byte)
    while len(data) < data_cw:
        data.append(pad_bytes[pi % 2])
        pi += 1
    return data[:data_cw]


def _interleave(data: list[int], version: int) -> list[int]:
    nblocks = _ECC_M_BLOCKS[version]
    ecc_len = _ECC_M_PER_BLOCK[version]
    total = _TOTAL_CODEWORDS[version]
    data_cw = total - ecc_len * nblocks
    short_len = data_cw // nblocks
    n_long = data_cw % nblocks
    blocks: list[list[int]] = []
    eccs: list[list[int]] = []
    offset = 0
    for i in range(nblocks):
        size = short_len + (1 if i >= nblocks - n_long else 0)
        block = data[offset : offset + size]
        offset += size
        blocks.append(block)
        eccs.append(_rs_remainder(block, ecc_len))
    out: list[int] = []
    max_data = max(len(b) for b in blocks)
    for i in range(max_data):
        for block in blocks:
            if i < len(block):
                out.append(block[i])
    for i in range(ecc_len):
        for ecc in eccs:
            out.append(ecc[i])
    return out


def _size(version: int) -> int:
    return 21 + 4 * (version - 1)


def _new_matrix(n: int) -> list[list[int | None]]:
    return [[None] * n for _ in range(n)]


def _place_finder(mat: list[list[int | None]], r: int, c: int) -> None:
    n = len(mat)
    for dr in range(-1, 8):
        for dc in range(-1, 8):
            rr, cc = r + dr, c + dc
            if 0 <= rr < n and 0 <= cc < n:
                if 0 <= dr <= 6 and 0 <= dc <= 6:
                    on = dr in {0, 6} or dc in {0, 6} or (2 <= dr <= 4 and 2 <= dc <= 4)
                    mat[rr][cc] = 1 if on else 0
                else:
                    mat[rr][cc] = 0


def _place_align(mat: list[list[int | None]], version: int) -> None:
    positions = _ALIGN[version]
    n = len(mat)
    for r in positions:
        for c in positions:
            if mat[r][c] is not None:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    on = max(abs(dr), abs(dc)) != 1
                    mat[r + dr][c + dc] = 1 if on else 0
            _ = n


def _place_timing(mat: list[list[int | None]]) -> None:
    n = len(mat)
    for i in range(n):
        if mat[6][i] is None:
            mat[6][i] = 1 if i % 2 == 0 else 0
        if mat[i][6] is None:
            mat[i][6] = 1 if i % 2 == 0 else 0


def _reserve_format(mat: list[list[int | None]], version: int) -> None:
    n = len(mat)
    for i in range(9):
        if mat[8][i] is None:
            mat[8][i] = 0
        if mat[i][8] is None:
            mat[i][8] = 0
    for i in range(8):
        if mat[8][n - 1 - i] is None:
            mat[8][n - 1 - i] = 0
        if mat[n - 1 - i][8] is None:
            mat[n - 1 - i][8] = 0
    mat[n - 8][8] = 1  # dark module
    if version >= 7:
        for i in range(6):
            for j in range(3):
                mat[i][n - 11 + j] = 0
                mat[n - 11 + j][i] = 0


def _mask_fn(mask: int, r: int, c: int) -> bool:
    if mask == 0:
        return (r + c) % 2 == 0
    if mask == 1:
        return r % 2 == 0
    if mask == 2:
        return c % 3 == 0
    if mask == 3:
        return (r + c) % 3 == 0
    if mask == 4:
        return (r // 2 + c // 3) % 2 == 0
    if mask == 5:
        return (r * c) % 2 + (r * c) % 3 == 0
    if mask == 6:
        return ((r * c) % 2 + (r * c) % 3) % 2 == 0
    return ((r + c) % 2 + (r * c) % 3) % 2 == 0


def _place_data(mat: list[list[int | None]], codewords: list[int], mask: int) -> list[list[int]]:
    n = len(mat)
    bits: list[int] = []
    for cw in codewords:
        for i in range(7, -1, -1):
            bits.append((cw >> i) & 1)
    # remainder bits already unused cells stay 0 after
    grid = [[0 if cell is None else int(cell) for cell in row] for row in mat]
    reserved = [[cell is not None for cell in row] for row in mat]
    idx = 0
    # Pares de colunas da direita para a esquerda; coluna 6 (timing) é pulada.
    for right in range(n - 1, 0, -2):
        if right <= 6:
            right -= 1
        for vertical in range(n):
            for z in range(2):
                cc = right - z
                upwards = (right & 2) == 0
                if cc < 6:
                    upwards = not upwards
                r = (n - 1 - vertical) if upwards else vertical
                if reserved[r][cc]:
                    continue
                bit = bits[idx] if idx < len(bits) else 0
                idx += 1
                if _mask_fn(mask, r, cc):
                    bit ^= 1
                grid[r][cc] = bit
    return grid


def _format_bits(mask: int) -> int:
    # ECC M = 00
    data = (0b00 << 3) | mask
    rem = data << 10
    gen = 0b10100110111
    for i in range(14, 9, -1):
        if (rem >> i) & 1:
            rem ^= gen << (i - 10)
    return ((data << 10) | rem) ^ 0b101010000010010


def _version_bits(version: int) -> int:
    rem = version << 12
    gen = 0b1111100100101
    for i in range(17, 11, -1):
        if (rem >> i) & 1:
            rem ^= gen << (i - 12)
    return (version << 12) | rem


def _draw_format(grid: list[list[int]], mask: int) -> None:
    n = len(grid)
    bits = _format_bits(mask)
    voffset = 0
    hoffset = 0
    for i in range(8):
        vbit = (bits >> i) & 1
        hbit = (bits >> (14 - i)) & 1
        if i == 6:
            voffset += 1
            hoffset = 1
        grid[i + voffset][8] = vbit
        grid[8][i + hoffset] = hbit
        grid[8][n - 1 - i] = vbit
        grid[n - 1 - i][8] = hbit
    grid[n - 8][8] = 1


def _draw_version(grid: list[list[int]], version: int) -> None:
    if version < 7:
        return
    n = len(grid)
    bits = _version_bits(version)
    k = 0
    for i in range(6):
        for j in range(3):
            bit = (bits >> k) & 1
            k += 1
            grid[i][n - 11 + j] = bit
            grid[n - 11 + j][i] = bit


def _penalty(grid: list[list[int]]) -> int:
    n = len(grid)
    score = 0
    # N1 runs
    for r in range(n):
        run = 1
        for c in range(1, n):
            if grid[r][c] == grid[r][c - 1]:
                run += 1
            else:
                if run >= 5:
                    score += 3 + (run - 5)
                run = 1
        if run >= 5:
            score += 3 + (run - 5)
    for c in range(n):
        run = 1
        for r in range(1, n):
            if grid[r][c] == grid[r - 1][c]:
                run += 1
            else:
                if run >= 5:
                    score += 3 + (run - 5)
                run = 1
        if run >= 5:
            score += 3 + (run - 5)
    # N2 2x2
    for r in range(n - 1):
        for c in range(n - 1):
            v = grid[r][c]
            if v == grid[r][c + 1] == grid[r + 1][c] == grid[r + 1][c + 1]:
                score += 3
    # N4 dark ratio
    dark = sum(sum(row) for row in grid)
    total = n * n
    k = abs(dark * 100 // total - 50) // 5
    score += k * 10
    return score


def encode_qr_matrix(payload: str | bytes) -> list[list[int]]:
    data = payload.encode("utf-8") if isinstance(payload, str) else payload
    version = _choose_version(len(data))
    data_cw = _encode_data(data, version)
    codewords = _interleave(data_cw, version)
    n = _size(version)
    mat = _new_matrix(n)
    _place_finder(mat, 0, 0)
    _place_finder(mat, 0, n - 7)
    _place_finder(mat, n - 7, 0)
    _place_align(mat, version)
    _place_timing(mat)
    _reserve_format(mat, version)

    best: list[list[int]] | None = None
    best_score = 10**9
    for mask in range(8):
        grid = _place_data(mat, codewords, mask)
        _draw_format(grid, mask)
        _draw_version(grid, version)
        score = _penalty(grid)
        if score < best_score:
            best_score = score
            best = grid
    assert best is not None
    return best


def qr_svg(payload: str, *, module_px: int = 8, border: int = 4) -> str:
    """SVG com módulos escuros em fundo claro (leitura por câmera) e borda verde YBY ZERO."""

    matrix = encode_qr_matrix(payload)
    n = len(matrix)
    dim = (n + border * 2) * module_px
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {dim} {dim}" '
        f'width="{dim}" height="{dim}" role="img" aria-label="QR Code YBY">',
        f'<rect width="100%" height="100%" fill="{_BG}"/>',
        f'<rect x="2" y="2" width="{dim - 4}" height="{dim - 4}" fill="none" '
        f'stroke="{_ACCENT}" stroke-width="4"/>',
    ]
    for r, row in enumerate(matrix):
        for c, bit in enumerate(row):
            if not bit:
                continue
            x = (c + border) * module_px
            y = (r + border) * module_px
            parts.append(
                f'<rect x="{x}" y="{y}" width="{module_px}" height="{module_px}" fill="{_FG}"/>'
            )
    parts.append("</svg>")
    return "".join(parts)
