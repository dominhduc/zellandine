"""Tests for project context detection and grouping."""


class TestProjectContext:
    def test_detect_email_from_defaults(self):
        from zellandine.collect import _detect_project
        assert _detect_project("Run email triage for Gmail") == "email"

    def test_detect_none(self):
        from zellandine.collect import _detect_project
        assert _detect_project("What's the weather right now?") is None

    def test_detect_with_custom_keywords(self):
        from zellandine.collect import _detect_project
        keywords = {"phoenix": ("phoenix", "the big migration")}
        assert _detect_project("Status of the big migration?", keywords) == "phoenix"
        assert _detect_project("Unrelated question", keywords) is None

    def test_load_keywords_from_projects_json(self, tmp_path, monkeypatch):
        from zellandine import hermes_api
        from zellandine.collect import _load_project_keywords
        monkeypatch.setattr(hermes_api, "hermes_home", lambda: str(tmp_path))
        (tmp_path / "zellandine").mkdir(parents=True)
        (tmp_path / "zellandine" / "projects.json").write_text(
            '{"client-a": ["Client A", "acme"]}', encoding="utf-8"
        )
        kws = _load_project_keywords()
        assert kws == {"client-a": ("client a", "acme")}

    def test_malformed_projects_json_falls_back(self, tmp_path, monkeypatch):
        from zellandine import hermes_api
        from zellandine.collect import _DEFAULT_PROJECT_KEYWORDS, _load_project_keywords
        monkeypatch.setattr(hermes_api, "hermes_home", lambda: str(tmp_path))
        (tmp_path / "zellandine").mkdir(parents=True)
        (tmp_path / "zellandine" / "projects.json").write_text(
            "{not valid json", encoding="utf-8"
        )
        assert _load_project_keywords() == _DEFAULT_PROJECT_KEYWORDS

    def test_episode_has_project_field(self):
        from zellandine.collect import Episode
        ep = Episode(
            source="test", timestamp="2026-01-01",
            type="info", content="test", project="backend",
        )
        assert ep.project == "backend"

    def test_episode_to_dict_includes_project(self):
        from zellandine.collect import Episode
        ep = Episode(
            source="test", timestamp="2026-01-01",
            type="info", content="test", project="email",
        )
        assert ep.to_dict()["project"] == "email"

    def test_prompt_block_includes_project_grouping(self):
        from zellandine.collect import CollectionResult, Episode
        result = CollectionResult(
            episodes=[
                Episode(source="s1", timestamp="2026-01-01", type="task",
                        content="Backend status update", project="backend"),
                Episode(source="s2", timestamp="2026-01-01", type="task",
                        content="Email triage", project="email"),
            ],
            session_count=2,
        )
        block = result.to_prompt_block()
        assert "By project context" in block
        assert "backend" in block
        assert "email" in block

    def test_prompt_block_no_grouping_when_untagged(self):
        from zellandine.collect import CollectionResult, Episode
        result = CollectionResult(
            episodes=[
                Episode(source="s1", timestamp="2026-01-01", type="info",
                        content="Untagged episode"),
            ],
            session_count=1,
        )
        block = result.to_prompt_block()
        assert "By project context" not in block
