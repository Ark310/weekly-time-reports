from __future__ import annotations

import re

from wtr.report import brand


def test_css_hex_converts_openpyxl_argb():
    from wtr.gui.palette import css_hex
    assert css_hex("FF51639E") == "#51639e"
    assert css_hex("FF3F4F82") == "#3f4f82"
    assert css_hex("#already") == "#already"     # idempotent, not double-prefixed


def test_the_palette_is_derived_from_brand_not_retyped():
    """One source of truth. A second copy drifts, and then the window and the
    workbook disagree about Contoso's own colour."""
    from wtr.gui import palette
    assert palette.BRAND == palette.css_hex(brand.BRAND)
    assert palette.BRAND_DEEP == palette.css_hex(brand.BRAND_DEEP)


def test_red_flag_matches_the_workbooks_own_red_text():
    """Task 8 flags a below-threshold average red 'matching the workbook'. If
    RED_FLAG were an independently chosen red instead of a conversion of the
    workbook's own red text colour, the preview panel and the workbook could
    show two different reds for the same condition."""
    from wtr.gui.palette import RED_FLAG, css_hex
    assert RED_FLAG == css_hex(brand._RED_FONT.color.rgb)


def test_stylesheet_mentions_the_brand_colour_and_is_not_empty():
    from wtr.gui.palette import BRAND, stylesheet
    css = stylesheet()
    assert BRAND in css
    assert len(css) > 100


def test_each_derived_colour_is_used_as_a_real_css_property_value():
    """The test above only checks that BRAND appears *somewhere* in a string
    over 100 characters -- a stylesheet that dumped every colour into a
    docstring-style comment, and did no actual styling with them, would still
    pass it. This checks each colour is actually assigned to a CSS property
    (":  <colour>;"), which a comment-only or unused-constant stylesheet would
    fail."""
    from wtr.gui.palette import BRAND, BRAND_DEEP, WARM, RED_FLAG, stylesheet
    css = stylesheet()
    for colour in (BRAND, BRAND_DEEP, WARM, RED_FLAG):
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
