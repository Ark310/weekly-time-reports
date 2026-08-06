from __future__ import annotations

import re

import pytest

from wtr.report import brand


def test_css_hex_converts_openpyxl_argb():
    from wtr.gui.palette import css_hex
    assert css_hex("FF51639E") == "#51639e"
    assert css_hex("FF3F4F82") == "#3f4f82"


def test_css_hex_rejects_anything_that_is_not_argb():
    """css_hex's whole job is to enforce 'derive the palette from brand.py's
    ARGB, never re-type a CSS literal'. Accepting an already-#-prefixed
    string unchanged (the original idempotent design) would let a value
    that bypassed that rule pass through silently; raising forces the
    caller to notice instead."""
    from wtr.gui.palette import css_hex
    for bad in ("#51639e", "FF51639", "FF51639EAB", "GG51639E", ""):
        with pytest.raises(ValueError):
            css_hex(bad)


def test_the_palette_is_derived_from_brand_not_retyped():
    """One source of truth. A second copy drifts, and then the window and the
    workbook disagree about Contoso's own colour."""
    from wtr.gui import palette
    assert palette.BRAND == palette.css_hex(brand.BRAND)
    assert palette.BRAND_DEEP == palette.css_hex(brand.BRAND_DEEP)


def test_red_flag_pair_matches_the_workbooks_own_red_rule():
    """Task 8 flags a below-threshold average red 'matching the workbook'.
    The workbook's red is a pair -- pale pink fill *with* dark red text via
    red_rule() -- so a single colour cannot match it: a cell tinted the text
    colour as a background would be near-black with unreadable text, the
    inverse of the workbook. Derived from brand.py's public RED_BG/RED_FG,
    not an independently chosen red that could drift from either half."""
    from wtr.gui.palette import RED_FLAG_BG, RED_FLAG_FG, css_hex
    assert RED_FLAG_BG == css_hex(brand.RED_BG)
    assert RED_FLAG_FG == css_hex(brand.RED_FG)


def test_palette_never_reaches_into_brands_private_names():
    """brand.py exposes RED_BG/RED_FG publicly for exactly this purpose.
    Reaching into brand._RED_FILL or brand._RED_FONT instead works today,
    but the leading underscore is a signal that those names are free to
    change without notice -- reaching past it breaks silently later."""
    import ast
    import inspect
    from wtr.gui import palette

    tree = ast.parse(inspect.getsource(palette))
    for node in ast.walk(tree):
        if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                and node.value.id == "brand" and node.attr.startswith("_")):
            raise AssertionError(f"reaches into private brand.{node.attr}")


def test_stylesheet_contains_the_brand_colour_and_styles_the_widgets_it_names():
    """Length was never a meaningful signal here -- 100 characters of
    whitespace would have passed the original len(css) > 100 check. Replaced
    with checks that the stylesheet actually targets the widgets palette.py's
    own docstring says it styles, not just that BRAND appears somewhere."""
    from wtr.gui.palette import BRAND, stylesheet
    css = stylesheet()
    assert BRAND in css
    for selector in ("QMainWindow", "QPushButton", "QHeaderView::section",
                      "QProgressBar", 'QLabel[flagged="true"]'):
        assert selector in css, f"{selector!r} is not styled"


def test_each_derived_colour_is_used_as_a_real_css_property_value():
    """Complements the test above: that one confirms the named widgets are
    styled at all, this confirms each derived colour is actually assigned to
    a CSS property (": <colour>;"), which a comment-only or unused-constant
    stylesheet would fail even if it happened to mention every selector."""
    from wtr.gui.palette import BRAND, BRAND_DEEP, WARM, RED_FLAG_BG, RED_FLAG_FG, stylesheet
    css = stylesheet()
    for colour in (BRAND, BRAND_DEEP, WARM, RED_FLAG_BG, RED_FLAG_FG):
        assert re.search(rf":\s*{re.escape(colour)}\s*;", css), (
            f"{colour!r} never appears as a CSS property value"
        )


def test_stylesheet_does_not_import_pyside6():
    """palette.py must stay importable with no display attached. Parsing the
    module's AST for actual import statements (rather than grepping source,
    which would also flag the word "PySide6" in this module's own
    explanatory docstring above; or checking sys.modules, which would give a
    false positive once some other test in the same process has imported
    PySide6 for an unrelated widget) is the precise check."""
    import ast
    import inspect
    from wtr.gui import palette

    tree = ast.parse(inspect.getsource(palette))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert not any(alias.name.split(".")[0] == "PySide6" for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.module is None or node.module.split(".")[0] != "PySide6"
