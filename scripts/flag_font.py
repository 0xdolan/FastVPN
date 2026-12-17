# /// script
# requires-python = ">=3.12"
# dependencies = ["fonttools>=4.60"]
# ///
"""Rebuild src/fastvpn/assets/FastVPNFlags.ttf from Google's Noto Color Emoji.

    uv run --script scripts/flag_font.py /usr/share/fonts/truetype/noto/NotoColorEmoji.ttf

Each flag gets a code point of its own. Some terminals draw the two characters of
a normal flag emoji separately, so no ordinary font can show flags there.
"""

from __future__ import annotations

import sys
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont

SOURCE = Path(__file__).resolve().parent.parent / "src"
sys.path.insert(0, str(SOURCE))

from fastvpn.countries import NAMES  # noqa: E402
from fastvpn.flags import emoji, single  # noqa: E402


def main(noto: str) -> None:
    font = TTFont(noto)
    glyphs = font.getBestCmap()
    pairs = {}
    for lookup in font["GSUB"].table.LookupList.Lookup:
        for table in lookup.SubTable:
            table = getattr(table, "ExtSubTable", table)
            if table.LookupType == 4:
                pairs.update({(first, *item.Component): item.LigGlyph for first, items in table.ligatures.items() for item in items})
    flags = {ord(single(code)): pairs[tuple(glyphs[ord(char)] for char in emoji(code))] for code in NAMES}
    for table in font["cmap"].tables:
        if table.format == 12:
            table.cmap.update(flags)
    options = subset.Options(layout_features=[], name_IDs=["*"], notdef_outline=True)
    options.drop_tables += ["GSUB"]
    subsetter = subset.Subsetter(options)
    subsetter.populate(unicodes=flags)
    subsetter.subset(font)
    for name in font["name"].names:
        if name.nameID in (1, 3, 4, 6, 16):
            name.string = "FastVPNFlags" if name.nameID == 6 else "FastVPN Flags"
    font.save(SOURCE / "fastvpn" / "assets" / "FastVPNFlags.ttf")
    print(f"{len(flags)} flags")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(sys.argv[1])
