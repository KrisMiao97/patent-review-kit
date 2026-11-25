"""Build a WorkBuddy ZIP with the files referenced by the bundled documentation."""

import argparse
from pathlib import Path, PurePosixPath
import re
from urllib.parse import unquote, urlsplit
from zipfile import ZIP_DEFLATED, ZipFile


SKILL = Path(__file__).resolve().parents[1] / "patent-draft-review"
DOCUMENT_LINK = re.compile(r"\[[^\]\n]+\]\(([^)\n]+)\)")
COMMAND_PATH = re.compile(r"\b(?:python3?|node)(?:[ \t]+-[^ \t\n`]+)*[ \t]+"
                          r"((?:scripts|tests|evals)/[\w./-]+\.(?:cjs|py))\b")
PACKAGE_DIRS = ("assets", "evals", "examples", "references", "scripts", "tests")


def validate_references(files):
    available = set(files)
    available.update(parent for file in files for parent in file.parents)
    paths = {file.as_posix() for file in available}
    problems = []
    for file in files:
        if file.suffix != ".md":
            continue
        text = (SKILL / file).read_text(encoding="utf-8")
        for path in DOCUMENT_LINK.findall(text):
            link = urlsplit(path)
            if not link.scheme and not link.netloc and link.path:
                target = (SKILL / file.parent / unquote(link.path)).resolve()
                if not target.is_relative_to(SKILL) or target.relative_to(SKILL).as_posix() not in paths:
                    problems.append(f"{file} → {path}")
        for path in COMMAND_PATH.findall(text):
            if PurePosixPath(path) not in available:
                problems.append(f"{file} → {path}")
    if problems:
        raise ValueError("包内引用找不到目标：\n" + "\n".join(problems))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Path to a new WorkBuddy ZIP")
    args = parser.parse_args()
    try:
        files = [PurePosixPath("SKILL.md"), PurePosixPath("DESIGN.md")]
        for directory in PACKAGE_DIRS:
            files.extend(PurePosixPath(path.relative_to(SKILL).as_posix())
                         for path in (SKILL / directory).rglob("*")
                         if path.is_file() and not any(part.startswith((".", "__pycache__"))
                                                       for part in path.relative_to(SKILL).parts))
        validate_references(files)
        with ZipFile(args.output, "x", ZIP_DEFLATED) as bundle:
            for file in sorted(files):
                bundle.write(SKILL / file, file.as_posix())
    except (OSError, ValueError) as error:
        parser.exit(2, f"{error}\n")
    print(f"{args.output} · {len(files)} files")


if __name__ == "__main__":
    main()
