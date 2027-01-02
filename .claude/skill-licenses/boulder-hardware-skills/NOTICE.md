# Notice

boulder-hardware is written by Gela Kochiev (Boulder.ge) and released under the MIT licence (`LICENSE`), with the exceptions and third-party material listed here.

## Files under another licence

| Files | Licence | Why |
|---|---|---|
| `skills/embedded-linux/examples/hello-module/hello.c`, `skills/embedded-linux/examples/hello-module/hello-overlay.dts` | GPL-2.0 | A Linux kernel module and its device-tree overlay. Kernel code must be GPL-compatible, and each file says so in its first line. |

## Third-party material in this repository

- **KiCad libraries.** The generated example boards and the KiCad test fixtures (under each skill's `tests/fixtures/` folder) contain footprints and symbols from the official KiCad libraries, which are licensed CC BY-SA 4.0 with an exception that lets them be used in designs without the licence extending to the design. See https://www.kicad.org/libraries/license/.
- **Board renders.** The template previews and the collage in `assets/` are renders of this plugin's own boards made with KiCad 10; the 3D models of the parts come from KiCad's library or are drawn by the generator.
- **Logo and icon.** The Boulder logo and the plugin icon belong to Boulder.ge. The MIT licence covers the software and the texts, not the brand: please do not use the logo for a fork or a product of your own.

## Used, not included

- **KiCad** (GPL-3.0-or-later) and **Freerouting** (GPL-3.0) are separate programs. The plugin calls them; `get_freerouting.py` downloads Freerouting from its official GitHub release and checks its SHA-256.
- **Fonts.** `make_font.py` renders glyphs from a font file you give it. No font is bundled. Check a font's licence before shipping its glyphs in a product.
- **Public KiCad projects** listed in `skills/board-review/examples/corpus/corpus.txt` are read at pinned commits by `corpus_run.py` to test the review; nothing from them is copied here. They belong to their authors under their own licences.

## Sources

Reference files name their sources (datasheets, reference manuals, standards, official documentation) next to the numbers they support. Short quotations from datasheets are used for verification under their publishers' terms; the documents themselves are not redistributed.
