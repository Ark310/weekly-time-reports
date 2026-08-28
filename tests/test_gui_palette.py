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


# --- header contrast (the logo is dark-ink on a light ground) -------------

def _rule(css: str, selector: str) -> str:
    """The body of one CSS rule, or '' if the selector is absent."""
    import re
    m = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", css)
    return m.group(1) if m else ""


def test_the_header_is_light_so_the_dark_ink_logo_reads():
    """Measured: the logo's ink is dark navy -- dominant rgb(64,96,128) with
    rgb(32,32,96). Painting the medium-blue BRAND behind it was dark-on-medium and
    read as muddy, which is what the user reported."""
    from wtr.gui.palette import BRAND, HEADER_BG, stylesheet

    header = _rule(stylesheet(), "#header")
    assert f"background-color: {HEADER_BG}" in header
    assert f"background-color: {BRAND}" not in header,         "the brand colour must not sit behind a dark-ink logo"
    # near-white: every channel high
    assert all(int(HEADER_BG[i:i + 2], 16) > 0xE0 for i in (1, 3, 5))


def test_the_brand_colour_survives_as_an_accent():
    """Removing the blue bar must not remove the branding."""
    from wtr.gui.palette import BRAND, stylesheet

    css = stylesheet()
    assert BRAND in css
    assert f"border-bottom: 3px solid {BRAND}" in _rule(css, "#header")


def test_the_logo_label_is_explicitly_transparent():
    """The PNG is 81% transparent, so any fill on its label becomes the white box
    the user saw pasted onto the bar."""
    from wtr.gui.palette import stylesheet

    assert "background-color: transparent" in _rule(stylesheet(), "#logoLabel")


def test_the_header_title_does_not_repeat_the_logo_wordmark():
    """The logo already reads 'Contoso Group', so the title beside it need not.

    WINDOW_TITLE keeps the full name for the taskbar and for the no-logo fallback,
    where the title is the only thing naming the company.
    """
    from wtr.gui.main_window import HEADER_TEXT, WINDOW_TITLE

    assert "Contoso" not in HEADER_TEXT
    assert "Contoso" in WINDOW_TITLE


# --- the widgets the global QWidget rule hijacks ---------------------------

def test_unselected_tabs_are_given_a_visible_colour():
    """The bug this guards is measured, not theoretical.

    `QMainWindow, QWidget { background-color: ... }` also matches QTabBar, which
    hands tab painting to Qt's stylesheet engine. With no `QTabBar::tab` rule,
    the real Windows platform painted **only the selected tab** -- a grey pill --
    and every unselected tab as blank white. On the Email tab that left Home
    invisible and no way back to the report.
    """
    from wtr.gui.palette import MUTED, stylesheet

    css = stylesheet()
    unselected = _rule(css, "QTabBar::tab")
    assert f"color: {MUTED}" in unselected, "an unselected tab needs a text colour"


def test_the_selected_tab_is_distinguishable_from_the_others():
    from wtr.gui.palette import BRAND, BRAND_DEEP, stylesheet

    selected = _rule(stylesheet(), "QTabBar::tab:selected")
    assert f"color: {BRAND_DEEP}" in selected
    assert f"border-bottom: 3px solid {BRAND}" in selected


def test_selecting_a_tab_cannot_change_the_row_height():
    """The unselected underline is transparent rather than absent, so the tab row
    does not jump by 3px every time a different tab is clicked."""
    from wtr.gui.palette import stylesheet

    assert "border-bottom: 3px solid transparent" in _rule(stylesheet(), "QTabBar::tab")


def test_every_hijacked_input_class_is_styled_back():
    """Naming them individually: a class left out of this list is a control that
    silently loses its border and reads as a bare underline."""
    from wtr.gui.palette import BORDER, stylesheet

    css = stylesheet()
    for widget in ("QLineEdit", "QPlainTextEdit", "QComboBox", "QSpinBox",
                   "QTimeEdit"):
        assert widget in css, f"{widget} keeps the stylesheet engine's blank default"
    assert BORDER in css


def test_the_check_indicators_get_an_actual_box():
    """Unstyled, a tree check renders as a floating glyph with no box, which reads
    as decoration rather than something clickable."""
    from wtr.gui.palette import BRAND_DEEP, WARM, stylesheet

    css = stylesheet()
    assert "border" in _rule(css, "QTreeView::indicator")
    assert BRAND_DEEP in _rule(css, "QTreeView::indicator:checked")
    assert WARM in _rule(css, "QTreeView::indicator:indeterminate"), \
        "a partly-selected department must be distinguishable from both others"


def test_the_neutrals_are_not_secretly_brand_colours_retyped():
    """Same rule as the rest of this module: no hand-typed copy of a brand hex."""
    from wtr.gui.palette import BORDER, BRAND, BRAND_DEEP, MUTED, SURFACE

    for neutral in (BORDER, SURFACE, MUTED):
        assert neutral not in (BRAND, BRAND_DEEP)


def test_the_scrollbars_are_styled_too():
    """The tables scroll horizontally by design when the columns do not fit, so an
    unstyled default bar is a common sight, not a corner case."""
    from wtr.gui.palette import stylesheet

    css = stylesheet()
    assert "QScrollBar::handle" in css
    assert "QScrollBar::add-line" in css, "the stepper arrows need removing"


# --- contrast, measured rather than eyeballed -------------------------------

def _luminance(css: str) -> float:
    """WCAG relative luminance for a #rrggbb string."""
    value = css.lstrip("#")
    if len(value) == 3:
        value = "".join(c * 2 for c in value)
    channels = []
    for index in (0, 2, 4):
        raw = int(value[index:index + 2], 16) / 255
        channels.append(raw / 12.92 if raw <= 0.03928
                        else ((raw + 0.055) / 1.055) ** 2.4)
    red, green, blue = channels
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(foreground: str, background: str) -> float:
    a, b = _luminance(foreground), _luminance(background)
    lighter, darker = max(a, b), min(a, b)
    return (lighter + 0.05) / (darker + 0.05)


def test_the_contrast_helper_agrees_with_known_values():
    """Guard the guard. A ratio function with a bug would pass everything below."""
    assert contrast("#000000", "#ffffff") == pytest.approx(21.0, abs=0.01)
    assert contrast("#ffffff", "#ffffff") == pytest.approx(1.0, abs=0.01)
    # Symmetrical: order of arguments must not matter.
    assert contrast("#3f4f82", "#ffffff") == pytest.approx(
        contrast("#ffffff", "#3f4f82"), abs=0.001)


def test_every_text_pair_meets_the_contrast_minimum():
    """Design Guideline - Accessibility: text up to 17pt needs at least 4.5:1.

    Nothing here is larger than 17pt except the masthead title, so 4.5:1 applies
    throughout. The disabled pair is included deliberately rather than exempted:
    Save Excel, Save PDF and Email report are all disabled until a report has run,
    so that IS their normal appearance, and it measured 1.62:1 before this test
    existed -- the operator could not read what the buttons would do.

    Looped rather than parametrized because every test in this file imports the
    palette in its own body, which keeps PySide6 out of collection; a parametrize
    decorator is evaluated at module scope and cannot.
    """
    from wtr.gui import palette

    pairs = (
        ("muted caption on white", palette.MUTED, "#ffffff"),
        ("heading on white", palette.BRAND_DEEP, "#ffffff"),
        ("button text on brand", "#ffffff", palette.BRAND_DEEP),
        ("button text on brand hover", "#ffffff", palette.BRAND),
        ("disabled button text", palette.DISABLED_FG, palette.DISABLED_BG),
        ("red flag text on its fill", palette.RED_FLAG_FG, palette.RED_FLAG_BG),
        ("amber text on its fill", palette.AMBER_FLAG_FG, palette.AMBER_FLAG_BG),
    )
    failures = [
        f"{name}: {contrast(fg, bg):.2f}:1 ({fg} on {bg})"
        for name, fg, bg in pairs if contrast(fg, bg) < 4.5
    ]
    assert not failures, "below the 4.5:1 minimum: " + "; ".join(failures)


def test_the_disabled_pair_is_still_visibly_inactive():
    """Legible is not the only requirement -- it must still read as disabled.

    Raising the contrast until the disabled state looks enabled would trade one
    usability problem for a worse one: a button that looks clickable and is not.
    """
    from wtr.gui import palette

    assert contrast(palette.DISABLED_FG, palette.DISABLED_BG) < \
        contrast("#ffffff", palette.BRAND_DEEP), \
        "the disabled state should not have more contrast than the enabled one"
