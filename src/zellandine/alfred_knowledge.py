"""Write atoms and lesson candidates to ~/wsp/alfred-knowledge/.

This module bridges Zellandine's extraction phase with the shared knowledge
base that LERNIN (and other tools) can consume.

Flow:
    consolidate() → list of KnowledgeAtom
    → write_atoms() writes Markdown files to atoms/
    → write_candidates() writes YAML proposals to candidates/

Reverse flow:
    LERNIN writes validated atoms to validated/
    → read_validated_atoms() reads them for REM synthesis context
"""
from __future__ import annotations

import logging
import os
import re
import yaml
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING


if TYPE_CHECKING:
    from .consolidate import KnowledgeAtom

logger = logging.getLogger("zellandine")


# Default knowledge base root
_KNOWLEDGE_ROOT = Path(os.environ.get(
    "ALFRED_KNOWLEDGE_ROOT",
    os.path.expanduser("~/wsp/alfred-knowledge"),
))


@dataclass(frozen=True)
class ValidatedAtom:
    """A validated atom read from the shared knowledge base."""

    id: str
    topic: str
    validated_at: str
    validated_by_lesson: str
    content: str


@dataclass
class AlfredKnowledgeWriter:
    """Writes extracted atoms to the shared knowledge base."""

    knowledge_root: Path = _KNOWLEDGE_ROOT

    def __post_init__(self) -> None:
        """Ensure directory structure exists."""
        self.atoms_dir.mkdir(parents=True, exist_ok=True)
        self.candidates_dir.mkdir(parents=True, exist_ok=True)
        # freshness/ and validated/ are managed externally (LERNIN writes them)
        (self.knowledge_root / "validated").mkdir(exist_ok=True)
        (self.knowledge_root / "freshness").mkdir(exist_ok=True)

    @property
    def atoms_dir(self) -> Path:
        return self.knowledge_root / "atoms"

    @property
    def candidates_dir(self) -> Path:
        return self.knowledge_root / "candidates"

    @property
    def validated_dir(self) -> Path:
        return self.knowledge_root / "validated"

    @property
    def freshness_dir(self) -> Path:
        return self.knowledge_root / "freshness"

    def write_atoms(self, atoms: list[KnowledgeAtom]) -> list[Path]:
        """Write atoms to atoms/ as Markdown files with YAML frontmatter."""
        written = []
        for atom in atoms:
            path = self.atoms_dir / (_safe_filename(atom.id) + ".md")
            content = _render_atom_md(atom)
            path.write_text(content, encoding="utf-8")
            written.append(path)
            logger.info("Wrote atom: %s", path.name)
        return written

    def write_candidates(self, atoms: list[KnowledgeAtom]) -> list[Path]:
        """Detect struggle patterns and write lesson candidates to candidates/."""
        written = []
        for atom in atoms:
            if self._should_propose_lesson(atom):
                path = self.candidates_dir / f"candidate-{_safe_filename(atom.id)}.yaml"
                content = _render_candidate_yaml(atom)
                path.write_text(content, encoding="utf-8")
                written.append(path)
                logger.info("Wrote lesson candidate: %s", path.name)
        return written

    def write(self, atoms: list[KnowledgeAtom]) -> dict[str, list[Path]]:
        """Write both atoms and derived candidates. Returns write results."""
        atom_paths = self.write_atoms(atoms)
        candidate_paths = self.write_candidates(atoms)
        return {"atoms_written": atom_paths, "candidates_written": candidate_paths}

    def _should_propose_lesson(self, atom: KnowledgeAtom) -> bool:
        """Should this atom generate a lesson candidate for LERNIN?"""
        # High-confidence single observations of struggle are worth proposing
        if atom.observed_count >= 1 and atom.confidence >= 0.7:
            text_lower = (atom.pattern + " " + atom.evidence).lower()
            struggle_keywords = (
                "struggl", "mistak", "wron", "confus", "gav",
                "incorrect", "partial", "error", "misunderstand",
                "partial master", "emerging", "partial understanding",
            )
            if any(kw in text_lower for kw in struggle_keywords):
                return True
            # Also propose if it's explicitly a threshold concept
            if "threshold concept" in text_lower:
                return True
        return False


def _safe_filename(atom_id: str) -> str:
    """Make atom_id filesystem-safe."""
    return re.sub(r"[^a-zA-Z0-9._-]", "-", atom_id)


def _render_atom_md(atom: KnowledgeAtom) -> str:
    """Render an atom as Markdown with YAML frontmatter."""
    tz = timezone.utc
    now = datetime.now(tz).strftime("%Y-%m-%dT%H:%M:%S+00:00")

    frontmatter = {
        "id": atom.id,
        "type": "knowledge_atom",
        "status": atom.status,
        "source_sessions": atom.source_sessions,
        "created_at": now,
        "observed_count": atom.observed_count,
        "confidence": atom.confidence,
        "tags": atom.tags,
        "provenance": atom.source_sessions[0] if atom.source_sessions else "",
    }
    if atom.connections:
        frontmatter["connections"] = atom.connections

    yaml_str = yaml.dump(frontmatter, default_flow_style=False, allow_unicode=True, sort_keys=False)

    lines = [
        "---",
        yaml_str.rstrip(),
        "---",
        "",
        f"# {atom.id}",
        "",
        "## The Atom",
        "",
        atom.content,
        "",
    ]

    if atom.evidence:
        lines.extend(["## Evidence", "", atom.evidence, ""])

    if atom.pattern:
        lines.extend(["## Pattern", "", atom.pattern, ""])

    if atom.connections:
        lines.extend([
            "## Connections",
            "",
            *["- " + c for c in atom.connections],
            "",
        ])

    return "\n".join(lines)


def _render_candidate_yaml(atom: KnowledgeAtom) -> str:
    """Render an atom as a lesson candidate YAML file."""
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")

    # Derive a teaching approach from the pattern
    teaching_approach = _derive_teaching_approach(atom)

    candidate = {
        "id": f"candidate-{atom.id}",
        "type": "lesson_candidate",
        "status": "pending",
        "source": "zellandine_observation",
        "created_at": now,
        "priority": "high" if atom.confidence >= 0.85 else (
            "medium" if atom.confidence >= 0.7 else "low"
        ),
        "lesson": {
            "suggested_title": _derive_lesson_title(atom),
            "curriculum_tags": atom.tags,
            "estimated_difficulty": _derive_difficulty(atom),
            "teaching_approach": teaching_approach,
        },
        "evidence": {
            "source_session_ids": atom.source_sessions,
            "frequency": atom.observed_count,
            "narrative": atom.pattern + "\n\n" + atom.evidence if atom.evidence else atom.pattern,
        },
        "recommended_action": {
            "propose_lesson": True,
            "success_criteria": "User scores ≥0.8 AND can articulate the concept without prompting",
            "format": "quiz + explanation task",
        },
    }

    if atom.connections:
        candidate["suggested_prerequisites"] = atom.connections[:3]

    return yaml.dump(candidate, default_flow_style=False, allow_unicode=True, sort_keys=False)


def _derive_lesson_title(atom: KnowledgeAtom) -> str:
    """Generate a lesson title from the atom."""
    title = atom.id.replace("-", " ").replace("_", " ").title()
    # Capitalize properly
    words = title.split()
    return " ".join(w if len(w) > 3 or w == words[0] else w.lower() for w in words)


def _derive_difficulty(atom: KnowledgeAtom) -> str:
    """Estimate difficulty from confidence and observed_count."""
    if atom.confidence >= 0.85 and atom.observed_count >= 3:
        return "medium"  # User has struggled multiple times but is close
    elif atom.confidence >= 0.7:
        return "medium"
    else:
        return "easy"  # Low confidence = early stage, likely simple


def _derive_teaching_approach(atom: KnowledgeAtom) -> str:
    """Generate a teaching approach recommendation."""
    parts = []

    if atom.tags:
        parts.append(f"Focused on: {', '.join(atom.tags)}.")

    if "struggl" in (atom.pattern + " " + atom.evidence).lower():
        parts.append(
            "User has struggled with this concept. Use ELI25 explanation "
            "(explain in 25 words or less), then ask user to explain it back."
        )
    else:
        parts.append(
            "User has encountered this concept. Use pattern-first thinking: "
            "define 'what' before 'how'."
        )

    return " ".join(parts)


def read_validated_atoms_context() -> str:
    """
    Read validated atoms from validated/ directory and format as context
    for Zellandine's REM synthesis.

    Returns a formatted text block listing validated knowledge.
    Returns empty string if no validated atoms exist.
    """
    validated_dir = _KNOWLEDGE_ROOT / "validated"

    if not validated_dir.exists():
        return ""

    validated_entries = []
    for atom_file in validated_dir.glob("*.md"):
        try:
            with open(atom_file, encoding="utf-8") as f:
                content = f.read()

            # Parse YAML frontmatter
            if not content.startswith("---"):
                continue

            parts = content.split("---", 2)
            if len(parts) < 3:
                continue

            import yaml
            frontmatter, body = yaml.safe_load(parts[1]), parts[2].strip()

            # Extract key fields
            atom_id = frontmatter.get("id", atom_file.stem)
            topic = atom_id.replace("-", " ").title()
            validated_at = frontmatter.get("validated_at", "")
            validated_by = frontmatter.get("validated_by_lesson", "")
            evidence = frontmatter.get("validation_evidence", "")

            # Extract first paragraph of body as summary
            summary_line = ""
            for line in body.split("\n\n"):
                line = line.strip()
                if line and not line.startswith("#"):
                    summary_line = line
                    break

            entry = f"- **{topic}** (validated {validated_at[:10] if validated_at else 'unknown'} by {validated_by or 'lesson'})"
            if summary_line:
                entry += f" — {summary_line[:200]}"
            if evidence:
                entry += f" (evidence: {evidence[:100]})"

            validated_entries.append(entry)

        except Exception:
            # Skip malformed validated atoms
            continue

    if not validated_entries:
        return ""

    return "\n".join(validated_entries)
