"""مراجعة شكل الدليل: إكسل نفسه بيصدّر شيتات مختارة PDF، وبعدين صور PNG للمراجعة.

التشغيل: py -3.11 docs/guide/preview.py <رقم_الشيت أو اسمه> ...   (الصور في docs/guide/preview/)
"""
from __future__ import annotations

import sys
from pathlib import Path

import fitz
import win32com.client

HERE = Path(__file__).resolve().parent
BOOK = HERE / "دليل_الاستخدام.xlsx"
OUT = HERE / "preview"


def main(wanted):
    OUT.mkdir(exist_ok=True)
    excel = win32com.client.DispatchEx("Excel.Application")
    excel.Visible = False
    excel.DisplayAlerts = False
    try:
        wb = excel.Workbooks.Open(str(BOOK), ReadOnly=True)
        for want in wanted:
            ws = wb.Worksheets(int(want)) if want.isdigit() else wb.Worksheets(want)
            ws.PageSetup.Zoom = False
            ws.PageSetup.FitToPagesWide = 1
            ws.PageSetup.FitToPagesTall = False
            pdf = OUT / f"{ws.Index:02d}.pdf"
            ws.ExportAsFixedFormat(0, str(pdf))
            doc = fitz.open(pdf)
            for i, page in enumerate(doc):
                page.get_pixmap(dpi=80).save(OUT / f"{ws.Index:02d}_{i + 1}.png")
            print(ws.Index, ws.Name, len(doc), "صفحة")
            doc.close()
        wb.Close(False)
    finally:
        excel.Quit()


if __name__ == "__main__":
    main(sys.argv[1:])
