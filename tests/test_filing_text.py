from vibetrader.market.filing_text import html_to_text, split_submission, wanted

SUB = (
    "<SEC-DOCUMENT>\n<DOCUMENT>\n<TYPE>8-K\n<SEQUENCE>1\n<TEXT>\n<html><body><p>Item 2.02</p></body></html>\n"
    "</TEXT>\n</DOCUMENT>\n<DOCUMENT>\n<TYPE>EX-99.1\n<TEXT>\n<html><p>Revenue of $267.8 million</p>"
    "<table><tr><td>Q3</td><td>267.8</td></tr></table></html>\n</TEXT>\n</DOCUMENT>\n"
    "<DOCUMENT>\n<TYPE>GRAPHIC\n<TEXT>\nbegin 644 x.jpg\n</TEXT>\n</DOCUMENT>\n</SEC-DOCUMENT>\n"
)


def test_split_and_filter():
    parts = [(t, b) for t, b in split_submission(SUB) if wanted(t, "8-K")]
    assert [t for t, _ in parts] == ["8-K", "EX-99.1"]
    assert "Revenue of $267.8 million" in parts[1][1]


def test_wanted_amended_and_exhibits():
    assert wanted("10-Q", "10-Q/A") and wanted("10-Q/A", "10-Q/A") and wanted("EX-99.2", "8-K")
    assert not wanted("EX-31.1", "10-Q") and not wanted("GRAPHIC", "8-K")


def test_html_to_text_blocks_and_cells():
    text = html_to_text(
        '<div style="display:none"><ix:header>hidden</ix:header></div><p>A&amp;B</p>'
        "<table><tr><td>Q3</td><td>267.8</td></tr></table><script>x()</script>"
    )
    assert "hidden" not in text and "x()" not in text
    assert "A&B" in text and "Q3 | 267.8" in text


def test_plain_text_passes_through():
    assert html_to_text("just text\n\n\n\nmore") == "just text\n\nmore"
