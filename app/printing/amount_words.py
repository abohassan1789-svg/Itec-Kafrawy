"""Arabic wording for invoice amounts. The numeric currency fields are stored to two places."""

_SMALL = ("صفر", "واحد", "اثنان", "ثلاثة", "أربعة", "خمسة", "ستة", "سبعة", "ثمانية", "تسعة",
          "عشرة", "أحد عشر", "اثنا عشر")
_TENS = ("", "", "عشرون", "ثلاثون", "أربعون", "خمسون", "ستون", "سبعون", "ثمانون", "تسعون")
_HUNDREDS = ("", "مائة", "مائتان", "ثلاثمائة", "أربعمائة", "خمسمائة", "ستمائة", "سبعمائة", "ثمانمائة", "تسعمائة")
_SCALES = (None, ("ألف", "ألفان", "آلاف"), ("مليون", "مليونان", "ملايين"),
           ("مليار", "ملياران", "مليارات"), ("تريليون", "تريليونان", "تريليونات"),
           ("كوادريليون", "كوادريليونان", "كوادريليونات"))


def _group(n):
    if n < 13:
        return _SMALL[n]
    if n < 20:
        return _SMALL[n-10] + " عشر"
    hundreds, rest = divmod(n, 100)
    if hundreds:
        return _HUNDREDS[hundreds] + (" و" + _group(rest) if rest else "")
    tens, units = divmod(rest, 10)
    return (_SMALL[units] + " و" if units else "") + _TENS[tens]


def amount_words(amount):
    """Currency is printed separately so custom currency names need no grammatical inflection."""
    whole, cents = divmod(int(amount * 100), 100)
    groups = []
    for scale in _SCALES:
        whole, n = divmod(whole, 1000)
        if not n:
            continue
        if not scale:
            groups.append(_group(n))
        elif n <= 2:
            groups.append(scale[n-1])
        else:
            prefix = "مائتا" if n == 200 else _group(n)
            groups.append(prefix + " " + scale[2 if n <= 10 else 0])
    words = " و".join(reversed(groups)) or "صفر"
    if cents:
        words += " و" + _group(cents) + " من مائة"
    return "فقط " + words + " لا غير"
