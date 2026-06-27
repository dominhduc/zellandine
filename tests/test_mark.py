"""Tests for roots.py + mark.py — root discovery and liveness marking."""
from __future__ import annotations



class TestBuildRoots:
    def test_user_entries_are_hard_roots(self):
        from zellandine.roots import build_roots

        rs = build_roots(
            memory_entries=[],
            user_entries=["Prefers concise replies", "Based in Springfield"],
        )
        hard_texts = [r.text for r in rs.roots if r.strength == "hard"]
        assert "Prefers concise replies" in hard_texts
        assert "Based in Springfield" in hard_texts

    def test_pinned_memory_entries_are_hard_roots(self):
        from zellandine.roots import build_roots

        rs = build_roots(
            memory_entries=["[pinned] Never remove this", "Normal entry"],
            user_entries=[],
        )
        hard_texts = [r.text for r in rs.roots if r.strength == "hard"]
        assert "[pinned] Never remove this" in hard_texts

    def test_skill_names_are_soft_roots(self):
        from zellandine.roots import build_roots

        rs = build_roots(
            memory_entries=[],
            user_entries=[],
            skill_names=["review", "morning-brief"],
        )
        soft_texts = [r.text for r in rs.roots if r.strength == "soft"]
        assert "review" in soft_texts
        assert "morning-brief" in soft_texts

    def test_recent_episode_texts_are_soft_roots(self):
        from zellandine.roots import build_roots

        rs = build_roots(
            memory_entries=[],
            user_entries=[],
            recent_episode_texts=["User mentioned Python project"],
        )
        soft_texts = [r.text for r in rs.roots if r.strength == "soft"]
        assert "User mentioned Python project" in soft_texts

    def test_rootset_texts_helper(self):
        from zellandine.roots import build_roots

        rs = build_roots(
            memory_entries=["[pinned] Keep"],
            user_entries=["User pref"],
        )
        texts = rs.texts()
        assert "[pinned] Keep" in texts
        assert "User pref" in texts

    def test_none_skill_names_accepted(self):
        from zellandine.roots import build_roots

        rs = build_roots(memory_entries=[], user_entries=[], skill_names=None)
        assert isinstance(rs.roots, list)


class TestJaccardWords:
    def test_identical_texts_give_score_one(self):
        from zellandine.mark import jaccard_words

        assert jaccard_words("user likes python always", "user likes python always") == 1.0

    def test_disjoint_texts_give_score_zero(self):
        from zellandine.mark import jaccard_words

        assert jaccard_words("alpha beta gamma delta", "zebra omega foxtrot echo") == 0.0

    def test_partial_overlap(self):
        from zellandine.mark import jaccard_words

        score = jaccard_words("user likes python", "user loves python")
        assert 0.0 < score < 1.0

    def test_empty_text_gives_zero(self):
        from zellandine.mark import jaccard_words

        assert jaccard_words("", "user likes python") == 0.0
        assert jaccard_words("user likes python", "") == 0.0


class TestMarkEntries:
    def _roots(self, memory=None, user=None, skills=None, episodes=None):
        from zellandine.roots import build_roots

        return build_roots(
            memory_entries=memory or [],
            user_entries=user or [],
            skill_names=skills,
            recent_episode_texts=episodes,
        )

    def test_user_entries_are_hard_live(self):
        from zellandine.mark import mark_entries
        from zellandine.liveness import Liveness

        roots = self._roots(user=["Prefers concise replies"])
        entries = {"memory": [], "user": ["Prefers concise replies"]}
        marks = mark_entries(entries, roots)
        user_marks = [m for m in marks if m.target == "user"]
        assert all(m.liveness == Liveness.LIVE for m in user_marks)
        assert all(m.root_strength == "hard" for m in user_marks)

    def test_pinned_memory_entries_are_hard_live(self):
        from zellandine.mark import mark_entries
        from zellandine.liveness import Liveness

        roots = self._roots(memory=["[pinned] Critical rule"])
        entries = {"memory": ["[pinned] Critical rule"], "user": []}
        marks = mark_entries(entries, roots)
        assert marks[0].liveness == Liveness.LIVE
        assert marks[0].root_strength == "hard"

    def test_skill_name_overlap_creates_weak_live(self):
        from zellandine.mark import mark_entries
        from zellandine.liveness import Liveness

        roots = self._roots(skills=["review"])
        entries = {"memory": ["The review skill tracks code quality"], "user": []}
        marks = mark_entries(entries, roots)
        assert marks[0].liveness in (Liveness.WEAK_LIVE, Liveness.LIVE)

    def test_unmatched_entries_are_unknown_not_dead(self):
        from zellandine.mark import mark_entries
        from zellandine.liveness import Liveness

        roots = self._roots()
        entries = {"memory": ["Some obscure unrelated trivia entry"], "user": []}
        marks = mark_entries(entries, roots)
        assert marks[0].liveness == Liveness.UNKNOWN
        assert marks[0].liveness != Liveness.UNREACHABLE

    def test_near_duplicates_are_marked_duplicate(self):
        from zellandine.mark import mark_entries
        from zellandine.liveness import Liveness

        roots = self._roots()
        entries = {
            "memory": [
                "User prefers concise British English replies always",
                "User likes concise replies in British English always",
            ],
            "user": [],
        }
        marks = mark_entries(entries, roots)
        dup_marks = [m for m in marks if m.liveness == Liveness.DUPLICATE]
        assert len(dup_marks) >= 1

    def test_shorter_duplicate_is_marked_duplicate_not_longer(self):
        from zellandine.mark import mark_entries
        from zellandine.liveness import Liveness

        roots = self._roots()
        long_entry = "User prefers concise British English replies in all contexts"
        short_entry = "User prefers concise British English"
        entries = {"memory": [long_entry, short_entry], "user": []}
        marks = mark_entries(entries, roots)
        by_entry = {m.entry: m.liveness for m in marks}
        assert by_entry[short_entry] == Liveness.DUPLICATE
        assert by_entry[long_entry] != Liveness.DUPLICATE

    def test_mark_result_has_required_fields(self):
        from zellandine.mark import mark_entries

        roots = self._roots()
        entries = {"memory": ["Some memory entry"], "user": []}
        marks = mark_entries(entries, roots)
        assert len(marks) == 1
        m = marks[0]
        assert hasattr(m, "entry_hash")
        assert hasattr(m, "target")
        assert hasattr(m, "entry")
        assert hasattr(m, "liveness")
        assert hasattr(m, "root_strength")
        assert hasattr(m, "matched_roots")
        assert hasattr(m, "reason")
