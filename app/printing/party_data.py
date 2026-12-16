"""تجهيز بيانات طباعة الأطراف من نتيجة خدمة الكشف، بلا استعلامات أو إعادة حساب للرصيد."""

from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class PartyLayout:
    code_key: str
    party: str
    all_title: str
    detail_title: str
    invoice: str
    return_doc: str
    negative_single: str
    negative_all: str
    cash_title: str
    returns_label: str
    manual_label: str
    filtered_note: str
    cheque_action: str
    cheque_label: Callable[[dict, str], str]
    negative_total: str = ""


@dataclass(frozen=True)
class StatementData:
    rows: list[dict]
    party_name: str
    filters: str
    count: str
    note: str


def _filters(result, project):
    parts = ["الأرصدة بالجنيه", "شامل المسودات" if result["include_drafts"] else "الحركات المرحّلة فقط"]
    if result["currency"]:
        parts.append(f"عملة الحركة {result['currency']}")
    parts.append(f"أمر التوريد \u200e{project}\u200e" if project else "كل أوامر التوريد")
    source = result["source_type"]
    if source:
        kind = next((x["type_name"] for x in result["by_type"] if x["source_type"] == source), source)
        parts.append(f"نوع المستند {kind}")
    if result["search"]:
        parts.append(f"بحث «{result['search']}»")
    if result["filtered"]:
        parts.append("الفلتر للعرض فقط، والأرصدة والإجماليات لكامل الفترة")
    return "   •   ".join(parts)


def _cash_note(result, rows, layout):
    if result["filtered"]:
        # سطور العرض بعد البحث أو فلتر النوع لا تكفي لتفصيل إجمالي الفترة.
        return layout.filtered_note
    returns = sum(r["cash"] for r in rows if r["source_type"] == layout.return_doc)
    manual = sum(r["cash"] for r in rows if r["source_type"] == "manual")
    if not returns and not manual:
        return ""
    parts = [f"{result['cash'] - returns - manual:,.2f} جنيه نقدًا"]
    if returns:
        parts.append(f"{returns:,.2f} جنيه {layout.returns_label}")
    if manual:
        parts.append(f"{manual:,.2f} جنيه {layout.manual_label}")
    return f"عمود «{layout.cash_title}» يجمع " + " و".join(parts) + "، حسب طريقة عرض الكشف التفصيلي."


def _cheque_note(result, layout):
    cheques = result["cheques"]
    if not cheques:
        return ""
    descriptions = []
    for ch in cheques[:5]:
        owner = f" ({ch['holder_name']})" if result["is_all"] else ""
        descriptions.append(layout.cheque_label(ch, owner))
    if len(cheques) == 1:
        return descriptions[0] + f". خُصمت قيمته من الرصيد يوم {layout.cheque_action}."
    if len(cheques) > 5:
        descriptions.append(f"و{len(cheques) - 5} أخرى")
    return ("   •   ".join(descriptions)
            + f". إجمالي الشيكات {result['cheques_total']:,.2f} جنيه. خُصمت قيمتها من الرصيد يوم {layout.cheque_action}.")


def prepare_statement(result, layout: PartyLayout, detail: bool, project: str) -> StatementData:
    rows = [r for r in result["rows"] if r["kind"] == "line"]
    holder = result["holder"]
    name = f"{holder['name']}   /   \u200e{holder['code']}\u200e" if holder else layout.all_title
    count = f"{result['shown']:,} من {result['lines']:,} حركة" if result["filtered"] else f"{result['lines']:,} حركة"
    invoices = {r["entry_id"] for r in rows if r["source_type"] == layout.invoice}
    projects = {r["project_code"] for r in rows if r["project_code"]}
    if invoices:
        count += f"   /   فواتير {len(invoices)}"
    if projects:
        count += f"   /   أوامر توريد {len(projects)}"
    note = _cash_note(result, rows, layout) if detail else _cheque_note(result, layout)
    return StatementData(rows, name, _filters(result, project), count, note)
