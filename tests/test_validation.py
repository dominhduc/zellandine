"""Tests for Phase 12 — proposal validation hardening."""
from __future__ import annotations


from zellandine.consolidate import (
    _passes_guards,
    _to_proposal,
    Proposal,
)


def _make_remove(confidence=0.9, provenance="session-abc", target_entry="some fact"):
    return Proposal(
        id="t-001",
        target="memory",
        action="remove",
        content="",
        reason="test",
        confidence=confidence,
        risk="medium",
        priority="normal",
        provenance=provenance,
        target_entry=target_entry,
    )


def _make_add(confidence=0.8, content="some new fact"):
    return Proposal(
        id="t-002",
        target="memory",
        action="add",
        content=content,
        reason="test",
        confidence=confidence,
    )


def _make_skill_patch(old_string="old", new_string="new"):
    return Proposal(
        id="t-003",
        target="skill",
        action="patch",
        content="",
        reason="test",
        confidence=0.9,
        skill_name="my_skill",
        old_string=old_string,
        new_string=new_string,
    )


class TestBadTargetRejected:
    def test_unknown_target_returns_none(self):
        item = {
            "id": "x-001",
            "target": "widget",
            "action": "add",
            "content": "some content",
            "confidence": 0.9,
        }
        assert _to_proposal(item, fallback_id="fb-001") is None

    def test_empty_target_returns_none(self):
        item = {"id": "x-002", "target": "", "action": "add", "content": "c", "confidence": 0.8}
        assert _to_proposal(item, fallback_id="fb-002") is None


class TestBadActionRejected:
    def test_unknown_action_returns_none(self):
        item = {
            "id": "x-003",
            "target": "memory",
            "action": "teleport",
            "content": "c",
            "confidence": 0.9,
        }
        assert _to_proposal(item, fallback_id="fb-003") is None

    def test_delete_is_not_a_valid_action(self):
        item = {
            "id": "x-004",
            "target": "memory",
            "action": "delete",
            "content": "c",
            "confidence": 0.9,
        }
        assert _to_proposal(item, fallback_id="fb-004") is None


class TestRemoveWithoutProvenanceRejected:
    def test_remove_with_provenance_passes(self):
        p = _make_remove(confidence=0.9, provenance="session-abc")
        assert _passes_guards(p, min_confidence=0.7, allow_soul_changes=False)

    def test_remove_without_provenance_rejected(self):
        p = _make_remove(confidence=0.9, provenance="")
        assert not _passes_guards(p, min_confidence=0.7, allow_soul_changes=False)

    def test_remove_below_confidence_085_rejected(self):
        p = _make_remove(confidence=0.84, provenance="session-abc")
        assert not _passes_guards(p, min_confidence=0.7, allow_soul_changes=False)

    def test_remove_at_exactly_085_passes(self):
        p = _make_remove(confidence=0.85, provenance="session-abc")
        assert _passes_guards(p, min_confidence=0.7, allow_soul_changes=False)


class TestConfidenceClamped:
    def test_confidence_above_1_clamped_to_1(self):
        item = {
            "id": "x-005",
            "target": "memory",
            "action": "add",
            "content": "fact",
            "confidence": 9.99,
            "target_entry": "old fact",
        }
        p = _to_proposal(item, fallback_id="fb-005")
        assert p is not None
        assert p.confidence == 1.0

    def test_confidence_below_0_clamped_to_0(self):
        item = {
            "id": "x-006",
            "target": "memory",
            "action": "add",
            "content": "fact",
            "confidence": -5.0,
        }
        p = _to_proposal(item, fallback_id="fb-006")
        assert p is not None
        assert p.confidence == 0.0

    def test_non_numeric_confidence_becomes_0(self):
        item = {
            "id": "x-007",
            "target": "memory",
            "action": "add",
            "content": "fact",
            "confidence": "high",
        }
        p = _to_proposal(item, fallback_id="fb-007")
        assert p is not None
        assert p.confidence == 0.0


class TestSkillPatchMissingStringsRejected:
    def test_skill_patch_with_both_strings_passes_to_proposal(self):
        item = {
            "id": "x-008",
            "target": "skill",
            "action": "patch",
            "content": "",
            "skill_name": "my_skill",
            "old_string": "old text",
            "new_string": "new text",
            "confidence": 0.9,
        }
        assert _to_proposal(item, fallback_id="fb-008") is not None

    def test_skill_patch_missing_old_string_rejected(self):
        item = {
            "id": "x-009",
            "target": "skill",
            "action": "patch",
            "content": "",
            "skill_name": "my_skill",
            "new_string": "new text",
            "confidence": 0.9,
        }
        assert _to_proposal(item, fallback_id="fb-009") is None

    def test_skill_patch_missing_new_string_rejected(self):
        item = {
            "id": "x-010",
            "target": "skill",
            "action": "patch",
            "content": "",
            "skill_name": "my_skill",
            "old_string": "old text",
            "confidence": 0.9,
        }
        assert _to_proposal(item, fallback_id="fb-010") is None

    def test_skill_patch_missing_skill_name_rejected(self):
        item = {
            "id": "x-011",
            "target": "skill",
            "action": "patch",
            "content": "",
            "old_string": "old",
            "new_string": "new",
            "confidence": 0.9,
        }
        assert _to_proposal(item, fallback_id="fb-011") is None


class TestArchivalReplaceGate:
    def _make_archival_replace(self, confidence):
        return Proposal(
            id="t-004",
            target="memory",
            action="replace",
            content="[ARCHIVED] some old fact",
            reason="test archival",
            confidence=confidence,
            target_entry="some old fact",
        )

    def test_archival_replace_above_075_passes(self):
        p = self._make_archival_replace(confidence=0.76)
        assert _passes_guards(p, min_confidence=0.7, allow_soul_changes=False)

    def test_archival_replace_below_075_rejected(self):
        p = self._make_archival_replace(confidence=0.74)
        assert not _passes_guards(p, min_confidence=0.7, allow_soul_changes=False)

    def test_archival_replace_exactly_075_passes(self):
        p = self._make_archival_replace(confidence=0.75)
        assert _passes_guards(p, min_confidence=0.7, allow_soul_changes=False)
