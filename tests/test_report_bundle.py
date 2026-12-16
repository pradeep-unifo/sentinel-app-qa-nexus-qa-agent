import base64
from pathlib import Path

from nexus_agent import report_bundle as RB

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


def test_bundle_embeds_images_traces_and_pdfs(tmp_path: Path):
    runs = tmp_path / "runs"
    case = runs / "2026-12-15" / "REG-001"
    trace = case / "trace_1_IPA-1"
    trace.mkdir(parents=True)
    (case / "house_data.png").write_bytes(PNG)
    (trace / "01_list.png").write_bytes(PNG)
    (trace / "index.html").write_text('<html><body><a href="01_list.png"><img src="01_list.png"></a></body></html>')
    rep = runs / "_reports"
    rep.mkdir()
    html = rep / "runreport_20261215.html"
    html.write_text('<html><body><a href="#REG-001">REG-001</a><img src="../2026-12-15/REG-001/house_data.png">'
                    '<a href="../2026-12-15/REG-001/house_data.png">shot</a>'
                    '<a href="../2026-12-15/REG-001/trace_1_IPA-1/index.html">trace</a>'
                    '<a href="../2026-12-15/REG-001/gone.png">gone</a></body></html>')
    pdf = tmp_path / "s.pdf"
    pdf.write_bytes(b"%PDF-1.4 test")
    out = rep / "bundle.html"
    st = RB.build(html, out, {"REG-001": [pdf]})
    text = out.read_text()
    assert st["attachments"] == 1 and st["traces"] == 1 and st["pdfs"] == 1
    assert st["missing"] == ["../2026-12-15/REG-001/gone.png"]
    assert "../2026-12-15/REG-001/house_data.png" not in text           # no local path left for files that exist
    assert 'href="#att-1"' in text and 'href="#trace-1"' in text
    assert "data:application/pdf;base64," in text and 'download="s.pdf"' in text
    assert 'class="trace"' in text and 'src="01_list.png"' not in text       # the trace's screenshot is embedded, not linked
    assert text.count("data:image/png") == 1                                    # identical images stored once (the placeholder is a gif)
    assert 'id="bundle-images"' in text
    assert RB.cases_in(html) == ["REG-001"]
