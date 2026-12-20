"""Build a tiny dependency-free wheel for offline launcher tests."""
import hashlib
import json
import sys
import zipfile
from pathlib import Path

vendor = Path(sys.argv[1])
version = sys.argv[2]
wheel = vendor / f"deployr-{version}-py3-none-any.whl"
info = f"deployr-{version}.dist-info"
with zipfile.ZipFile(wheel, "w") as archive:
    archive.writestr("deployr/__init__.py", f"def installed_version(): return '{version}'")
    archive.writestr("deployr/launcher.py", "")
    archive.writestr("deployr/__main__.py", """
import json, os, signal, sys
if sys.argv[1:] == ["wait"]:
    signal.signal(signal.SIGTERM, lambda *args: sys.exit(42))
    print("waiting", flush=True)
    signal.pause()
print(json.dumps([sys.argv[1:], input(), sys.prefix, os.environ["DEPLOYR_INSTALLER"],
                  os.environ["DEPLOYR_NPM_VERSION"], os.environ["DEPLOYR_NODE_VERSION"]]))
sys.exit(23)
""")
    archive.writestr(f"{info}/METADATA", f"Metadata-Version: 2.1\nName: deployr\nVersion: {version}\n")
    archive.writestr(f"{info}/WHEEL", "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
    archive.writestr(f"{info}/RECORD", "".join(f"{name},,\n" for name in archive.namelist()))
digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
(vendor / "checksums.json").write_text(json.dumps({wheel.name: digest}))
