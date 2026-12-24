# خريطة الشاشة الجاية: التحويلات ثم الجرد (المرحلة 8)

> **اقرا الملف ده و[PROJECT_STATUS.md](../../PROJECT_STATUS.md) بس، وابدأ.** أي دالة تحتاجها: `sed -n` على سطورها لوحدها. ماتقراش `return_screen.py` ولا `sales_invoices_screen.py` ولا `cost_entry.py` كاملين.
> كل شاشة تخلص: الملف ده يتحدّث للي بعدها ويفضل أقل من 6 كيلوبايت.

## المشترك الجاهز: `app/ui/common/cost_entry.py` (`CostEntryMixin`)
الشاشة بتورثه، وتنادي `_init_costs()` قبل البناء، وتحط `_make_cost_panel()` و`_make_cost_fields()`.

| الشاشة بتكتب | معناه |
|---|---|
| `COST_KEY` · `GOODS_IN` | اسم السعر على السطر · البضاعة داخلة (كل الأسعار ومن غير منع) |
| `_cost_rows(place)` · `_cost_rows_many(places)` | أسعار (الصنف، المخزن، النوع) من الخدمة |
| `_entry_unchanged` · `_select_row` · `_info_text` | السطر المفتوح زي ما هو · فتح سطر · سطر المعلومات |
| `_linked_cost` | لو السعر من مستند تاني ومقفول |

| الجاهز | بيعمل إيه |
|---|---|
| `_load_costs(cost=)` · `_reload_costs()` · `_recount()` | تحميل اللوحة · التاريخ اتغيّر · السطور اتغيّرت (من غير استعلام) |
| `_entry_cost(line)` · `_over_text` · `_after_text(unit)` | سعر السطر بعد فحص رصيده · رسالة التخطي · الرصيد بعد الكمية |
| `_fill_costs(rows, drop_finished=)` · `_fill_missing_costs` · `_go_missing` | الوحيد بيتحط (`False` = السيرفر واقع) · الناقص |
| `_cost_settled()` قبل الحفظ والترحيل | السعر الظاهر = اللي هيتسجّل |
| `_sync_cost_visibility` · `_cost_cell` · `_export_rows` · `_cost_guard` | الصلاحية والعمود والإكسل |
| `_fit_columns(False/True)` حوالين ملء الجدول · `_tint_rows` | السرعة · لون السطر المفتوح |

الصلاحيات: الخدمة تورث `CostAccess` (`app/services/cost_access.py`). **`require_any(view, create, edit)` = العرض ومعاه إضافة أو تعديل** (أول واحدة إجبارية).

## 1) التحويلات: `stock_transfers_screen.py` (871 سطر، تتقرا)
- الخدمة جاهزة: `cost_choices(item_id, from_warehouse_id, to_warehouse_id, from_kind, to_kind, transfer_date)` سطر 150 · اسم السعر `layer_cost` · `review` سطر 270 · بين مخزنين وهميين مفيش سعر (`_costless` سطر 250) · من وهمي لحقيقي البضاعة داخلة: كل الأسعار ومن غير منع (`GOODS_IN` بيتغيّر حسب المخزنين).
- `can_negative` سطر 147 ومفيش `can_pick_cost` ← `CostAccess`.
- **الفرق عن اللي فات:** الأصناف بتتكتب جوه الجدول نفسه (`_add_line` 408 · `_on_item` 447 · `_line_rows` 458)، ومفيش كارت «إضافة صنف». القرار الأول: كارت «إضافة صنف» باللوحة زي باقي الشاشات (الاقتراح)، ولا خانة سعر في الجدول.
- يتشال: `LINE_HEADERS` سطر 61 و«التكلفة بالمتوسط لوحدها» سطر 203 · `setProperty("layer_cost")` سطور 417 و451 و455 و463 (كانت مؤقتة).
- من مراجعة المرحلة 5: مراجعة تحويل فاتورة ↔ بيان بتقارن برصيد الشركة النهارده، والترحيل برصيد يوم التحويل.
- الاختبارات: `tests/test_stock_transfers.py` (الـ helpers من سطر 43 لـ 122).

## 2) الجرد: `stock_counts_screen.py` (1,384 سطر) — 10 نماذج الأول لنافذة توزيع الفرق
- الخدمة: `cost_choices(item_id, stock_kind, warehouse_id, count_date)` سطر 363 · السطر بسعر واحد `unit_cost` أو توزيع `costs = [{"cost", "qty"}]`.
- في الشاشة: `_update_row` 698 · `_line_data` 943 · `_reload_sheet` 578 · «نافذة التوزيع» مكانها سطر 848.

## مشاكل طلعت في كل شاشة لحد دلوقتي (اختبار لكل واحدة)
تغيير المخزن أو النوع أو التاريخ والسطر مفتوح · السيرفر واقع (تحميل الأسعار · «تحديث») · ساب خانة السعر من غير Enter · صنف أو مخزن موقوف على مستند قديم · صنف اتسجّل من جهاز تاني · اللي بيرحّل من غير ما يشوف السعر · السعر في الرسايل والإكسل بعد سحب الصلاحية · مستند مرحّل رصيده خلص · نص مقصوص على 1366×700.

مثال للاختبارات: `grep -n "^def test" tests/test_purchase_return_costs_screen.py`، وبعدها الاختبار المطلوب بس.
