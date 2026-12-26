from pathlib import Path

import pytest

import ingest.chunker as ch

PAGE = """# Query Parameters { #query-parameters }

Intro text that is long enough to be kept as its own chunk, about query parameters.

## Optional parameters { #optional-parameters }

/// tip | Good to know

Use a default value to make it optional.

///

{* ../../docs_src/query_params/tutorial001.py ln[2:3] *}

```python
# A comment that looks like a heading must not split the chunk
## not a heading
x = 1
```

### Required parameters

Without a default, the parameter is required. <abbr title="x">Required</abbr> means required, and FastAPI returns an error if it is missing.
"""


@pytest.fixture
def docs(tmp_path, monkeypatch):
    docs_en = tmp_path / "docs" / "en"
    (docs_en / "docs" / "tutorial").mkdir(parents=True)
    (docs_en / "docs" / "tutorial" / "query-params.md").write_text(PAGE)
    (docs_en / "docs" / "release-notes.md").write_text("# Release notes\n\n## 1.0\n\nskip me " * 20)
    src = tmp_path / "docs_src" / "query_params"
    src.mkdir(parents=True)
    (src / "tutorial001.py").write_text("line1\nline2\nline3\nline4\n")
    monkeypatch.setattr(ch, "DOCS_EN", docs_en)
    monkeypatch.setattr(ch, "DOCS_ROOT", docs_en / "docs")
    monkeypatch.setattr(ch, "docs_version", lambda: "abc123")
    return docs_en


def chunks_by_anchor(chunks):
    return {c.anchor: c for c in chunks}


def test_includes_are_resolved_with_line_ranges(docs):
    chunks, warnings = ch.build_chunks()
    opt = chunks_by_anchor(chunks)["optional-parameters"]
    assert "```python\nline2\nline3\n```" in opt.content
    assert "line1" not in opt.content and "line4" not in opt.content
    assert warnings == []


def test_missing_include_is_reported_not_fatal(docs):
    (docs / "docs" / "tutorial" / "query-params.md").write_text(
        PAGE.replace("tutorial001.py", "missing.py"))
    chunks, warnings = ch.build_chunks()
    assert any("missing.py" in w for w in warnings)
    assert chunks


def test_split_at_h2_h3_but_never_inside_code(docs):
    chunks, _ = ch.build_chunks()
    by_anchor = chunks_by_anchor(chunks)
    assert set(by_anchor) == {"query-parameters", "optional-parameters", ""}
    opt = by_anchor["optional-parameters"]
    assert "## not a heading" in opt.content          # stayed inside the code block
    required = by_anchor[""]
    assert required.heading_path == "Query Parameters > Optional parameters > Required parameters"


def test_metadata_and_urls(docs):
    chunks, _ = ch.build_chunks()
    opt = chunks_by_anchor(chunks)["optional-parameters"]
    assert opt.page_path == "tutorial/query-params.md"
    assert opt.url == "https://fastapi.tiangolo.com/tutorial/query-params/#optional-parameters"
    assert opt.version == "abc123"
    assert opt.content.startswith("Query Parameters > Optional parameters\n\n")
    assert len(opt.content_hash) == 64


def test_markup_is_cleaned(docs):
    chunks, _ = ch.build_chunks()
    text = "\n".join(c.content for c in chunks)
    assert "**Tip: Good to know**" in text
    assert "///" not in text
    assert "<abbr" not in text and "Required means required, and" in text


def test_skipped_pages_are_not_indexed(docs):
    chunks, _ = ch.build_chunks()
    assert all(c.page_path != "release-notes.md" for c in chunks)


def test_page_url_for_index_pages():
    assert ch.page_url("index.md") == "https://fastapi.tiangolo.com/"
    assert ch.page_url("tutorial/index.md") == "https://fastapi.tiangolo.com/tutorial/"


def test_long_sections_split_outside_code():
    code = "```python\n" + "x = 1\n\n" * 50 + "```"
    body = ("para " * 200 + "\n\n") * 10 + code
    parts = ch._split_long(body)
    assert len(parts) > 1
    for p in parts:
        assert p.count("```") % 2 == 0, "a part ends inside a code block"
