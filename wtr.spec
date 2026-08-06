# PyInstaller spec for the Contoso Weekly Time Ledger desktop app.
#
#   python -m PyInstaller wtr.spec --noconfirm
#
# Four hazards are handled explicitly rather than discovered in a built exe,
# where every one of them fails only at runtime and only for the user:
#
# 1. Chrome is NOT bundled, by design. The app drives the user's installed Google
#    Chrome via channel="chrome", so Playwright's own browser downloads are not
#    needed. Playwright the package *is* needed, including its driver files, which
#    are data rather than importable modules -- hence collect_all.
# 2. keyring loads its backends dynamically, so nothing imports the Windows vault
#    backend statically and PyInstaller cannot see it. Without the hiddenimports
#    below, credential lookup fails *only* in the frozen exe, which is the worst
#    place to find out.
# 3. assets/ must ship as data, and wtr.gui.assets.assets_dir() already resolves
#    sys._MEIPASS when frozen so the logo and icon are found inside the bundle.
# 4. openpyxl is imported lazily in places; collect_submodules keeps its writer
#    machinery from being tree-shaken out.

from PyInstaller.utils.hooks import collect_all, collect_submodules

playwright_datas, playwright_binaries, playwright_hidden = collect_all("playwright")

hiddenimports = [
    # keyring's Windows backend and its dependency chain, all resolved at runtime.
    "keyring.backends.Windows",
    "keyring.backends.chainer",
    "keyring.backends.fail",
    "win32ctypes.core",
    "win32ctypes.core.cffi",
    "win32ctypes.core.ctypes",
    *playwright_hidden,
    *collect_submodules("openpyxl"),
]

a = Analysis(
    ["wtr/gui/__main__.py"],
    pathex=["."],
    binaries=playwright_binaries,
    datas=[("assets", "assets"), *playwright_datas],
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    # Trimming the heavy Qt modules this app never touches. PySide6 ships
    # WebEngine, 3D, multimedia and charts; none are imported here, and leaving
    # them in roughly doubles the bundle for no benefit.
    excludes=[
        "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
        "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.QtMultimedia",
        "PySide6.QtCharts", "PySide6.QtQuick", "PySide6.QtQml",
        "tkinter", "matplotlib", "IPython",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    name="ContosoWeeklyTimeLedger",
    debug=False,
    strip=False,
    upx=False,
    # Windowed: a console flashing behind a desktop app looks broken.
    console=False,
    icon="assets/clock_icon.ico",
)
