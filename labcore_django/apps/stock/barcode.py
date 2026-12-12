"""Code 128 (set B) barcodes as SVG, pure Python. Readable by any ordinary USB / Bluetooth barcode scanner."""
from html import escape

# Bar/space widths for symbol values 0–105, then STOP (7 elements). Each symbol is 11 modules wide, STOP 13.
PATTERNS = [
    "212222", "222122", "222221", "121223", "121322", "131222", "122213", "122312", "132212", "221213",
    "221312", "231212", "112232", "122132", "122231", "113222", "123122", "123221", "223211", "221132",
    "221231", "213212", "223112", "312131", "311222", "321122", "321221", "312212", "322112", "322211",
    "212123", "212321", "232121", "111323", "131123", "131321", "112313", "132113", "132311", "211313",
    "231113", "231311", "112133", "112331", "132131", "113123", "113321", "133121", "313121", "211331",
    "231131", "213113", "213311", "213131", "311123", "311321", "331121", "312113", "312311", "332111",
    "314111", "221411", "431111", "111224", "111422", "121124", "121421", "141122", "141221", "112214",
    "112412", "122114", "122411", "142112", "142211", "241211", "221114", "413111", "241112", "134111",
    "111242", "121142", "121241", "114212", "124112", "124211", "411212", "421112", "421211", "212141",
    "214121", "412121", "111143", "111341", "131141", "114113", "114311", "411113", "411311", "113141",
    "114131", "311141", "411131", "211412", "211214", "211232",
]
STOP = "2331112"
START_B = 104


def encode(text: str) -> list[int]:
    """Symbol values (start, data, checksum) for printable ASCII text."""
    if not text or any(not 32 <= ord(ch) <= 126 for ch in text):
        raise ValueError("Barcodes can hold only plain letters, digits and symbols.")
    values = [START_B] + [ord(ch) - 32 for ch in text]
    checksum = (values[0] + sum(i * v for i, v in enumerate(values[1:], start=1))) % 103
    return values + [checksum]


def modules(text: str) -> str:
    """'1' for bar, '0' for space, one character per module, including the stop pattern."""
    out = []
    for pattern in [PATTERNS[v] for v in encode(text)] + [STOP]:
        for i, width in enumerate(pattern):
            out.append(("1" if i % 2 == 0 else "0") * int(width))
    return "".join(out)


def svg(text: str, *, module=2, height=60, label=True) -> str:
    bars = modules(text)
    quiet = 10 * module
    width = len(bars) * module + 2 * quiet
    rects, i = [], 0
    while i < len(bars):
        if bars[i] == "1":
            j = i
            while j < len(bars) and bars[j] == "1":
                j += 1
            rects.append(f'<rect x="{quiet + i * module}" y="0" width="{(j - i) * module}" height="{height}"/>')
            i = j
        else:
            i += 1
    text_h = 16 if label else 0
    caption = f'<text x="{width / 2}" y="{height + 13}" text-anchor="middle" font-family="monospace" font-size="12">{escape(text)}</text>' if label else ""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height + text_h}" width="{width}" height="{height + text_h}" '
            f'role="img" aria-label="Barcode {escape(text)}"><rect width="100%" height="100%" fill="#fff"/><g fill="#000">{"".join(rects)}</g>{caption}</svg>')
