"""Build the release folder + zip from the committed source (Windows, build venv's Python).

    E:\\projects\\cherrytale-auto-build\\venv\\Scripts\\python.exe packaging\\build.py

Steps: the repository must be clean -> ``git archive HEAD`` into a fresh work folder (so what is
built is exactly a commit) -> PyInstaller (one folder, windowed) -> add configs, licenses and the
user guide next to the exe -> zip into the output folder and print its size and SHA-256.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata as md
import json
import platform
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime
from pathlib import Path

APP_NAME = "樱境物语自动化"
REPO_URL = "https://github.com/zh667/cherrytale-auto"
BUILD_TOOLS = {"pyinstaller", "pyinstaller-hooks-contrib", "altgraph", "pefile", "pywin32-ctypes", "pip", "setuptools", "packaging", "wheel"}
LICENSE_NAMES = ("LICENSE", "LICENCE", "COPYING", "NOTICE", "AUTHORS")
# Bundled by the hooks but never used here; the selftest (OCR + capture + window) runs without them.
UNUSED = (
    "_internal/cv2/opencv_videoio_ffmpeg*.dll",  # video decoding (31 MB)
    "_internal/PySide6/opengl32sw.dll",  # software OpenGL; the UI does not use OpenGL (21 MB)
    "_internal/PIL/_avif*.pyd",  # AVIF images (8 MB)
)


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True, encoding="utf-8").stdout.strip()


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def folder_size(p: Path) -> int:
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())


def collect_licenses(dest: Path) -> list[dict[str, str]]:
    """Copy the license files of every runtime package in this environment into ``dest``."""
    rows: list[dict[str, str]] = []
    for dist in sorted(md.distributions(), key=lambda d: d.metadata["Name"].lower()):
        name = dist.metadata["Name"]
        if name.lower() in BUILD_TOOLS:
            continue
        lic = dist.metadata.get("License-Expression") or dist.metadata.get("License") or ""
        lic = lic.splitlines()[0][:80] if lic else ""
        if not lic:
            lic = "; ".join(c.split("::")[-1].strip() for c in dist.metadata.get_all("Classifier") or [] if c.startswith("License ::"))
        copied = 0
        for f in dist.files or []:
            if any(f.name.upper().startswith(n) for n in LICENSE_NAMES):
                src = Path(dist.locate_file(f))
                if src.is_file():
                    target = dest / f"{name}-{dist.version}" / f.name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, target)
                    copied += 1
        extra = Path(__file__).resolve().parent / "licenses-extra" / name
        if not copied and extra.is_dir():  # the wheel ships no license text: use the copy kept in the repo
            target = dest / f"{name}-{dist.version}"
            shutil.copytree(extra, target)
            copied = len(list(target.iterdir()))
        if not copied:
            print(f"WARNING: no license text for {name} {dist.version} ({lic})")
        rows.append({"name": name, "version": dist.version, "license": lic or "?", "files": str(copied)})
    lines = ["本程序用到的第三方组件及其许可证（每个组件的许可证原文在同名文件夹里）", ""]
    lines += [f"{r['name']} {r['version']}  —  {r['license']}" for r in rows]
    lines += ["", "Qt（PySide6）以 LGPLv3 提供，以动态库形式随附在 _internal 文件夹中，可以替换。"]
    (dest / "README.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=str(Path(__file__).resolve().parents[1]))
    ap.add_argument("--build-root", default=r"E:\projects\cherrytale-auto-build")
    ap.add_argument("--out", default=rf"E:\projects\output\{APP_NAME}")
    ap.add_argument("--allow-dirty", action="store_true", help="only for trying the script itself")
    args = ap.parse_args()
    repo, root, out = Path(args.repo), Path(args.build_root), Path(args.out)

    if git(repo, "status", "--porcelain") and not args.allow_dirty:
        print("refusing: the repository has uncommitted changes (the build must be a commit)")
        return 2
    commit = git(repo, "rev-parse", "HEAD")
    short = commit[:7]
    work = root / "work" / short
    if work.exists():
        shutil.rmtree(work)
    (work / "src").mkdir(parents=True)
    archive = work / "source.zip"
    git(repo, "archive", "--format=zip", "-o", str(archive), "HEAD")
    with zipfile.ZipFile(archive) as zf:
        zf.extractall(work / "src")
    src = work / "src"
    sys.path.insert(0, str(src / "src"))
    from cherrytale_auto import __version__ as version  # the version of the commit being built

    cmd = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed",
        "--name", APP_NAME,
        "--distpath", str(work / "dist"), "--workpath", str(work / "pyi"), "--specpath", str(work),
        "--paths", str(src / "src"),
        "--collect-data", "rapidocr_onnxruntime",
        "--exclude-module", "tkinter",
        str(src / "packaging" / "launcher.py"),
    ]
    print("PyInstaller:", " ".join(cmd), flush=True)
    log = work / "pyinstaller.log"
    with log.open("w", encoding="utf-8") as fh:
        rc = subprocess.run(cmd, cwd=work, stdout=fh, stderr=subprocess.STDOUT).returncode
    if rc != 0:
        print(f"PyInstaller failed ({rc}); see {log}")
        return rc

    app = work / "dist" / APP_NAME
    for pattern in UNUSED:
        for f in app.glob(pattern):
            print(f"removing unused {f.relative_to(app)} ({f.stat().st_size / 1e6:.1f} MB)")
            f.unlink()
    cfg = app / "configs"
    cfg.mkdir()
    for f in (src / "configs").glob("*.json"):
        if not f.name.endswith(".local.json"):
            shutil.copy2(f, cfg / f.name)
    shutil.copy2(src / "LICENSE", app / "LICENSE.txt")
    rows = collect_licenses(app / "licenses")
    guide = (src / "packaging" / "使用说明.txt").read_text(encoding="utf-8")
    guide = guide.replace("{VERSION}", version).replace("{SOURCE}", f"{REPO_URL}/tree/{commit}")
    (app / "使用说明.txt").write_text(guide, encoding="utf-8-sig")  # BOM: Notepad on old Windows opens it as UTF-8

    exe = app / f"{APP_NAME}.exe"
    info = {
        "app": APP_NAME, "version": version, "commit": commit, "built_at": datetime.now().isoformat(timespec="seconds"),
        "python": platform.python_version(), "pyinstaller": md.version("pyinstaller"),
        "exe_sha256": sha256(exe), "folder_bytes": folder_size(app),
        "packages": {r["name"]: r["version"] for r in rows},
    }
    (app / "BUILD_INFO.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")

    out.mkdir(parents=True, exist_ok=True)
    zpath = out / f"{APP_NAME}_{version}_{short}.zip"
    if zpath.exists():
        print(f"refusing: {zpath} already exists (same commit built before)")
        return 3
    top = f"{APP_NAME}_{version}"
    with zipfile.ZipFile(zpath, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for f in sorted(app.rglob("*")):
            if f.is_file():
                zf.write(f, f"{top}/{f.relative_to(app).as_posix()}")
    result = {**info, "zip": str(zpath), "zip_bytes": zpath.stat().st_size, "zip_sha256": sha256(zpath), "folder": str(app)}
    (work / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "packages"}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
