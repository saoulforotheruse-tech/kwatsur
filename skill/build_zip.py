"""Construit le zip Agensi : un dossier racine nommé comme la skill, fichiers texte uniquement.

Usage : python skill/build_zip.py   →  skill/dist/kwatsur-housing-match.zip
"""

import zipfile
from pathlib import Path

SKILL_NAME = "kwatsur-housing-match"
ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / SKILL_NAME
OUTPUT = ROOT / "dist" / f"{SKILL_NAME}.zip"
TEXT_SUFFIXES = {".md", ".py", ".json"}
EXCLUDED_NAMES = {".DS_Store", "Thumbs.db"}


def skill_files() -> list[Path]:
    files = []
    for path in sorted(SOURCE.rglob("*")):
        if path.is_dir() or path.is_symlink() or "__pycache__" in path.parts:
            continue
        if path.name in EXCLUDED_NAMES:
            continue
        if path.suffix not in TEXT_SUFFIXES:
            raise SystemExit(f"Fichier non texte refusé par Agensi : {path}")
        files.append(path)
    return files


def main() -> None:
    OUTPUT.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(OUTPUT, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in skill_files():
            # Fins de ligne Unix pour tous les systèmes des acheteurs.
            text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
            archive.writestr(f"{SKILL_NAME}/{path.relative_to(SOURCE).as_posix()}", text)
    print(OUTPUT)


if __name__ == "__main__":
    main()
