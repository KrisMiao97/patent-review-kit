"""Build a two-level WorkBuddy import ZIP with its runtime resources."""

import argparse
import json
from pathlib import Path, PurePosixPath
from posixpath import normpath
import re
from urllib.parse import unquote, urlsplit
from zipfile import ZIP_DEFLATED, ZipFile


SKILL = Path(__file__).resolve().parents[1] / "patent-draft-review"
DOCUMENT_LINK = re.compile(r"\[[^\]\n]+\]\(([^)\n]+)\)")
COMMAND_PATH = re.compile(r"\b(?:python3?|node)(?:[ \t]+-[^ \t\n`]+)*[ \t]+"
                          r"((?:scripts|tests|evals)/[\w./-]+\.(?:cjs|py))\b")
PACKAGE_DIRS = ("assets", "examples", "references", "scripts")
PACKAGE_FILES = ("SKILL.md", "DESIGN.md", "tests/browser_review.cjs")
EXAMPLE_PATHS = {
    "examples/seedling-box/draft.md": "examples/seedling-box-draft.md",
    "examples/seedling-box/figure-1.png": "examples/figure-1.png",
    "examples/seedling-box/review.json": "examples/seedling-box-review.json",
}


# Keep the names, introductions, and author used in the previous WorkBuddy release.
WORKBUDDY_FIELDS = {
    "display_name": "专利审稿",
    "display_name_en": "Patent Draft Review",
    "description_zh": "审核专利稿件和公开文本。核对技术问题、权项方案和效果依据，提示关键缺口，交付可筛选的离线报告。",
    "description_en": (
        "Review patent drafts and published texts. Trace technical problems, "
        "claim features, and supported effects in a filterable offline report."
    ),
    "author": "KrisMiao97",
}
FRONTMATTER = re.compile(r"\A---(?P<newline>\r?\n)(?P<fields>.*?)^---(?=\r?$)", re.M | re.S)
TOP_LEVEL_FIELD = re.compile(r"^([a-zA-Z_][\w-]*):[ \t]*([^\r\n]*)", re.M)
METADATA_BLOCK = re.compile(r"^metadata:[ \t]*\r?\n(?:[ \t]+[^\r\n]*\r?\n)+", re.M)
VERSION_FIELD = re.compile(r"^  version:[ \t]*([^\r\n]*)", re.M)


def workbuddy_skill(source):
    """Translate the repository's metadata block while preserving its Markdown body."""
    text = source.decode("utf-8-sig")
    header = FRONTMATTER.match(text)
    if header is None:
        raise ValueError("SKILL.md 缺少闭合的 YAML frontmatter")
    fields = header["fields"]
    entries = TOP_LEVEL_FIELD.findall(fields)
    root_keys = dict(entries)
    if len(entries) != len(root_keys):
        raise ValueError("SKILL.md frontmatter 包含重复的顶层字段")
    conflicting = root_keys.keys() & (WORKBUDDY_FIELDS.keys() | {"version"})
    if conflicting:
        raise ValueError(f"SKILL.md 包含由 WorkBuddy 打包器生成的字段：{', '.join(sorted(conflicting))}")
    if not all(root_keys.get(key, "").strip(" \t\"'") for key in ("name", "description")):
        raise ValueError("SKILL.md frontmatter 缺少 name 或 description")
    if root_keys.keys() - {"name", "description", "metadata"}:
        raise ValueError("SKILL.md 包含未映射到 WorkBuddy 的顶层字段")

    block = METADATA_BLOCK.search(fields)
    versions = VERSION_FIELD.findall(block.group() if block else "")
    version = re.fullmatch(r'"([0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?)"',
                           versions[0].strip()) if len(versions) == 1 else None
    if version is None:
        raise ValueError('SKILL.md 必须在 metadata 中提供唯一有效的版本号，例如 version: "0.6.6"')

    exported = {**WORKBUDDY_FIELDS, "version": version[1]}
    newline = header["newline"]
    additions = "".join(f"{key}: {json.dumps(value, ensure_ascii=False)}{newline}"
                        for key, value in exported.items())
    start = header.start("fields")
    return (text[:start + block.start()] + additions + text[start + block.end():]).encode("utf-8")


def collect_files():
    sources = [PurePosixPath(file) for file in PACKAGE_FILES]
    for directory in PACKAGE_DIRS:
        for source in (SKILL / directory).rglob("*"):
            relative = PurePosixPath(source.relative_to(SKILL).as_posix())
            if source.is_file() and not any(part.startswith((".", "__pycache__")) for part in relative.parts):
                sources.append(relative)

    files = {}
    used_names = set()
    for source in sorted(sources):
        source_name = source.as_posix()
        name = EXAMPLE_PATHS.get(source_name, source_name)
        parts = name.split("/")
        if len(parts) > 2 or any(part in {"", ".", ".."} or ":" in part or "\\" in part for part in parts):
            raise ValueError(f"WorkBuddy 包路径只支持根目录文件或一层子目录内的文件：{name}")
        folded = name.casefold()
        if folded in used_names:
            raise ValueError(f"WorkBuddy 包内有重复路径：{name}")
        if not (SKILL / source).is_file():
            raise ValueError(f"WorkBuddy 包源文件不存在：{source_name}")
        used_names.add(folded)
        files[PurePosixPath(name)] = source
    return files


def validate_references(files):
    available = set(files)
    available.update(parent for file in files for parent in file.parents)
    paths = {file.as_posix() for file in available}
    problems = []
    for file, source in files.items():
        if file.suffix != ".md":
            continue
        text = (SKILL / source).read_text(encoding="utf-8")
        for path in DOCUMENT_LINK.findall(text):
            link = urlsplit(path)
            if not link.scheme and not link.netloc and link.path:
                target = normpath((file.parent / unquote(link.path)).as_posix())
                if target not in paths:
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
        files = collect_files()
        validate_references(files)
        skill_document = workbuddy_skill((SKILL / "SKILL.md").read_bytes())
        with ZipFile(args.output, "x", ZIP_DEFLATED) as bundle:
            for file, source in sorted(files.items()):
                if file.as_posix() == "SKILL.md":
                    bundle.writestr("SKILL.md", skill_document)
                else:
                    bundle.write(SKILL / source, file.as_posix())
    except (OSError, ValueError) as error:
        parser.exit(2, f"{error}\n")
    print(f"{args.output} · {len(files)} files")


if __name__ == "__main__":
    main()
