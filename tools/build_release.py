"""Gera o executável e o pacote ZIP de distribuição do Fakturama RPA.

Uso:
    uv run python tools/build_release.py --version 1.0.0
    uv run python tools/build_release.py --version 1.0.0 --skip-build
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "packaging" / "Fakturama-RPA.spec"
EXE = ROOT / "dist" / "Fakturama-RPA.exe"
PACKAGE_NAME = "Fakturama-RPA"


def build_executable() -> None:
    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        str(SPEC),
        "--clean",
        "--noconfirm",
        "--distpath",
        str(ROOT / "dist"),
        "--workpath",
        str(ROOT / "build" / "pyinstaller"),
    ]
    subprocess.run(command, cwd=ROOT, check=True)
    if not EXE.exists():
        raise FileNotFoundError(f"executável não gerado: {EXE}")


def assemble(version: str) -> Path:
    if not EXE.exists():
        raise FileNotFoundError(
            f"executável não encontrado: {EXE} (rode sem --skip-build)"
        )
    staging = ROOT / "dist" / f"{PACKAGE_NAME}-v{version}-windows-x64"
    if staging.exists():
        shutil.rmtree(staging)
    package = staging / PACKAGE_NAME
    package.mkdir(parents=True)

    shutil.copy2(EXE, package / "Fakturama-RPA.exe")
    shutil.copy2(ROOT / "config.toml", package / "config.toml")
    shutil.copy2(ROOT / "Produtos.xlsx", package / "Produtos.xlsx")
    shutil.copytree(
        ROOT / "Imagens Produtos",
        package / "Imagens Produtos",
        ignore=shutil.ignore_patterns("Thumbs.db", "desktop.ini"),
    )
    shutil.copy2(
        ROOT / "packaging" / "LEIA-ME.txt", package / "LEIA-ME.txt"
    )
    return package


def zip_package(package: Path, version: str) -> tuple[Path, Path]:
    zip_path = (
        package.parent.parent
        / f"{PACKAGE_NAME}-v{version}-windows-x64.zip"
    )
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(package.rglob("*")):
            if not path.is_file():
                continue
            arcname = Path(PACKAGE_NAME) / path.relative_to(package)
            zf.write(path, arcname.as_posix())

    digest = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    checksum_path = zip_path.with_name(zip_path.name + ".sha256")
    checksum_path.write_text(
        f"{digest}  {zip_path.name}\n", encoding="utf-8"
    )
    return zip_path, checksum_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True, help="ex.: 1.0.0")
    parser.add_argument(
        "--skip-build",
        action="store_true",
        help="reaproveita dist/Fakturama-RPA.exe existente",
    )
    args = parser.parse_args()

    if not args.skip_build:
        build_executable()
    package = assemble(args.version)
    zip_path, checksum_path = zip_package(package, args.version)
    shutil.rmtree(package.parent)

    digest = checksum_path.read_text(encoding="utf-8").split()[0]
    print(f"Pacote:   {zip_path} ({zip_path.stat().st_size} bytes)")
    print(f"SHA-256:  {digest}")
    print(f"Checksum: {checksum_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
