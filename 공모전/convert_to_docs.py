"""MD 파일을 Word(.docx)와 PDF로 변환하는 스크립트"""
import re
from pathlib import Path
from docx import Document
from docx.shared import Pt, Inches, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from fpdf import FPDF

BASE_DIR = Path(r"C:\Users\hsh\Desktop\vibecoding\텔레그램 요약 프로그램\공모전")
OUTPUT_DIR = BASE_DIR

# 한글 폰트 경로 (Windows)
FONT_PATH = r"C:\Windows\Fonts\malgun.ttf"
FONT_BOLD_PATH = r"C:\Windows\Fonts\malgunbd.ttf"


def parse_md_lines(md_text: str) -> list[dict]:
    """마크다운을 간단한 블록 리스트로 파싱"""
    blocks = []
    in_code = False
    code_buf = []

    for line in md_text.split("\n"):
        # 코드 블록
        if line.strip().startswith("```"):
            if in_code:
                blocks.append({"type": "code", "text": "\n".join(code_buf)})
                code_buf = []
                in_code = False
            else:
                in_code = True
            continue
        if in_code:
            code_buf.append(line)
            continue

        stripped = line.strip()

        # 빈 줄
        if not stripped:
            continue

        # 구분선
        if stripped == "---":
            blocks.append({"type": "hr"})
            continue

        # 헤더
        if stripped.startswith("# "):
            blocks.append({"type": "h1", "text": stripped[2:]})
        elif stripped.startswith("## "):
            blocks.append({"type": "h2", "text": stripped[3:]})
        elif stripped.startswith("### "):
            blocks.append({"type": "h3", "text": stripped[4:]})
        # 테이블 헤더/구분선 스킵
        elif stripped.startswith("|") and "---" in stripped:
            continue
        # 테이블 행
        elif stripped.startswith("|"):
            cells = [c.strip() for c in stripped.split("|")[1:-1]]
            blocks.append({"type": "table_row", "cells": cells})
        # 리스트
        elif stripped.startswith("- "):
            blocks.append({"type": "bullet", "text": stripped[2:]})
        elif re.match(r"^\d+\.\s", stripped):
            blocks.append({"type": "numbered", "text": re.sub(r"^\d+\.\s", "", stripped)})
        # 인용문
        elif stripped.startswith("> "):
            blocks.append({"type": "quote", "text": stripped[2:]})
        else:
            blocks.append({"type": "para", "text": stripped})

    return blocks


def create_word(blocks: list[dict], output_path: str, title: str):
    """블록 리스트를 Word 문서로 변환"""
    doc = Document()

    # 기본 스타일 폰트를 맑은 고딕으로
    style = doc.styles["Normal"]
    font = style.font
    font.name = "맑은 고딕"
    font.size = Pt(10)

    # 제목
    p = doc.add_heading(title, level=0)
    for run in p.runs:
        run.font.name = "맑은 고딕"

    table_rows_buf = []

    def flush_table():
        nonlocal table_rows_buf
        if not table_rows_buf:
            return
        cols = len(table_rows_buf[0])
        table = doc.add_table(rows=len(table_rows_buf), cols=cols)
        table.style = "Light Grid Accent 1"
        for i, row_cells in enumerate(table_rows_buf):
            for j, cell_text in enumerate(row_cells):
                if j < cols:
                    cell = table.cell(i, j)
                    cell.text = cell_text
                    for paragraph in cell.paragraphs:
                        for run in paragraph.runs:
                            run.font.name = "맑은 고딕"
                            run.font.size = Pt(9)
        doc.add_paragraph()
        table_rows_buf = []

    for block in blocks:
        if block["type"] == "table_row":
            table_rows_buf.append(block["cells"])
            continue
        else:
            flush_table()

        if block["type"] == "h1":
            p = doc.add_heading(block["text"], level=1)
            for run in p.runs:
                run.font.name = "맑은 고딕"
        elif block["type"] == "h2":
            p = doc.add_heading(block["text"], level=2)
            for run in p.runs:
                run.font.name = "맑은 고딕"
        elif block["type"] == "h3":
            p = doc.add_heading(block["text"], level=3)
            for run in p.runs:
                run.font.name = "맑은 고딕"
        elif block["type"] == "para":
            p = doc.add_paragraph(block["text"])
            for run in p.runs:
                run.font.name = "맑은 고딕"
        elif block["type"] == "bullet":
            p = doc.add_paragraph(block["text"], style="List Bullet")
            for run in p.runs:
                run.font.name = "맑은 고딕"
        elif block["type"] == "numbered":
            p = doc.add_paragraph(block["text"], style="List Number")
            for run in p.runs:
                run.font.name = "맑은 고딕"
        elif block["type"] == "quote":
            p = doc.add_paragraph(block["text"])
            p.style = doc.styles["Intense Quote"] if "Intense Quote" in [s.name for s in doc.styles] else doc.styles["Normal"]
            for run in p.runs:
                run.font.name = "맑은 고딕"
                run.font.italic = True
        elif block["type"] == "code":
            p = doc.add_paragraph()
            run = p.add_run(block["text"])
            run.font.name = "Consolas"
            run.font.size = Pt(8)
            p.paragraph_format.left_indent = Inches(0.5)
        elif block["type"] == "hr":
            p = doc.add_paragraph("─" * 60)
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            for run in p.runs:
                run.font.color.rgb = RGBColor(180, 180, 180)

    flush_table()
    doc.save(output_path)
    print(f"Word 저장: {output_path}")


def create_pdf(blocks: list[dict], output_path: str, title: str):
    """블록 리스트를 PDF로 변환 (한글 지원)"""
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)

    # 한글 폰트 등록
    pdf.add_font("malgun", "", FONT_PATH)
    pdf.add_font("malgun", "B", FONT_BOLD_PATH)

    pdf.add_page()

    # 제목
    pdf.set_font("malgun", "B", 18)
    pdf.multi_cell(0, 12, title, align="C")
    pdf.ln(8)

    table_rows_buf = []

    def flush_table():
        nonlocal table_rows_buf
        if not table_rows_buf:
            return
        cols = len(table_rows_buf[0])
        col_width = (pdf.w - 20) / cols

        for i, row_cells in enumerate(table_rows_buf):
            if i == 0:
                pdf.set_font("malgun", "B", 8)
            else:
                pdf.set_font("malgun", "", 8)

            row_height = 7
            x_start = pdf.get_x()
            y_start = pdf.get_y()

            for j, cell_text in enumerate(row_cells):
                if j < cols:
                    pdf.set_xy(x_start + j * col_width, y_start)
                    pdf.cell(col_width, row_height, cell_text[:40], border=1)

            pdf.ln(row_height)

        pdf.ln(4)
        table_rows_buf = []

    for block in blocks:
        if block["type"] == "table_row":
            table_rows_buf.append(block["cells"])
            continue
        else:
            flush_table()

        if block["type"] == "h1":
            pdf.ln(6)
            pdf.set_font("malgun", "B", 16)
            pdf.multi_cell(0, 10, block["text"])
            pdf.ln(4)
        elif block["type"] == "h2":
            pdf.ln(4)
            pdf.set_font("malgun", "B", 13)
            pdf.multi_cell(0, 8, block["text"])
            pdf.ln(3)
        elif block["type"] == "h3":
            pdf.ln(3)
            pdf.set_font("malgun", "B", 11)
            pdf.multi_cell(0, 7, block["text"])
            pdf.ln(2)
        elif block["type"] == "para":
            pdf.set_font("malgun", "", 10)
            # ** 볼드 처리 제거 (텍스트만 추출)
            text = re.sub(r"\*\*(.*?)\*\*", r"\1", block["text"])
            pdf.multi_cell(0, 6, text)
            pdf.ln(2)
        elif block["type"] == "bullet":
            pdf.set_font("malgun", "", 10)
            text = re.sub(r"\*\*(.*?)\*\*", r"\1", block["text"])
            pdf.cell(8)
            pdf.multi_cell(0, 6, f"• {text}")
            pdf.ln(1)
        elif block["type"] == "numbered":
            pdf.set_font("malgun", "", 10)
            text = re.sub(r"\*\*(.*?)\*\*", r"\1", block["text"])
            pdf.cell(8)
            pdf.multi_cell(0, 6, f"  {text}")
            pdf.ln(1)
        elif block["type"] == "quote":
            pdf.set_font("malgun", "", 9)
            text = re.sub(r"\*\*(.*?)\*\*", r"\1", block["text"])
            pdf.cell(10)
            pdf.multi_cell(0, 6, f"  {text}")
            pdf.ln(2)
        elif block["type"] == "code":
            pdf.set_font("malgun", "", 8)
            for code_line in block["text"].split("\n"):
                pdf.cell(10)
                pdf.cell(0, 5, code_line[:100])
                pdf.ln(5)
            pdf.ln(3)
        elif block["type"] == "hr":
            pdf.ln(3)
            pdf.set_draw_color(180, 180, 180)
            pdf.line(10, pdf.get_y(), pdf.w - 10, pdf.get_y())
            pdf.ln(5)

    flush_table()
    pdf.output(output_path)
    print(f"PDF 저장: {output_path}")


def convert_file(md_path: str, base_name: str, title: str):
    """MD 파일을 Word + PDF로 변환"""
    with open(md_path, encoding="utf-8") as f:
        md_text = f.read()

    blocks = parse_md_lines(md_text)

    word_path = str(OUTPUT_DIR / f"{base_name}.docx")
    pdf_path = str(OUTPUT_DIR / f"{base_name}.pdf")

    create_word(blocks, word_path, title)
    create_pdf(blocks, pdf_path, title)


if __name__ == "__main__":
    convert_file(
        str(BASE_DIR / "공모전_제안서.md"),
        "공모전_제안서",
        "AI 기반 주식 정보 디지털 전환 플랫폼",
    )
    convert_file(
        str(BASE_DIR / "팀원_설명서.md"),
        "팀원_설명서",
        "텔레그램 주식 AI 요약 봇 - 팀원 설명서",
    )
    print("\n변환 완료!")
