from pathlib import Path

from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml.ns import qn

from app.docx_links import LINK_COLOUR, linkify_docx


def _targets(document) -> list[str]:
    return sorted(
        rel.target_ref
        for rel in document.part.rels.values()
        if rel.reltype == RELATIONSHIP_TYPE.HYPERLINK
    )


def test_addresses_become_blue_links_and_the_text_is_unchanged(tmp_path: Path):
    path = tmp_path / "resume.docx"
    document = Document()
    header = "sam@example.com • linkedin.com/in/sam-example • github.com/sam • Haifa, Israel"
    bold = document.add_paragraph().add_run(header)
    bold.bold = True
    document.add_paragraph("Built Example (https://example.org/tool). Ran 3.5 times faster, e.g. on node.js files.")
    document.add_paragraph("No links here.")
    document.save(str(path))

    assert linkify_docx(path) == 4

    document = Document(str(path))
    assert [p.text for p in document.paragraphs][-1] == "No links here."
    assert _targets(document) == [
        "https://example.org/tool",
        "https://github.com/sam",
        "https://linkedin.com/in/sam-example",
        "mailto:sam@example.com",
    ]
    first = document.paragraphs[0]._p
    assert "".join(t.text for t in first.iter(qn("w:t"))) == header
    linked = first.findall(f"{qn('w:hyperlink')}/{qn('w:r')}")
    assert len(linked) == 3
    for run in linked:
        properties = run.find(qn("w:rPr"))
        assert properties.find(qn("w:color")).get(qn("w:val")) == LINK_COLOUR
        assert properties.find(qn("w:b")) is not None  # formatting is kept
    # Running it again adds nothing.
    assert linkify_docx(path) == 0
