"""Writes static/css/theme-dark.css: the dark-screen version of every colour in the staff app's stylesheets.

Run it after changing any stylesheet:  python manage.py make_dark_css
It reads the stylesheets in the order templates/base.html loads them, finds every colour in a background, text or border,
and writes the same rule for dark screens with that colour turned dark (backgrounds, borders) or light (text), keeping its
hue. Colours that already work on dark (buttons, the blue sidebar, white text) are left alone. Print is never affected.
The same rules are written twice: for "Dark", and for "Same as this computer" when the computer is set to dark.
"""
import colorsys
import re
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

CSS = Path(settings.BASE_DIR) / "static" / "css"
OUT = CSS / "theme-dark.css"
BG_PROPS = {"background", "background-color", "background-image"}
TEXT_PROPS = {"color", "caret-color", "-webkit-text-fill-color", "text-decoration-color"}
BORDER_PROPS = {"border", "border-color", "border-top", "border-right", "border-bottom", "border-left", "border-top-color",
                "border-bottom-color", "border-left-color", "border-right-color", "outline", "outline-color", "column-rule"}
COLOR = re.compile(r"#[0-9a-fA-F]{8}\b|#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b|rgba?\([^)]*\)|\bwhite\b|\bblack\b")
VAR = re.compile(r"var\(\s*(--[\w-]+)\s*(?:,[^)]*)?\)")


def parse_color(text):
    t = text.lower()
    if t == "white":
        return 1, 1, 1, 1
    if t == "black":
        return 0, 0, 0, 1
    if t.startswith("#"):
        h = t[1:]
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        a = int(h[6:8], 16) / 255 if len(h) == 8 else 1
        return int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255, a
    parts = [p.strip() for p in re.split(r"[,/ ]+", t[t.index("(") + 1:-1]) if p.strip()]
    r, g, b = (float(p) / 255 for p in parts[:3])
    a = float(parts[3].rstrip("%")) / (100 if parts[3].endswith("%") else 1) if len(parts) > 3 else 1
    return r, g, b, a


def fmt(r, g, b, a):
    r, g, b = (round(max(0, min(1, v)) * 255) for v in (r, g, b))
    return f"#{r:02x}{g:02x}{b:02x}" if a >= 0.999 else f"rgba({r},{g},{b},{round(a, 3)})"


def to_dark(text, kind):
    """The dark-screen version of one colour, or None to keep it."""
    r, g, b, a = parse_color(text)
    h, light, s = colorsys.rgb_to_hls(r, g, b)
    tinted = s >= 0.25 and light < 0.985  # a coloured tint (badge, highlight), not a grey or white
    if s < 0.15:                        # greys lean toward SparkVy blue, like the dark panels
        h, s = 0.6, (0.36 if kind != "text" else 0.2)
    if kind == "bg":
        if a < 0.5:
            return None                 # see-through highlights (sidebar hover, soft tints) work on both
        if a < 1 and light > 0.9:       # white glass (topbar) -> dark glass
            return fmt(*colorsys.hls_to_rgb(0.6, 0.1, 0.35), a)
        if light < 0.82:
            return None                 # buttons, sidebar, pipeline: already dark enough
        if tinted:                      # badges and highlights keep a visible tint of their colour
            return fmt(*colorsys.hls_to_rgb(h, 0.17 + (light - 0.82) / 0.18 * 0.03, min(s, 0.5)), a)
        new_l = 0.078 + (light - 0.82) / 0.18 * 0.034     # white -> the card colour (#121a27), greys a shade darker
        return fmt(*colorsys.hls_to_rgb(h, new_l, min(s, 0.45)), a)
    if kind == "text":
        if light >= 0.5 or a < 0.3:
            return None                 # white or light text is already readable
        new_l = 0.93 - light * 0.55
        return fmt(*colorsys.hls_to_rgb(h, new_l, min(s, 0.75)), a)
    if light < 0.78 or a < 0.5:
        return None                     # coloured accent borders and see-through lines stay
    new_l = 0.17 + (light - 0.78) / 0.22 * 0.1
    return fmt(*colorsys.hls_to_rgb(h, new_l, min(s, 0.35)), a)


def strip_comments(css):
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def blocks(css):
    """Yields (media, selector, body) for every rule; media is '' or the @media condition."""
    i, n = 0, len(css)
    while i < n:
        j = css.find("{", i)
        if j < 0:
            return
        head = css[i:j].strip()
        depth, k = 1, j + 1
        while depth and k < n:
            depth += {"{": 1, "}": -1}.get(css[k], 0)
            k += 1
        body = css[j + 1:k - 1]
        if head.startswith("@media"):
            for _, sel, inner in blocks(body):
                yield head[len("@media"):].strip(), sel, inner
        elif not head.startswith("@"):
            yield "", head, body
        i = k


def declarations(body):
    for part in re.split(r";(?![^(]*\))", body):
        if ":" in part:
            prop, value = part.split(":", 1)
            yield prop.strip().lower(), value.strip()


def scoped(selector, scope):
    """Prefix each selector with the theme switch inside :where(), which adds no weight: each dark rule ranks exactly
    like its light original, so "selected" and "hover" styles still win over plain ones."""
    out = []
    scope = f":where({scope})"
    for sel in re.split(r",(?![^(]*\))", selector):
        sel = sel.strip()
        if sel.startswith(":root") or sel.startswith("html"):
            rest = sel[len(":root"):] if sel.startswith(":root") else sel[len("html"):]
            out.append(f"html{scope}{rest}" if rest[:1] in ("[", ":", ".") else f"{scope}{rest}")
        else:
            out.append(f"{scope} {sel}")
    return ",".join(out)


# Parts that must look the same on dark screens: the logo tile and the sign-in page's blue panel.
KEEP = re.compile(r"brand-mark|auth-brand")


def dark_tokens():
    """Custom properties that theme.css already redefines for dark screens: rules using them need no copy."""
    css = strip_comments((CSS / "theme.css").read_text(encoding="utf-8"))
    names = set()
    for _, selector, body in blocks(css):
        if 'data-theme="dark"' in selector and selector.strip().startswith("html[data-theme=\"dark\"]") and " " not in selector.strip():
            names |= {p for p, _ in declarations(body) if p.startswith("--")}
    return names


def stylesheet_order():
    base = (Path(settings.BASE_DIR) / "templates" / "base.html").read_text(encoding="utf-8")
    names = re.findall(r"static 'css/([\w.-]+\.css)'", base)
    return [n for n in names if n != OUT.name]


class Command(BaseCommand):
    help = "Generate static/css/theme-dark.css from the staff stylesheets."

    def handle(self, *args, **options):
        tokens, rules, own = {}, [], dark_tokens()
        for name in stylesheet_order():
            css = strip_comments((CSS / name).read_text(encoding="utf-8"))
            for media, selector, body in blocks(css):
                if "print" in media or "data-theme" in selector or KEEP.search(selector):
                    continue
                if selector.strip() in (":root", "html"):
                    tokens.update({p: v for p, v in declarations(body) if p.startswith("--")})
                out = []
                for prop, value in declarations(body):
                    kind = "bg" if prop in BG_PROPS else "text" if prop in TEXT_PROPS else "border" if prop in BORDER_PROPS else None
                    if not kind or "url(" in value:
                        continue
                    resolved = VAR.sub(lambda m: m.group(0) if m.group(1) in own else tokens.get(m.group(1), m.group(0)), value)
                    changed = [False]

                    def swap(m, kind=kind, changed=changed):
                        new = to_dark(m.group(0), kind)
                        if new:
                            changed[0] = True
                            return new
                        return m.group(0)
                    new_value = COLOR.sub(swap, resolved)
                    if changed[0]:
                        out.append(f"{prop}:{new_value}")
                if out:
                    rules.append((media, selector, ";".join(out)))

        def render(scope):
            lines = []
            for media, selector, body in rules:
                rule = f"{scoped(selector, scope)}{{{body}}}"
                lines.append(f"@media {media}{{{rule}}}" if media else rule)
            return "\n".join(lines)

        header = ("/* GENERATED by `python manage.py make_dark_css` from the stylesheets base.html loads. Do not edit by hand:\n"
                  "   change the light stylesheet (or the rules in theme.css) and run the command again. */\n")
        text = (header
                + "@media screen{\n" + render('html[data-theme="dark"]') + "\n}\n"
                + "@media screen and (prefers-color-scheme:dark){\n" + render('html[data-theme="system"]') + "\n}\n")
        OUT.write_text(text, encoding="utf-8")
        self.stdout.write(f"Wrote {OUT.name}: {len(rules)} rules from {len(stylesheet_order())} stylesheets.")
