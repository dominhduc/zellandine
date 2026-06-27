"""Tests for liveness.py — GC object header primitives."""
from __future__ import annotations



class TestNormalize:
    def test_normalize_entry_is_stable_for_whitespace_and_case(self):
        from zellandine.liveness import normalize_entry

        assert normalize_entry("  User LIKES  Python  ") == "user likes python"

    def test_normalize_entry_collapses_internal_whitespace(self):
        from zellandine.liveness import normalize_entry

        assert normalize_entry("a  b\tc\n d") == "a b c d"

    def test_normalize_entry_strips_and_lowercases(self):
        from zellandine.liveness import normalize_entry

        assert normalize_entry("  Hello World  ") == "hello world"


class TestStableEntryHash:
    def test_stable_entry_hash_changes_by_target(self):
        from zellandine.liveness import stable_entry_hash

        a = stable_entry_hash("memory", "User likes Python")
        b = stable_entry_hash("user", "User likes Python")
        assert a.startswith("sha256:")
        assert b.startswith("sha256:")
        assert a != b

    def test_stable_entry_hash_is_deterministic(self):
        from zellandine.liveness import stable_entry_hash

        a = stable_entry_hash("memory", "Test entry")
        b = stable_entry_hash("memory", "Test entry")
        assert a == b

    def test_stable_entry_hash_normalizes_before_hashing(self):
        from zellandine.liveness import stable_entry_hash

        # Whitespace and case differences should yield same hash
        a = stable_entry_hash("memory", "User Likes Python")
        b = stable_entry_hash("memory", "  user likes  python  ")
        assert a == b

    def test_stable_entry_hash_changes_by_content(self):
        from zellandine.liveness import stable_entry_hash

        a = stable_entry_hash("memory", "User likes Python")
        b = stable_entry_hash("memory", "User likes Ruby")
        assert a != b


class TestGenerationInference:
    def test_infer_generation_from_pinned_text(self):
        from zellandine.liveness import Generation, infer_generation_from_text

        assert infer_generation_from_text("[pinned] Never auto-remove this") == Generation.PINNED

    def test_infer_generation_pinned_colon_syntax(self):
        from zellandine.liveness import Generation, infer_generation_from_text

        assert infer_generation_from_text("pinned: This is a critical entry") == Generation.PINNED

    def test_infer_generation_ephemeral(self):
        from zellandine.liveness import Generation, infer_generation_from_text

        assert infer_generation_from_text("[ephemeral] Temporary note") == Generation.EPHEMERAL

    def test_infer_generation_ttl(self):
        from zellandine.liveness import Generation, infer_generation_from_text

        assert infer_generation_from_text("ttl: 7 days — review this later") == Generation.EPHEMERAL

    def test_infer_generation_unknown_for_plain_text(self):
        from zellandine.liveness import Generation, infer_generation_from_text

        assert infer_generation_from_text("User prefers concise replies") == Generation.UNKNOWN


class TestIsPinnedText:
    def test_pinned_bracket_marker(self):
        from zellandine.liveness import is_pinned_text

        assert is_pinned_text("[pinned] Never remove") is True

    def test_pinned_colon_marker(self):
        from zellandine.liveness import is_pinned_text

        assert is_pinned_text("pinned: always keep") is True

    def test_not_pinned_plain(self):
        from zellandine.liveness import is_pinned_text

        assert is_pinned_text("Just a normal memory entry") is False


class TestMemoryHeader:
    def test_memory_header_defaults(self):
        from zellandine.liveness import MemoryHeader, Generation

        h = MemoryHeader(entry_hash="sha256:abc", target="memory")
        assert h.generation == Generation.UNKNOWN
        assert h.pinned is False
        assert h.reference_count == 0
        assert h.source_sessions == []

    def test_memory_header_fields_settable(self):
        from zellandine.liveness import MemoryHeader, Generation

        h = MemoryHeader(
            entry_hash="sha256:abc",
            target="memory",
            generation=Generation.TENURED,
            pinned=True,
            user_confirmed_count=3,
        )
        assert h.generation == Generation.TENURED
        assert h.pinned is True
        assert h.user_confirmed_count == 3


class TestLivenessEnum:
    def test_liveness_values_are_strings(self):
        from zellandine.liveness import Liveness

        assert Liveness.LIVE.value == "live"
        assert Liveness.STALE.value == "stale"
        assert Liveness.DUPLICATE.value == "duplicate"
        assert Liveness.UNKNOWN.value == "unknown"


class TestGenerationEnum:
    def test_generation_values_are_strings(self):
        from zellandine.liveness import Generation

        assert Generation.EPHEMERAL.value == "ephemeral"
        assert Generation.YOUNG.value == "young"
        assert Generation.SURVIVOR.value == "survivor"
        assert Generation.TENURED.value == "tenured"
        assert Generation.PINNED.value == "pinned"
        assert Generation.UNKNOWN.value == "unknown"
