from pathlib import Path

from docx import Document
from docx.shared import Pt

doc = Document()
doc.add_heading("PaperLint example", 0)
doc.add_paragraph("This is an example research statement. We used three replicates. The sample count is 30.").runs[0].font.size = Pt(10)
doc.add_table(rows=1, cols=2).rows[0].cells[0].text = "30"
target = Path(__file__).with_name("sample.docx")
with target.open("xb") as stream:
    doc.save(stream)

