"""Tests for the shared knowledge base integration (alfred-knowledge/)."""
import pytest
from pathlib import Path
from zellandine.alfred_knowledge import AlfredKnowledgeWriter
from zellandine.consolidate import KnowledgeAtom


@pytest.fixture
def knowledge_root(tmp_path):
    """Use a temporary directory for test artifacts."""
    root = tmp_path / "alfred-knowledge"
    root.mkdir()
    return root


@pytest.fixture
def writer(knowledge_root, monkeypatch):
    """AlfredKnowledgeWriter pointing to temp directory."""
    monkeypatch.setenv("ALFRED_KNOWLEDGE_ROOT", str(knowledge_root))
    return AlfredKnowledgeWriter(knowledge_root=knowledge_root)


def test_write_single_atom(writer):
    """Test writing a single atom to the shared knowledge base."""
    atom = KnowledgeAtom(
        id="test-atom-2026-07-09",
        content="This is a test atom content.",
        evidence="Observed in test sessions.",
        pattern="Neutral observation pattern.",
        connections=["concept-a", "concept-b"],
        confidence=0.85,
        observed_count=3,
        source_sessions=["session-1", "session-2"],
        tags=["test", "demo"],
        status="pending_validation"
    )

    result = writer.write([atom])
    # Verify atoms were written
    assert len(result["atoms_written"]) == 1
    assert len(result["candidates_written"]) == 0  # Not a struggle pattern

    # Verify the atom markdown file was written
    atom_file = writer.atoms_dir / "test-atom-2026-07-09.md"
    assert atom_file.exists()

    # Verify frontmatter
    content = atom_file.read_text()
    assert "---" in content  # YAML frontmatter
    assert "id: test-atom-2026-07-09" in content
    assert "status: pending_validation" in content
    assert "confidence: 0.85" in content
    assert "observed_count: 3" in content


def test_write_candidate_from_struggle_pattern(writer):
    """Test that atoms with struggle patterns generate lesson candidates."""
    # Atom with struggle keywords should generate a candidate
    atom = KnowledgeAtom(
        id="struggle-atom-2026-07-09",
        content="User made mistakes with this concept.",
        evidence="User got confused 3 times in 8 days.",
        pattern="User struggled with concept and showed emerging understanding.",
        connections=[],
        confidence=0.8,
        observed_count=3,
        source_sessions=["session-1"],
        tags=["rag", "grounding"],
        status="pending_validation"
    )

    result = writer.write([atom])
    # Verify atoms were written
    assert len(result["atoms_written"]) == 1
    assert len(result["candidates_written"]) == 1  # Struggle pattern detected

    # Verify candidate was written
    candidate_file = writer.candidates_dir / "candidate-struggle-atom-2026-07-09.yaml"
    assert candidate_file.exists()

    # Verify YAML structure
    import yaml
    candidate = yaml.safe_load(candidate_file.read_text())
    assert candidate["id"] == "candidate-struggle-atom-2026-07-09"
    assert candidate["type"] == "lesson_candidate"
    assert candidate["status"] == "pending"
    assert "lesson" in candidate
    assert "evidence" in candidate


def test_no_candidate_without_struggle(writer):
    """Test that atoms without struggle patterns don't generate candidates."""
    # Atom with neutral pattern (no struggle keywords)
    atom = KnowledgeAtom(
        id="neutral-atom-2026-07-09",
        content="User learned this successfully.",
        evidence="User explained correctly on first try.",
        pattern="User demonstrated mastery with confidence.",
        connections=[],
        confidence=0.9,
        observed_count=1,
        source_sessions=["session-1"],
        tags=["success"],
        status="pending_validation"
    )

    result = writer.write([atom])

    assert len(result["atoms_written"]) == 1
    assert len(result["candidates_written"]) == 0  # No struggle pattern


def test_multiple_atoms(writer):
    """Test writing multiple atoms in one batch."""
    atoms = [
        KnowledgeAtom(
            id="atom-1-2026-07-09",
            content="First atom",
            evidence="Evidence 1",
            pattern="Pattern 1",
            confidence=0.8,
            observed_count=2,
            source_sessions=["s1"],
            tags=["a"],
        ),
        KnowledgeAtom(
            id="atom-2-2026-07-09",
            content="Second atom",
            evidence="Evidence 2",
            pattern="Pattern 2",
            confidence=0.75,
            observed_count=1,
            source_sessions=["s2"],
            tags=["b"],
        ),
    ]

    result = writer.write(atoms)
    # Verify atoms were written
    assert len(result["atoms_written"]) == 2  # both atoms should be written
    assert len(result["candidates_written"]) == 0  # No struggle patterns


def test_directory_structure_created(tmp_path, monkeypatch):
    """Test that the knowledge directory structure is created automatically."""
    # Point to a non-existent directory
    knowledge_root = tmp_path / "new-knowledge-base"
    assert not knowledge_root.exists()

    monkeypatch.setenv("ALFRED_KNOWLEDGE_ROOT", str(knowledge_root))
    writer = AlfredKnowledgeWriter(knowledge_root=knowledge_root)

    # Verify directories were created
    assert writer.atoms_dir.exists()
    assert writer.candidates_dir.exists()
    assert writer.validated_dir.exists()
    assert writer.freshness_dir.exists()
