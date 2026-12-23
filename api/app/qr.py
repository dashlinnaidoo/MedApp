"""Draws a QR code (ISO/IEC 18004), so the check-in poster needs no extra package.

Text only, error correction level M (about 15% of the code can be damaged), and
up to 213 bytes, which is plenty for a web address.
"""

EC_WORDS = (0, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26)  # per block, for versions 1 to 10
BLOCKS = (0, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5)
CENTRES = (
    *((), (), (6, 18), (6, 22), (6, 26), (6, 30), (6, 34)),
    *((6, 22, 38), (6, 24, 42), (6, 26, 46), (6, 28, 50)),
)
MASKS = (
    lambda x, y: (x + y) % 2,
    lambda x, y: y % 2,
    lambda x, y: x % 3,
    lambda x, y: (x + y) % 3,
    lambda x, y: (x // 3 + y // 2) % 2,
    lambda x, y: x * y % 2 + x * y % 3,
    lambda x, y: (x * y % 2 + x * y % 3) % 2,
    lambda x, y: ((x + y) % 2 + x * y % 3) % 2,
)


def _total_words(v: int) -> int:
    """Data and error correction words that fit in this version."""
    bits = (16 * v + 128) * v + 64
    if v >= 2:
        n = v // 7 + 2
        bits -= (25 * n - 10) * n - 55
        if v >= 7:
            bits -= 36
    return bits // 8


def _mul(a: int, b: int) -> int:
    out = 0
    for i in range(7, -1, -1):
        out = (out << 1) ^ ((out >> 7) * 0x11D)
        out ^= ((b >> i) & 1) * a
    return out


def _error_words(data: list[int], count: int) -> list[int]:
    divisor, root = [0] * (count - 1) + [1], 1
    for _ in range(count):
        for j in range(count):
            divisor[j] = _mul(divisor[j], root)
            if j + 1 < count:
                divisor[j] ^= divisor[j + 1]
        root = _mul(root, 2)
    rest = [0] * count
    for word in data:
        factor = word ^ rest.pop(0)
        rest.append(0)
        rest = [r ^ _mul(d, factor) for r, d in zip(rest, divisor, strict=True)]
    return rest


def _words(text: str) -> tuple[int, list[int]]:
    """The smallest version the text fits in, and its words in drawing order."""
    raw = text.encode()
    for v in range(1, 11):
        room = _total_words(v) - EC_WORDS[v] * BLOCKS[v]
        length_bits = 8 if v < 10 else 16
        if 4 + length_bits + 8 * len(raw) <= room * 8:
            break
    else:
        raise ValueError("This text is too long for a QR code")
    bits = f"0100{len(raw):0{length_bits}b}" + "".join(f"{b:08b}" for b in raw)
    bits += "0" * min(4, room * 8 - len(bits))
    bits += "0" * (-len(bits) % 8)
    data = [int(bits[i : i + 8], 2) for i in range(0, len(bits), 8)]
    data += [(0xEC, 0x11)[i % 2] for i in range(room - len(data))]

    short = room // BLOCKS[v]
    long_ones = room % BLOCKS[v]
    blocks, at = [], 0
    for i in range(BLOCKS[v]):
        size = short + (i >= BLOCKS[v] - long_ones)
        blocks.append(data[at : at + size])
        at += size
    errors = [_error_words(b, EC_WORDS[v]) for b in blocks]
    words = [b[i] for i in range(short + 1) for b in blocks if i < len(b)]
    return v, words + [e[i] for i in range(EC_WORDS[v]) for e in errors]


def _check_bits(value: int, bits: int, generator: int) -> int:
    rest = value << bits
    for i in range(rest.bit_length() - 1, bits - 1, -1):
        if rest >> i & 1:
            rest ^= generator << (i - bits)
    return value << bits | rest


class _Grid:
    def __init__(self, version: int):
        self.version, self.size = version, version * 4 + 17
        self.dark = [[False] * self.size for _ in range(self.size)]
        self.fixed = [[False] * self.size for _ in range(self.size)]

    def put(self, x: int, y: int, dark: bool) -> None:
        if 0 <= x < self.size and 0 <= y < self.size:
            self.dark[y][x], self.fixed[y][x] = dark, True

    def patterns(self) -> None:
        n = self.size
        for i in range(n):
            self.put(6, i, i % 2 == 0)
            self.put(i, 6, i % 2 == 0)
        for cx, cy in ((3, 3), (n - 4, 3), (3, n - 4)):
            for dx in range(-4, 5):
                for dy in range(-4, 5):
                    self.put(cx + dx, cy + dy, max(abs(dx), abs(dy)) not in (2, 4))
        centres = CENTRES[self.version]
        for cx in centres:
            for cy in centres:
                if (cx, cy) in ((6, 6), (6, n - 7), (n - 7, 6)):
                    continue
                for dx in range(-2, 3):
                    for dy in range(-2, 3):
                        self.put(cx + dx, cy + dy, max(abs(dx), abs(dy)) != 1)
        if self.version >= 7:
            bits = _check_bits(self.version, 12, 0x1F25)
            for i in range(18):
                a, b = n - 11 + i % 3, i // 3
                self.put(a, b, bool(bits >> i & 1))
                self.put(b, a, bool(bits >> i & 1))
        self.format(0)

    def format(self, mask: int) -> None:
        n = self.size
        bits = _check_bits(mask, 10, 0x537) ^ 0x5412  # level M is 00

        def bit(i: int) -> bool:
            return bool(bits >> i & 1)

        for i in range(6):
            self.put(8, i, bit(i))
        self.put(8, 7, bit(6))
        self.put(8, 8, bit(7))
        self.put(7, 8, bit(8))
        for i in range(9, 15):
            self.put(14 - i, 8, bit(i))
        for i in range(8):
            self.put(n - 1 - i, 8, bit(i))
        for i in range(8, 15):
            self.put(8, n - 15 + i, bit(i))
        self.put(8, n - 8, True)

    def fill(self, words: list[int]) -> None:
        bits = iter("".join(f"{w:08b}" for w in words))
        n = self.size
        for right in range(n - 1, 0, -2):
            if right <= 6:
                right -= 1
            up = (right + 1) & 2 == 0
            for step in range(n):
                y = n - 1 - step if up else step
                for x in (right, right - 1):
                    if not self.fixed[y][x]:
                        self.dark[y][x] = next(bits, "0") == "1"

    def mask(self, rule) -> None:
        for y in range(self.size):
            for x in range(self.size):
                if not self.fixed[y][x] and rule(x, y) == 0:
                    self.dark[y][x] = not self.dark[y][x]

    def penalty(self) -> int:
        """How hard this would be to scan: long runs, blocks, false corners, too dark or light."""
        n, score = self.size, 0
        lines = ["".join("1" if d else "0" for d in row) for row in self.dark]
        lines += ["".join(column) for column in zip(*lines, strict=True)]
        for line in lines:
            run = 1
            for a, b in zip(line, line[1:] + "x", strict=True):
                if a == b:
                    run += 1
                    continue
                score += run - 2 if run >= 5 else 0
                run = 1
            for corner in ("10111010000", "00001011101"):
                score += 40 * sum(line.startswith(corner, i) for i in range(n - 10))
        d = self.dark
        score += 3 * sum(
            d[y][x] == d[y][x + 1] == d[y + 1][x] == d[y + 1][x + 1]
            for y in range(n - 1)
            for x in range(n - 1)
        )
        percent = 100 * sum(map(sum, d)) / n**2
        return score + 10 * int(abs(percent - 50) / 5)


def encode(text: str) -> list[list[bool]]:
    """The code as rows of dark (True) and light squares, without the white border."""
    version, words = _words(text)
    grid = _Grid(version)
    grid.patterns()
    grid.fill(words)
    scores = []
    for i, rule in enumerate(MASKS):
        grid.mask(rule)
        grid.format(i)
        scores.append(grid.penalty())
        grid.mask(rule)  # masking twice puts it back
    best = scores.index(min(scores))
    grid.mask(MASKS[best])
    grid.format(best)
    return grid.dark


def svg_path(grid: list[list[bool]], border: int = 4) -> str:
    """The dark squares as the ``d`` of one SVG path. The picture is ``len(grid) + 2 * border`` wide."""
    return "".join(
        f"M{x + border} {y + border}h1v1h-1z"
        for y, row in enumerate(grid)
        for x, dark in enumerate(row)
        if dark
    )
