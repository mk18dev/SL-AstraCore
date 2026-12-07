from __future__ import annotations

import re
from pathlib import Path

from astra.ir.models import (
    FileRole,
    IRFileNode,
    IRFileParseResult,
    IRVaultConceptNode,
    NodeType,
    VaultConceptKind,
)

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+)$", re.MULTILINE)
# [[target]] or [[target|label]]; the label is not part of the link target.
_WIKILINK_RE = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")

# A wiki link that names a file is a code link; anything else names a concept.
_CODE_SUFFIXES = (
    ".py",
    ".pyi",
    ".js",
    ".jsx",
    ".ts",
    ".tsx",
    ".mjs",
    ".cjs",
    ".go",
    ".rs",
    ".java",
    ".cs",
    ".c",
    ".h",
    ".cpp",
    ".cc",
    ".hpp",
    ".rb",
    ".php",
    ".md",
    ".markdown",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
)


def _dedupe(values: list[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    ordered: list[str] = []
    for value in values:
        if value and value not in seen:
            seen.add(value)
            ordered.append(value)
    return tuple(ordered)


class MarkdownParserAdapter:
    language = "markdown"
    file_extensions = (".md", ".markdown")

    def can_parse(self, file_path: str) -> bool:
        return any(file_path.endswith(ext) for ext in self.file_extensions)

    def syntax_error(self, _file_path: str, _content: str) -> str | None:
        return None

    def parse(self, file_path: str, content: str) -> IRFileParseResult:
        vault_concepts = []
        errors: list[str] = []

        try:
            headings = list(_HEADING_RE.finditer(content))
            for index, match in enumerate(headings):
                heading = match.group(2).strip()
                # A concept owns the text between its heading and the next one,
                # so a [[link]] belongs to the section it was written in.
                section_end = headings[index + 1].start() if index + 1 < len(headings) else len(content)
                section = content[match.end() : section_end]

                code_links: list[str] = []
                concept_links: list[str] = []
                for raw_target in _WIKILINK_RE.findall(section):
                    target = raw_target.strip()
                    if target.lower().endswith(_CODE_SUFFIXES):
                        code_links.append(target)
                    else:
                        concept_links.append(target)

                vault_concepts.append(
                    IRVaultConceptNode(
                        id=f"vault:{file_path}:{heading}",
                        type=NodeType.VAULT_CONCEPT,
                        name=heading,
                        source="md-parser",
                        concept_type=VaultConceptKind.NOTE,
                        file_path=file_path,
                        linked_code_paths=_dedupe(code_links),
                        related_concepts=_dedupe(concept_links),
                        confidence=0.7,
                        # A concept that links to more places carries more
                        # evidence, so its edges weigh a little more.
                        strength=min(1.0, 0.3 + 0.1 * len(code_links + concept_links)),
                    )
                )
        except Exception as e:
            errors.append(str(e))

        file_node = IRFileNode(
            id=f"file:{file_path}",
            type=NodeType.FILE,
            name=Path(file_path).name,
            source="md-parser",
            file_path=file_path,
            language="markdown",
            role=FileRole.UNKNOWN,
            line_count=content.count("\n") + 1,
            byte_size=len(content.encode("utf-8")),
            is_vault=True,
            confidence=0.8,
        )

        return IRFileParseResult(
            file_path=file_path,
            language="markdown",
            file_node=file_node,
            vault_concepts=tuple(vault_concepts),
            parse_errors=tuple(errors),
            confidence=0.8,
        )
