"""Tests for Unicode-aware text matching in consolidation and collection."""


class TestUnicodeDedup:
    def test_vietnamese_significant_words(self):
        from zellandine.consolidate import _significant_words
        words = _significant_words("Tôi thích học tiếng Việt mỗi ngày")
        assert "thích" in words or "tiếng" in words or "mỗi" in words

    def test_vietnamese_dedup_detects_duplicate(self):
        from zellandine.consolidate import _is_duplicate
        existing = ["Tôi thích học tiếng Việt mỗi ngày"]
        # All significant words of the new text appear in the existing entry,
        # so containment is 1.0 — a clear restatement.
        new = "Tôi rất thích học tiếng Việt"
        assert _is_duplicate(new, existing) is True

    def test_english_still_works(self):
        from zellandine.consolidate import _significant_words
        words = _significant_words("Always check timezone before greeting")
        assert "timezone" in words
        assert "greeting" in words

    def test_cyrillic_words(self):
        from zellandine.consolidate import _significant_words
        words = _significant_words("Доброе утро, господин")
        assert len(words) > 0

    def test_vietnamese_memory_match(self):
        from zellandine.collect import _match_existing_memory
        entries = ["Người dùng thích nhận thông báo buổi sáng qua Telegram"]
        match = _match_existing_memory(
            "Nhớ gửi thông báo buổi sáng qua Telegram nhé", entries
        )
        assert match is not None
