"""شعار واحد لكل عملية طباعة أو معاينة، من قاعدة الشركة المتصلة فقط."""

from io import BytesIO

from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from app.services.company_service import CompanyService
from app.services.errors import BusinessError


class CompanyLogo:
    def __init__(self, company: CompanyService) -> None:
        data, _ = company.get_logo()
        if not data:
            raise BusinessError("شعار الشركة غير موجود في قاعدة البيانات. تعذّرت المعاينة والطباعة.")
        try:
            with Image.open(BytesIO(data)) as source:
                self._image = ImageReader(source.convert("RGBA"))
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            raise BusinessError("تعذّرت قراءة صورة شعار الشركة المحفوظة في قاعدة البيانات.") from exc

    def draw(self, pdf: Canvas, left: float, top: float, width: float, height: float) -> None:
        pdf.drawImage(self._image, left, top - height, width, height,
                      mask="auto", preserveAspectRatio=True, anchor="c")
