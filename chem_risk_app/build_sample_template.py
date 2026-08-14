"""
Generates a sample blank Word risk-assessment template populated with
the placeholders the application recognises.

Run with:  python build_sample_template.py
The file is written to assets/sample_template.docx
"""

from pathlib import Path
from docx import Document
from docx.shared import Pt, RGBColor, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH


def add_heading(doc, text, level=1):
    p = doc.add_paragraph()
    run = p.add_run(text)
    run.bold = True
    run.font.size = Pt(15 if level == 1 else 12)
    run.font.color.rgb = RGBColor(0x0B, 0x3D, 0x91)


def add_field(doc, label, placeholder):
    p = doc.add_paragraph()
    p.add_run(f"{label}: ").bold = True
    p.add_run(placeholder)


def main():
    out_dir = Path(__file__).parent / "assets"
    out_dir.mkdir(exist_ok=True)

    doc = Document()

    # Title
    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    tr = title.add_run("CHEMICAL RISK ASSESSMENT")
    tr.bold = True
    tr.font.size = Pt(18)
    tr.font.color.rgb = RGBColor(0x0B, 0x3D, 0x91)

    subtitle = doc.add_paragraph()
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sr = subtitle.add_run("Medical Laboratory — ISO 15189 / COSHH Documentation")
    sr.italic = True
    sr.font.size = Pt(11)

    doc.add_paragraph()

    # Metadata table
    meta = doc.add_table(rows=2, cols=2)
    meta.style = "Light Grid Accent 1"
    meta.rows[0].cells[0].text = "Assessment reference"
    meta.rows[0].cells[1].text = "{{assessment_id}}"
    meta.rows[1].cells[0].text = "Date"
    meta.rows[1].cells[1].text = "{{assessment_date}}"

    doc.add_paragraph()

    # Section 1
    add_heading(doc, "1. Substance identification", level=1)
    add_field(doc, "Product name", "{{product_name}}")
    add_field(doc, "Manufacturer / supplier", "{{manufacturer}}")
    add_field(doc, "Intended use", "{{intended_use}}")
    add_field(doc, "Ingredients", "{{ingredients}}")

    # Section 2
    add_heading(doc, "2. Hazard identification", level=1)
    add_field(doc, "Hazard classification (GHS / CLP)", "{{hazard_classification}}")
    add_field(doc, "Signal word", "{{signal_word}}")
    add_field(doc, "Hazard (H) statements", "{{h_statements}}")
    add_field(doc, "Precautionary (P) statements", "{{p_statements}}")
    add_field(doc, "Exposure routes", "{{exposure_routes}}")
    add_field(doc, "Fire hazards", "{{fire_hazards}}")
    add_field(doc, "Environmental hazards", "{{environmental_hazards}}")

    # Section 3
    add_heading(doc, "3. Laboratory use and controls", level=1)
    add_field(doc, "Use in laboratory", "{{use_in_laboratory}}")
    add_field(doc, "Storage", "{{storage}}")
    add_field(doc, "PPE required", "{{ppe_lab}}")
    add_field(doc, "Emergency controls", "{{emergency_controls}}")

    # Section 4
    add_heading(doc, "4. Spill and waste management", level=1)
    add_field(doc, "Spill management", "{{spill_management}}")
    add_field(doc, "Waste disposal", "{{waste_disposal_lab}}")

    # Section 5
    add_heading(doc, "5. Risk rating", level=1)
    risk = doc.add_table(rows=4, cols=2)
    risk.style = "Light Grid Accent 1"
    risk.rows[0].cells[0].text = "Severity (1-5)"
    risk.rows[0].cells[1].text = "{{severity}}"
    risk.rows[1].cells[0].text = "Likelihood (1-5)"
    risk.rows[1].cells[1].text = "{{likelihood}}"
    risk.rows[2].cells[0].text = "Overall risk rating"
    risk.rows[2].cells[1].text = "{{risk_rating}}"
    risk.rows[3].cells[0].text = "Residual risk (with controls)"
    risk.rows[3].cells[1].text = "{{residual_risk}}"

    # Section 6
    add_heading(doc, "6. Sign-off", level=1)
    signoff = doc.add_table(rows=3, cols=2)
    signoff.style = "Light Grid Accent 1"
    signoff.rows[0].cells[0].text = "Assessor"
    signoff.rows[0].cells[1].text = "______________________________"
    signoff.rows[1].cells[0].text = "Reviewed by (laboratory manager)"
    signoff.rows[1].cells[1].text = "______________________________"
    signoff.rows[2].cells[0].text = "Next review date"
    signoff.rows[2].cells[1].text = "______________________________"

    doc.add_paragraph()
    note = doc.add_paragraph()
    nr = note.add_run(
        "Note: This assessment must be reviewed annually, or sooner if there is "
        "a change to the substance, process, or applicable regulations."
    )
    nr.italic = True
    nr.font.size = Pt(9)

    out_path = out_dir / "sample_template.docx"
    doc.save(out_path)
    print(f"Sample template written to: {out_path}")


if __name__ == "__main__":
    main()
