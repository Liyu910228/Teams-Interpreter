"""Build local release archives from the worktree and freshly built binaries."""
import json
from pathlib import Path
import re
import subprocess
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "release"
VERSION = json.loads((ROOT / "extension/manifest.json").read_text("utf8"))["version"]
SECRET = re.compile(rb"sk-(?:proj-|ws-)?[a-zA-Z0-9._-]{30,}|gh[pousr]_[a-zA-Z0-9]{32,}|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|[A-Za-z]:[\\/]Users[\\/][^\\/\s]+[\\/](?:AppData|Desktop|Documents)", re.I)


def package(kind, files):
    dest = OUT / f"Teams-Interpreter-{VERSION}-{kind}.zip"
    temp = dest.with_suffix(".tmp")
    try:
        with ZipFile(temp, "w", ZIP_DEFLATED, compresslevel=5) as archive:
            for name, path in sorted(files.items()):
                if (not path.resolve().is_relative_to(ROOT) or path.is_symlink()
                        or path.name.lower() in {"models.bin", "routing.json", "key.bin", "openai.bin"}
                        or (path.name.startswith(".env") and not path.name.endswith(".example"))
                        or (path.suffix.lower() in {".pem", ".key", ".log", ".pfx"}
                            and not (kind == "windows" and name == "_internal/certifi/cacert.pem"))):
                    raise ValueError(f"Excluded file: {name}")
                data = path.read_bytes()
                if SECRET.search(data):
                    raise ValueError(f"Check possible credential or personal path in {name}")
                archive.writestr(name, data)
        with ZipFile(temp) as archive:
            if archive.testzip() is not None:
                raise ValueError("Failed integrity check")
        temp.replace(dest)
        print(dest.name, len(files), "files")
    finally:
        temp.unlink(missing_ok=True)


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    names = subprocess.check_output(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=ROOT)
    source = {name: ROOT / name for name in names.decode().split("\0") if name and (ROOT / name).is_file()}
    for name in ["LICENSE", "TEAMS-CANTONESE.md", "desktop/TeamsVoice.spec", "desktop/custom_models.py",
                 "extension/models.ts", "src/providers/bailian/custom.ts", "scripts/package_teams.py"]:
        if name not in source:
            raise ValueError(f"Missing {name}")
    package("source", source)
    for kind, folder, entry in [("chrome", "extension/dist", "models.js"),
                                ("windows", "desktop/dist/models/TeamsVoice", "TeamsVoice.exe")]:
        base = ROOT / folder
        if not (base / entry).is_file():
            raise ValueError(f"Build {kind} first")
        files = {p.relative_to(base).as_posix(): p for p in base.rglob("*") if p.is_file()}
        files.update({name: source[name] for name in ["LICENSE", "TEAMS-CANTONESE.md"]})
        package(kind, files)

