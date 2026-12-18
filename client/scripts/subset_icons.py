"""The icon font cut down to the icons the client uses (2026-10-06, the owner: "Improve first page load time"): the full
Material Symbols Outlined font is 4 MB and the page draws nothing in it until all of it has loaded (font-display: block);
the client uses about 90 of its 4,300 icons.

    python3 client/scripts/subset_icons.py         # writes src/assets/icons/ (run after using a new icon; `npm run build` checks)

An icon is kept when any quoted string or JSX text in src/ (or index.html) is one of the font's names, so names worked out at
run time from the source's own tables are kept too. Each icon keeps its filled form and every variable axis (fill, weight,
grade, optical size). Needs fontTools (pip install fonttools brotli).
"""
import json
import re
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont

CLIENT = Path(__file__).resolve().parent.parent
FONT = CLIENT / 'node_modules' / 'material-symbols' / 'material-symbols-outlined.woff2'
OUT = CLIENT / 'src' / 'assets' / 'icons'
NAME = re.compile(r"""['"`]([a-z0-9_]{2,40})['"`]|>\s*([a-z0-9_]{2,40})\s*<""")


def ligatures(font):
    """{icon name: glyph} from the font's ligature table."""
    char_of = {glyph: chr(code) for code, glyph in font.getBestCmap().items()}
    out = {}
    for lookup in font['GSUB'].table.LookupList.Lookup:
        for table in lookup.SubTable:
            table = getattr(table, 'ExtSubTable', table)
            for first, ligs in getattr(table, 'ligatures', {}).items():
                for lig in ligs:
                    out[''.join(char_of.get(g, '\0') for g in [first, *lig.Component])] = lig.LigGlyph
    return out


def used_names(names):
    files = [*CLIENT.joinpath('src').rglob('*.ts'), *CLIENT.joinpath('src').rglob('*.tsx'), *CLIENT.joinpath('src').rglob('*.css'), CLIENT / 'index.html']
    found = set()
    for path in files:
        for quoted, text in NAME.findall(path.read_text(encoding='utf8')):
            word = quoted or text
            if word in names:
                found.add(word)
    return found


def main():
    font = TTFont(FONT)
    names = ligatures(font)
    used = used_names(names)
    order = set(font.getGlyphOrder())
    glyphs = {names[n] for n in used}
    glyphs |= {f'{g}.fill' for g in glyphs if f'{g}.fill' in order}
    letters = ''.join(sorted({ch for n in used for ch in n}))
    options = subset.Options()
    options.flavor = 'woff2'
    options.layout_features = ['*']
    options.layout_closure = False       # else every ligature spelt with these letters comes back
    options.notdef_outline = True
    options.name_IDs = ['*']
    font = TTFont(FONT)
    subsetter = subset.Subsetter(options)
    subsetter.populate(glyphs=sorted(glyphs), text=letters)
    subsetter.subset(font)
    OUT.mkdir(parents=True, exist_ok=True)
    font.save(OUT / 'material-symbols-outlined-subset.woff2')
    (OUT / 'icons.json').write_text(json.dumps(sorted(used), indent=1) + '\n')
    css = (CLIENT / 'node_modules' / 'material-symbols' / 'outlined.css').read_text()
    (OUT / 'icons.css').write_text('/* Written by client/scripts/subset_icons.py from material-symbols/outlined.css (Apache-2.0): the icons in icons.json only. */\n'
                                   + css.replace('./material-symbols-outlined.woff2', './material-symbols-outlined-subset.woff2'))
    size = (OUT / 'material-symbols-outlined-subset.woff2').stat().st_size
    print(f'{len(used)} icons, {len(glyphs)} glyphs: {size / 1024:.0f} KB (was {FONT.stat().st_size / 1024:.0f} KB)')


if __name__ == '__main__':
    main()
