"""Package the native Apple Silicon CamTop application."""
import os
from pathlib import Path
import plistlib
from subprocess import run

here = Path(__file__).resolve().parent
os.chdir(here)
app = Path('CamTop.app')
contents = app / 'Contents'
resources = contents / 'Resources'
binary = contents / 'MacOS/CamTop'
resources.mkdir(parents=True, exist_ok=True)
binary.parent.mkdir(parents=True, exist_ok=True)
for extra in ('readmem.elf', 'camrec.elf'):
    src = here / 'tools' / extra
    if src.exists():
        (resources / extra).write_bytes(src.read_bytes())
info = dict(CFBundleName='CamTop', CFBundleExecutable='CamTop', CFBundleIdentifier='local.lumix.camtop',
            CFBundleVersion='20', CFBundleShortVersionString='2.8', CFBundlePackageType='APPL',
            LSMinimumSystemVersion='14.0', NSHighResolutionCapable=True)
(contents / 'Info.plist').write_bytes(plistlib.dumps(info))
run(['swiftc', '-O', '-target', 'arm64-apple-macos14.0', 'Source.swift', 'CamTop.swift', '-o', binary], check=True)
run(['codesign', '--force', '--sign', '-', app], check=True)
run(['codesign', '--verify', '--strict', app], check=True)
run(['ditto', '-c', '-k', '--keepParent', app, 'CamTop-Mac.zip'], check=True)
print('CamTop: built v2.8 (20) · resources:', sorted(p.name for p in resources.iterdir()))
