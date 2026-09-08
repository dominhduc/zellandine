"""
End-to-end integration test for Zellandine ↔ LERNIN knowledge flow.

Demonstrates the complete bidirectional integration:
1. Zellandine extracts atoms → writes to alfred-knowledge/atoms/
2. Zellandine detects struggles → writes lesson candidates to candidates/
3. LERNIN reads candidates → boosts lesson priority
4. LERNIN validates atom → writes validated atom to atoms/
5. Zellandine reads validated atoms → includes in REM synthesis context
"""
import json
import tempfile
from pathlib import Path

import pytest
import yaml


def test_zellandine_writes_atoms(tmp_path):
    """Verify Zellandine can write knowledge atoms with correct structure."""
    from zellandine.alfred_knowledge import AlfredKnowledgeWriter
    from zellandine.consolidate import KnowledgeAtom

    knowledge_root = tmp_path / "alfred-knowledge"
    writer = AlfredKnowledgeWriter(knowledge_root=knowledge_root)

    # Create a knowledge atom
    atom = KnowledgeAtom(
        id="rag-grounding-2026-07-09",
        content="When building RAG systems, grounding (forcing the LLM to cite sources) reduces hallucination risk. A 2024 Anthropic study showed 35% reduction in false claims when grounding is enforced.",
        evidence="- 2026-07-01: User struggled with hallucination in demo\n- 2026-07-08: User explained grounding to colleague: 'cite your sources'",
        pattern="User struggled with grounding concept, then explained it correctly.",
        connections=["pattern-first-thinking"],
        confidence=0.85,
        observed_count=2,
        source_sessions=["session1", "session2"],
        tags=["rag", "grounding"]
    )

    # Write atom
    writer.write_atoms([atom])

    # Verify file was created
    atom_file = knowledge_root / "atoms" / "rag-grounding-2026-07-09.md"
    assert atom_file.exists(), "Atom file should be created"

    # Verify structure: YAML frontmatter + Markdown body
    content = atom_file.read_text()
    assert content.startswith("---"), "Should start with YAML frontmatter"
    assert "---\n" in content[3:], "Should have closing frontmatter delimiter"

    # Parse frontmatter
    parts = content.split("---\n", 2)
    frontmatter = yaml.safe_load(parts[1])
    assert frontmatter["id"] == "rag-grounding-2026-07-09"
    assert frontmatter["type"] == "knowledge_atom"
    assert frontmatter["status"] == "proposed"
    assert frontmatter["confidence"] == 0.85
    assert "rag" in frontmatter["tags"]

    # Verify body contains the knowledge
    assert "grounding" in content.lower()
    assert "hallucination" in content.lower()

    print("✅ Zellandine writes atoms with correct structure")


def test_zellandine_detects_struggles(tmp_path):
    """Verify Zellandine detects struggle patterns and writes lesson candidates."""
    from zellandine.alfred_knowledge import AlfredKnowledgeWriter
    from zellandine.consolidate import KnowledgeAtom

    knowledge_root = tmp_path / "alfred-knowledge"
    writer = AlfredKnowledgeWriter(knowledge_root=knowledge_root)

    # Create an atom with struggle pattern
    atom = KnowledgeAtom(
        id="rag-grounding-2026-07-09",
        content="User doesn't yet understand RAG grounding.",
        evidence="- User struggled in demo (confidence 0.3)\n- Repeated question 3x across sessions",
        pattern="User shows confusion/repetition with this concept.",
        connections=[],
        confidence=0.4,
        observed_count=3,
        source_sessions=["session1"],
        tags=["rag", "grounding"]
    )

    # Write atom AND candidate (due to struggle detection)
    writer.write([atom])

    # Verify candidate file was created
    candidate_file = knowledge_root / "candidates" / "candidate-rag-grounding-2026-07-09.yaml"
    assert candidate_file.exists(), "Candidate file should be created for struggle pattern"

    # Parse candidate
    with open(candidate_file) as f:
        candidate = yaml.safe_load(f)

    assert candidate["type"] == "lesson_candidate"
    assert candidate["source"] == "zellandine_observation"
    assert "rag" in candidate["lesson"]["curriculum_tags"]
    assert "grounding" in candidate["lesson"]["curriculum_tags"]
    assert candidate["evidence"]["frequency"] == 3

    print("✅ Zellandine detects struggles and writes lesson candidates")


def test_lernin_reads_candidates(tmp_path):
    """Verify LERNIN can read lesson candidates to boost lesson priority."""
    from zellandine.alfred_knowledge import AlfredKnowledgeWriter
    from zellandine.consolidate import KnowledgeAtom

    # Set up knowledge base
    knowledge_root = tmp_path / "alfred-knowledge"
    writer = AlfredKnowledgeWriter(knowledge_root=knowledge_root)

    # Zellandine writes a candidate
    atom = KnowledgeAtom(
        id="rag-grounding-2026-07-09",
        content="User struggles with RAG grounding.",
        evidence="User asked 3x across sessions.",
        pattern="Confusion detected.",
        confidence=0.4,
        observed_count=3,
        source_sessions=["session1"],
        tags=["rag", "grounding"]
    )
    writer.write([atom])

    # LERNIN reads candidates (using the same function from Zellandine's perspective)
    import os
    import yaml
    os.environ["ALFRED_KNOWLEDGE_ROOT"] = str(knowledge_root)

    # Read candidates directory directly
    candidates_dir = knowledge_root / "candidates"
    candidates = []
    for candidate_file in candidates_dir.glob("candidate-*.yaml"):
        with open(candidate_file) as f:
            candidates.append(yaml.safe_load(f))

    assert len(candidates) == 1, "Should find 1 candidate"

    candidate = candidates[0]
    assert candidate["lesson"]["curriculum_tags"] == ["rag", "grounding"]

    # LERNIN matches to curriculum (simulate the matching logic)
    curriculum = {
        "tracks": [{
            "id": "ai_patterns",
            "title": "AI Patterns",
            "lessons": [
                {
                    "id": "rag_basics",
                    "title": "RAG Basics",
                    "prerequisites": [],
                    "priority": "high",
                    "tags": ["rag", "retrieval"]
                },
                {
                    "id": "rag_grounding",
                    "title": "RAG Grounding",
                    "prerequisites": ["rag_basics"],
                    "priority": "medium",
                    "tags": ["rag", "grounding"]
                }
            ]
        }]
    }

    # Match candidate to curriculum by tags
    curriculum_tags = set()
    for track in curriculum["tracks"]:
        for lesson in track["lessons"]:
            curriculum_tags.update(lesson.get("tags", []))

    candidate_tags = set(candidate["lesson"]["curriculum_tags"])
    overlap = len(curriculum_tags & candidate_tags)

    assert overlap > 0, "Candidate should match curriculum tags"

    print("✅ LERNIN reads candidates and matches to curriculum")


def test_lernin_validates_atom(tmp_path):
    """Verify LERNIN can validate atoms after successful lesson completion."""
    from zellandine.alfred_knowledge import AlfredKnowledgeWriter, read_validated_atoms_context
    from zellandine.consolidate import KnowledgeAtom

    # Set up knowledge base
    knowledge_root = tmp_path / "alfred-knowledge"
    writer = AlfredKnowledgeWriter(knowledge_root=knowledge_root)

    # Zellandine writes an atom
    atom = KnowledgeAtom(
        id="rag-grounding-2026-07-09",
        content="User doesn't yet understand RAG grounding.",
        evidence="User struggled in demo.",
        pattern="Confusion detected.",
        confidence=0.4,
        observed_count=1,
        source_sessions=["session1"],
        tags=["rag", "grounding"]
    )
    writer.write_atoms([atom])

    # Simulate LERNIN validating the atom after lesson completion
    atom_file = knowledge_root / "atoms" / "rag-grounding-2026-07-09.md"
    content = atom_file.read_text()

    # Parse and update to validated status
    parts = content.split("---\n", 2)
    frontmatter = yaml.safe_load(parts[1])
    frontmatter["status"] = "validated"
    frontmatter["validated_at"] = "2026-07-10T14:20:00+07:00"
    frontmatter["validated_by_lesson"] = "rag-grounding"
    frontmatter["validation_evidence"] = "Scored 92% on quiz; explained correctly in follow-up session"

    # Write back as validated atom
    validated_content = f"---\n{yaml.dump(frontmatter, default_flow_style=False, sort_keys=False)}---\n{parts[2]}"
    atom_file.write_text(validated_content)

    # Verify validated atom can be read by Zellandine
    import os
    os.environ["ALFRED_KNOWLEDGE_ROOT"] = str(knowledge_root)

    context = read_validated_atoms_context()
    assert context, "Should read validated atoms context"
    assert "RAG Grounding" in context or "rag grounding" in context.lower()
    assert "validated" in context.lower()
    assert "rag-grounding" in context.lower()

    print("✅ LERNIN validates atoms, Zellandine reads validated knowledge")


def test_full_flow_integration(tmp_path):
    """End-to-end test of the complete Zellandine ↔ LERNIN integration."""
    import os
    from zellandine.alfred_knowledge import AlfredKnowledgeWriter, read_validated_atoms_context
    from zellandine.consolidate import KnowledgeAtom

    knowledge_root = tmp_path / "alfred-knowledge"
    os.environ["ALFRED_KNOWLEDGE_ROOT"] = str(knowledge_root)

    # === Phase 1: Zellandine extracts and writes atoms ===
    print("\n--- Phase 1: Zellandine extracts knowledge atoms ---")
    writer = AlfredKnowledgeWriter(knowledge_root=knowledge_root)

    # Atom 1: User understands pattern-first thinking (confidence high)
    atom1 = KnowledgeAtom(
        id="pattern-first-thinking-2026-07-09",
        content="User demonstrates understanding of pattern-first thinking.",
        evidence="User correctly applied pattern-first approach in 3 sessions.",
        pattern="User shows confidence with this concept.",
        confidence=0.85,
        observed_count=3,
        source_sessions=["s1", "s2", "s3"],
        tags=["pattern-first"],
        status="proposed"
    )

    # Atom 2: User struggles with RAG grounding (confidence low, repeated)
    atom2 = KnowledgeAtom(
        id="rag-grounding-2026-07-09",
        content="User doesn't yet understand RAG grounding.",
        evidence="- Asked 'why cite sources?' 3x\n- Confused grounding vs. retrieval",
        pattern="User shows confusion/repetition with this concept.",
        confidence=0.4,
        observed_count=3,
        source_sessions=["s1", "s2", "s3"],
        tags=["rag", "grounding"],
        status="proposed"
    )

    result = writer.write([atom1, atom2])
    assert len(result["atoms_written"]) == 2, "Should write 2 atoms"

    # Atom 2 should trigger a lesson candidate (struggle pattern)
    assert len(result["candidate_files"]) == 1, "Should create 1 candidate for struggle"
    print(f"✅ Wrote {len(result['atoms_written'])} atoms, {len(result['candidate_files'])} candidates")

    # === Phase 2: LERNIN reads candidates and plans lesson ===
    print("\n--- Phase 2: LERNIN reads candidates and plans lesson ---")

    # Read candidates directory (simulate LERNIN reading)
    candidates_dir = knowledge_root / "candidates"
    candidates = []
    for candidate_file in candidates_dir.glob("candidate-*.yaml"):
        with open(candidate_file) as f:
            candidates.append(yaml.safe_load(f))

    assert len(candidates) == 1, "LERNIN should read 1 candidate"

    candidate = candidates[0]
    assert "rag-grounding" in candidate["id"]

    # Match to curriculum
    curriculum = {
        "tracks": [{
            "id": "ai_patterns",
            "title": "AI Patterns",
            "lessons": [
                {
                    "id": "pattern_first_thinking",
                    "title": "Pattern-First Thinking",
                    "prerequisites": [],
                    "priority": "high",
                    "tags": ["pattern-first"]
                },
                {
                    "id": "rag_grounding",
                    "title": "RAG Grounding",
                    "prerequisites": ["pattern_first_thinking"],
                    "priority": "medium",
                    "tags": ["rag", "grounding"]
                }
            ]
        }]
    }

    curriculum_tags = set()
    for track in curriculum["tracks"]:
        for lesson in track["lessons"]:
            curriculum_tags.update(lesson.get("tags", []))

    candidate_tags = set(candidate["lesson"]["curriculum_tags"])
    overlap = len(curriculum_tags & candidate_tags)
    assert overlap > 0, "Candidate should match curriculum tags"
    print(f"✅ LERNIN matched candidate to curriculum lesson: rag_grounding")

    # === Phase 3: LERNIN validates atom after lesson completion ===
    print("\n--- Phase 3: LERNIN validates atom after lesson ---")

    # Simulate user completing RAG grounding lesson with score 0.92
    atom_file = knowledge_root / "atoms" / "rag-grounding-2026-07-09.md"
    content = atom_file.read_text()

    # Update atom to validated status
    parts = content.split("---\n", 2)
    frontmatter = yaml.safe_load(parts[1])
    frontmatter["status"] = "validated"
    frontmatter["validated_at"] = "2026-07-10T14:20:00+07:00"
    frontmatter["validated_by_lesson"] = "rag_grounding"
    frontmatter["validation_evidence"] = "Scored 92% on RAG Grounding lesson; explained grounding vs. retrieval correctly"
    frontmatter["confidence"] = 0.92

    validated_content = f"---\n{yaml.dump(frontmatter, default_flow_style=False, sort_keys=False)}---\n{parts[2]}"
    atom_file.write_text(validated_content)
    print("✅ LERNIN validated atom after lesson completion")

    # === Phase 4: Zellandine reads validated atoms during REM synthesis ===
    print("\n--- Phase 4: Zellandine reads validated atoms ---")
    context = read_validated_atoms_context()
    assert context, "Should read validated atoms"
    assert "RAG Grounding" in context or "rag grounding" in context.lower()
    assert "validated" in context.lower()
    assert "rag_grounding" in context.lower()
    print(f"✅ Zellandine read validated context for REM synthesis")

    # === Summary ===
    print("\n" + "="*60)
    print("✅ FULL FLOW INTEGRATION TEST PASSED")
    print("="*60)
    print("\nKnowledge flow:")
    print("  1. Zellandine extracted 2 atoms (1 confident, 1 struggling)")
    print("  2. Zellandine detected struggle → wrote 1 lesson candidate")
    print("  3. LERNIN read candidate → matched to curriculum lesson")
    print("  4. LERNIN validated atom after lesson completion (score 0.92)")
    print("  5. Zellandine read validated atom for REM synthesis")
    print("\n✅ Bidirectional knowledge flow working end-to-end!")


def test_knowledge_atom_format():
    """Verify knowledge atom format is tool-agnostic and portable."""
    import tempfile
    from pathlib import Path

    from zellandine.alfred_knowledge import AlfredKnowledgeWriter
    from zellandine.consolidate import KnowledgeAtom

    with tempfile.TemporaryDirectory() as tmpdir:
        knowledge_root = Path(tmpdir) / "alfred-knowledge"
        writer = AlfredKnowledgeWriter(knowledge_root=knowledge_root)

        # Create a knowledge atom
        atom = KnowledgeAtom(
            id="test-atom-2026-07-09",
            content="Test knowledge.",
            evidence="Test evidence.",
            pattern="Test pattern.",
            confidence=0.75,
            observed_count=1,
            source_sessions=["s1"],
            tags=["test"]
        )

        writer.write_atoms([atom])

        # Read the file (simulate another tool reading it)
        atom_file = knowledge_root / "atoms" / "test-atom-2026-07-09.md"
        content = atom_file.read_text()

        # Verify it's valid Markdown with YAML frontmatter
        assert content.startswith("---"), "Must start with YAML frontmatter"
        parts = content.split("---\n", 2)
        assert len(parts) == 3, "Must have frontmatter + body"

        # Verify YAML is parseable
        frontmatter = yaml.safe_load(parts[1])
        assert frontmatter["id"] == "test-atom-2026-07-09"
        assert frontmatter["type"] == "knowledge_atom"

        # Verify body is valid Markdown
        body = parts[2]
        assert "# Test Atom" in body or "# test-atom" in body.lower()
        assert "## The Atom" in body or "## The Knowledge" in body

        print("✅ Knowledge atom format is tool-agnostic and portable")


if __name__ == "__main__":
    # Run all tests
    pytest.main([__file__, "-v"])
