# PyInstaller spec for Ondina.exe (windowed, one folder).
# Build:  pyinstaller packaging/ondina.spec --noconfirm
from PyInstaller.utils.hooks import collect_all, collect_submodules

datas, binaries, hiddenimports = [], [], []
for pkg in ("sv_ttk", "pyatv", "zeroconf", "winrt", "miniaudio", "pycaw", "comtypes"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h
hiddenimports += collect_submodules("ondina") + ["pystray._win32", "darkdetect._windows_detect"]

a = Analysis(
    ["ondina_main.py"],
    pathex=["../src"],
    datas=datas,
    binaries=binaries,
    hiddenimports=hiddenimports,
    excludes=["pytest", "comtypes.test"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Ondina",
    icon="ondina.ico",
    console=False,
    version="version_info.txt",
)
coll = COLLECT(exe, a.binaries, a.datas, name="Ondina")
