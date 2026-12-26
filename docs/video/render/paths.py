"""فين بيتحط ناتج التصوير. ``NO_LOGO=1`` = نسخة من غير شعار ITEC في ``nologo/`` لوحدها ← النسخة الأصلية تفضل زي ما هي."""
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
NO_LOGO = os.environ.get("NO_LOGO") == "1"
WORK = HERE / "nologo" if NO_LOGO else HERE          # shots/ و steps/ و out/ (الصوت والتوقيت والموسيقى مشتركين)
