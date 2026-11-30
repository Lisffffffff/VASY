"""Lay out generated patent sections as an editable PCT-style draft."""
import argparse
import json
import re
from itertools import count
from pathlib import Path

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

TITLE = "METHOXYPYRIMIDINE DERIVATIVES AS USP1/UAF1 INHIBITORS"
_FIGURE = re.compile(r"^!\[([^\]]+)\]\(([^)]+)\)$")
_FIGURE_WIDTHS = {"formula-i.png": 6.0, "reviewed-r1.png": 15.0, "reference-r1.png": 16.0,
                  "scheme-1.png": 15.5, "scheme-2.png": 14.0,
                  "formula-iii-iv.png": 10.5}
_NUMBERED_SECTIONS = {"technical_field", "background", "summary", "detailed_description", "examples", "claims"}
_FORMULA_PLACEHOLDER = "[INSERT IMAGE: Formula (I) - Methoxypyrimidine scaffold with variable R1]"
_FORMATTING_NOTE = (
    "This document is an editable draft. Left-margin line numbering (every fifth line of "
    "the description and claims), as recommended by PCT Rule 11.8, will be applied during "
    "final PDF conversion."
)


def _format_styles(document, font_name: str, paragraph_gap: float,
                   line_height_pt: float | None) -> None:
    for name in ("Normal", "Title", "Heading 1", "Heading 2", "Footer"):
        style = document.styles[name]
        style.font.name = font_name
        style.font.size = Pt(12)
        style.font.color.rgb = RGBColor(0, 0, 0)
        rpr = style.element.get_or_add_rPr()
        fonts = rpr.rFonts
        for attribute in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):
            fonts.attrib.pop(qn(f"w:{attribute}"), None)
        for attribute in ("ascii", "hAnsi", "eastAsia", "cs"):
            fonts.set(qn(f"w:{attribute}"), font_name)
        style.paragraph_format.line_spacing = Pt(line_height_pt) if line_height_pt else 1.5
    normal = document.styles["Normal"].paragraph_format
    normal.space_after = Pt(paragraph_gap)
    for name in ("Title", "Heading 1"):
        style = document.styles[name]
        style.font.bold = True
        style.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
        style.paragraph_format.keep_with_next = True
        properties = style.element.get_or_add_pPr()
        border = properties.find(qn("w:pBdr"))
        if border is not None:
            properties.remove(border)
    heading = document.styles["Heading 1"].paragraph_format
    heading.space_before = Pt(12)
    heading.space_after = Pt(8)
    subheading = document.styles["Heading 2"]
    subheading.font.bold = True
    subheading.paragraph_format.keep_with_next = True
    subheading.paragraph_format.space_before = Pt(10)
    subheading.paragraph_format.space_after = Pt(6)
    table_text = document.styles.add_style("Example Table Text", WD_STYLE_TYPE.PARAGRAPH)
    table_text.base_style = document.styles["Normal"]
    table_text.font.size = Pt(10)
    table_text.paragraph_format.line_spacing = 1.0
    table_text.paragraph_format.space_after = Pt(0)
    cover_text = document.styles.add_style("Cover Details", WD_STYLE_TYPE.PARAGRAPH)
    cover_text.base_style = document.styles["Normal"]
    cover_text.font.size = Pt(12)
    cover_text.paragraph_format.line_spacing = 1.0
    cover_text.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER


def _format_page(document) -> None:
    section = document.sections[0]
    section.page_width = Cm(21)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2)
    section.left_margin = Cm(2.5)
    section.right_margin = Cm(2)
    section.bottom_margin = Cm(3)
    section.footer_distance = Cm(2.15)
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    number = OxmlElement("w:fldSimple")
    number.set(qn("w:instr"), "PAGE")
    footer._p.append(number)


def _split_row(line: str) -> list[str]:
    # The generator escapes literal pipes and backslashes in the cell values.
    cells = []
    escaped = False
    value = []
    for char in line.strip()[1:-1]:
        if escaped:
            value.append(char)
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == "|":
            cells.append("".join(value).strip())
            value = []
        else:
            value.append(char)
    cells.append("".join(value).strip())
    return cells


def _example_table(document, lines: list[str]) -> None:
    if len(lines) < 3:
        raise ValueError("The examples table is missing its header or data.")
    rows = [_split_row(line) for line in [lines[0], *lines[2:]]]
    column_count = len(rows[0])
    if column_count not in {5, 6} or any(len(row) != column_count for row in rows):
        raise ValueError("Expected a consistent five- or six-column examples table.")
    table = document.add_table(rows=len(rows), cols=column_count)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    if column_count == 6:
        widths = [2.05, 3.80, 2.15, 2.85, 2.95, 2.70]
    else:
        widths = ([2.7, 2.1, 3.0, 4.1, 4.6] if rows[0][1] == "R1"
                  else [2.2, 2.25, 6.05, 2.0, 4.0])
    for column, width in zip(table.columns, widths):
        column.width = Cm(width)
    borders = OxmlElement("w:tblBorders")
    for name in ("top", "left", "bottom", "right", "insideH", "insideV"):
        edge = OxmlElement(f"w:{name}")
        edge.set(qn("w:val"), "single")
        edge.set(qn("w:sz"), "6")
        edge.set(qn("w:color"), "000000")
        borders.append(edge)
    table._tbl.tblPr.append(borders)
    margins = OxmlElement("w:tblCellMar")
    for side in ("top", "bottom", "left", "right"):
        margin = OxmlElement(f"w:{side}")
        margin.set(qn("w:w"), "40" if side in {"top", "bottom"} else "65")
        margin.set(qn("w:type"), "dxa")
        margins.append(margin)
    table._tbl.tblPr.append(margins)
    for index, (row, content) in enumerate(zip(table.rows, rows)):
        properties = row._tr.get_or_add_trPr()
        properties.append(OxmlElement("w:cantSplit"))
        if index == 0:
            properties.append(OxmlElement("w:tblHeader"))
        for column, (cell, width, value) in enumerate(zip(row.cells, widths, content)):
            cell.width = Cm(width)
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            paragraph = cell.paragraphs[0]
            paragraph.style = "Example Table Text"
            if index == 0 or column in (0, 1, 3):
                paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            run = paragraph.add_run(value)
            if index == 0:
                run.bold = True
                shade = OxmlElement("w:shd")
                shade.set(qn("w:fill"), "EFEFEF")
                cell._tc.get_or_add_tcPr().append(shade)


def _insert_formula(document, formula: Path | None, caption: str, prefix: str, width: float,
                    *, with_caption: bool = True) -> None:
    paragraph = document.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    if formula is None:
        paragraph.add_run(prefix + _FORMULA_PLACEHOLDER).bold = True
        return
    paragraph.paragraph_format.line_spacing = 1.0
    paragraph.paragraph_format.keep_with_next = with_caption
    picture = paragraph.add_run().add_picture(str(formula), width=Cm(width))
    picture._inline.docPr.set("descr", caption)
    if with_caption:
        paragraph = document.add_paragraph(prefix + caption)
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER


def _publication_cover(document, review_draft: bool, document_title: str,
                       review_label: str | None) -> None:
    title = document.add_paragraph(document_title, style="Title")
    title.paragraph_format.space_before = Pt(138)
    title.paragraph_format.space_after = Pt(22)
    title.runs[0].font.size = Pt(20)
    subtitle = document.add_paragraph("INTERNATIONAL PATENT APPLICATION (DRAFT)", style="Cover Details")
    subtitle.paragraph_format.space_after = Pt(26)
    document.add_paragraph("Applicant: [Applicant Name]", style="Cover Details")
    inventors = document.add_paragraph("Inventors: [Inventor Names]", style="Cover Details")
    inventors.paragraph_format.left_indent = Cm(3)
    inventors.paragraph_format.right_indent = Cm(3)
    borders = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    for name, value in (("val", "single"), ("sz", "6"), ("space", "14"), ("color", "000000")):
        bottom.set(qn(f"w:{name}"), value)
    borders.append(bottom)
    inventors._p.get_or_add_pPr().append(borders)
    if review_label:
        note = document.add_paragraph(review_label, style="Cover Details")
        note.paragraph_format.space_before = Pt(32)
        note.runs[0].bold = True
    elif review_draft:
        note = document.add_paragraph(
            "INTERNAL REVIEW COPY • PRIOR-ART OVERLAP IDENTIFIED",
            style="Cover Details",
        )
        note.paragraph_format.space_before = Pt(32)
        status = document.add_paragraph(
            "Draft claims are retained for review. Filing status: on hold.",
            style="Cover Details",
        )
        status.paragraph_format.space_before = Pt(8)


def _add_claims(document, text: str, paragraph_numbers, figures: dict[str, Path]) -> None:
    for index, block in enumerate(re.split(r"\n\s*\n", text.strip()), 1):
        lines = [line.strip() for line in block.splitlines()]
        illustrations = [match for line in lines if (match := _FIGURE.fullmatch(line))]
        claim = " ".join(line for line in lines if not _FIGURE.fullmatch(line))
        match = re.fullmatch(r"(\d+)\.\s+(.+\.)", claim)
        if match is None or int(match[1]) != index:
            raise ValueError("Each claim must have a consecutive number and end with a period.")
        if re.search(r"[.!?](?=\s)", match[2]):
            raise ValueError(f"Claim {index} must be a single sentence.")
        paragraph = document.add_paragraph(style="Normal")
        paragraph.add_run(f"[{next(paragraph_numbers):04d}] {claim}").bold = False
        if illustrations:
            paragraph.paragraph_format.keep_with_next = True
        for position, illustration in enumerate(illustrations):
            caption, name = illustration.groups()
            _insert_formula(document, figures[name], caption, "",
                            _FIGURE_WIDTHS.get(name, 7.5), with_caption=False)
            document.paragraphs[-1].paragraph_format.keep_with_next = position < len(illustrations) - 1


def export_docx(sections: dict[str, str], formula: Path | None, output: Path, *,
                figures: dict[str, Path] | None = None, review_draft: bool = False,
                title: str = TITLE, number_prose_only: bool = False,
                review_label: str | None = None, font_name: str = "Courier New",
                paragraph_gap: float = 6, line_height_pt: float | None = None,
                table_on_new_page: bool = False) -> None:
    document = Document()
    document.core_properties.title = title
    document.core_properties.language = "en"
    _format_styles(document, font_name, paragraph_gap, line_height_pt)
    _format_page(document)
    _publication_cover(document, review_draft, title, review_label)
    figures = figures or {}
    paragraph_numbers = count(1)
    for key, text in sections.items():
        lines = text.splitlines()
        if not lines or not lines[0].startswith("## "):
            raise ValueError(f"Missing Markdown heading for {key}.")
        heading = document.add_heading(lines[0][3:].upper(), 1)
        heading.paragraph_format.page_break_before = (
            key in {"technical_field", "claims", "abstract"} or review_draft and key == "detailed_description"
        )
        if key == "claims":
            _add_claims(document, "\n".join(lines[1:]), paragraph_numbers, figures)
            continue
        table_lines = [line for line in lines[1:] if line.startswith("|")]
        body = [line for line in lines[1:] if line and not line.startswith("|")]
        table_caption = next((i for i, line in enumerate(body) if line.startswith("Table 1")), len(body))
        for index, line in enumerate(body):
            figure = _FIGURE.fullmatch(line)
            if (key == "detailed_description" or number_prose_only) and line.startswith("### "):
                document.add_heading(line[4:], 2)
                continue
            numbered = key in _NUMBERED_SECTIONS or number_prose_only and key == "abstract"
            prefix = f"[{next(paragraph_numbers):04d}] " if numbered else ""
            if figure:
                caption, name = figure.groups()
                picture = figures.get(name, formula if name == "markush_core.svg" else None)
                _insert_formula(document, picture, caption, prefix, _FIGURE_WIDTHS.get(name, 7.5))
            elif line.startswith("### "):
                paragraph = document.add_paragraph()
                paragraph.paragraph_format.keep_with_next = True
                paragraph.paragraph_format.space_before = Pt(10)
                paragraph.add_run(prefix + line[4:]).bold = True
            elif line.startswith("[INSERT ") and line.endswith("]"):
                paragraph = document.add_paragraph()
                paragraph.paragraph_format.keep_with_next = True
                paragraph.add_run(prefix + line).bold = True
            else:
                paragraph = document.add_paragraph(prefix + line)
                if table_on_new_page and table_lines and index == table_caption:
                    paragraph.paragraph_format.page_break_before = True
                if ((table_lines and index >= table_caption)
                        or (index + 1 < len(body) and _FIGURE.fullmatch(body[index + 1]))):
                    paragraph.paragraph_format.keep_with_next = True
        if table_lines:
            _example_table(document, table_lines)
    document.add_heading("NOTE ON FORMATTING", 1)
    prefix = f"[{next(paragraph_numbers):04d}] " if number_prose_only else ""
    document.add_paragraph(prefix + _FORMATTING_NOTE)
    output.parent.mkdir(parents=True, exist_ok=True)
    document.save(output)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sections", type=Path, default=Path("output/final_draft_sections.json"))
    parser.add_argument("--formula-image", type=Path, help="PNG rendering of Formula (I)")
    parser.add_argument("--output", type=Path, default=Path("output/final_patent_draft.docx"))
    parser.add_argument("--figures-dir", type=Path, default=Path("output/patent_figures"))
    args = parser.parse_args()
    sections = json.loads(args.sections.read_text(encoding="utf-8"))
    figures = {path.name: path for path in args.figures_dir.glob("*.png")}
    review_draft = "](reviewed-r1.png)" in sections.get("detailed_description", "")
    export_docx(sections, args.formula_image, args.output, figures=figures, review_draft=review_draft)
    print(args.output)


if __name__ == "__main__":
    main()


