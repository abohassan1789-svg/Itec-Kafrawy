# خريطة الشاشة الجاية: الجرد (آخر شاشات المرحلة 8)

> **اقرا الملف ده بس، وابدأ** (آخر حالة في أول [CLAUDE.md](../../CLAUDE.md)، وبيتحمّل لوحده). أي دالة تحتاجها: `sed -n` على سطورها لوحدها. ماتقراش `return_screen.py` ولا `sales_invoices_screen.py` ولا `cost_entry.py` كاملين.
> كل شاشة تخلص: الملف ده يتحدّث للي بعدها ويفضل أقل من 6 كيلوبايت.

## المشترك الجاهز: `app/ui/common/cost_entry.py` (`CostEntryMixin`) فوق `line_entry.py` (`LineEntryMixin`)
الشاشة بتورث `CostEntryMixin`، وتنادي `_init_costs()` قبل البناء، وتحط `_make_cost_panel()` و`_make_cost_fields()` (و`_make_kind_field()` لو النوع على السطر).

| الشاشة بتكتب | معناه |
|---|---|
| `COST_KEY` · `GOODS_IN` · `MERGE_KEYS` · `ADD_TEXT` | اسم السعر على السطر · البضاعة داخلة · السطر اللي بيتجمّع · نص الزرار |
| `_cost_rows(place)` · `_cost_rows_many(places)` | أسعار (الصنف، المخزن، النوع) من الخدمة |
| `_entry` · `_entry_unchanged` · `_select_row` · `clear_entry` · `_info_text` · `_show_lines` | السطر المكتوب والمفتوح والجدول |
| `_place` · `_entry_place` · `_has_stock` · `_panel_caption` | لو رصيد السطور من رأس المستند (زي التحويلات) |
| `_search_dialog` (`DocumentSearchDialog`) · `_document_label` | «🔍 بحث» والإكسل |

| الجاهز | بيعمل إيه |
|---|---|
| `_load_costs(cost=)` · `_reload_costs()` · `_recount()` | تحميل اللوحة · التاريخ اتغيّر · السطور اتغيّرت (من غير استعلام) |
| `_entry_cost(line)` · `_over_text` · `_after_text(unit)` | سعر السطر بعد فحص رصيده · رسالة التخطي · الرصيد بعد الكمية |
| `_fill_costs(rows, drop_finished=)` · `_fill_missing_costs` · `_go_missing` | الوحيد بيتحط (`False` = السيرفر واقع) · الناقص |
| `_cost_settled()` قبل الحفظ والترحيل | السعر الظاهر = اللي هيتسجّل |
| `_recheck_costs(rows)` · `_tell_changed_costs` · `_open_cost()` | المكان اتغيّر · سعر السطر المفتوح لو الكارت لسه على صنفه |
| `_sync_cost_visibility` · `_cost_cell` · `export_excel` | الصلاحية والعمود والإكسل |
| `_fit_columns(False/True)` حوالين ملء الجدول · `_tint_rows` | السرعة · لون السطر المفتوح |

الصلاحيات: الخدمة تورث `CostAccess` (`app/services/cost_access.py`). **`require_any(view, create, edit)` = العرض ومعاه إضافة أو تعديل** (أول واحدة إجبارية).

## الجرد: `stock_counts_screen.py` (1,384 سطر) — 10 نماذج الأول لنافذة توزيع الفرق
- الخدمة: `cost_choices(item_id, stock_kind, warehouse_id, count_date)` سطر 363 · السطر بسعر واحد `unit_cost` أو توزيع `costs = [{"cost", "qty"}]`.
- في الشاشة: `_update_row` 698 · `_line_data` 943 · `_reload_sheet` 578 · «نافذة التوزيع» مكانها سطر 848.

## مشاكل طلعت في كل شاشة لحد دلوقتي (اختبار لكل واحدة)
تغيير المخزن أو النوع أو التاريخ والسطر مفتوح · السيرفر واقع (تحميل الأسعار · «تحديث») · ساب خانة السعر من غير Enter · صنف أو مخزن موقوف على مستند قديم · صنف اتسجّل من جهاز تاني · اللي بيرحّل من غير ما يشوف السعر · السعر في الرسايل والإكسل بعد سحب الصلاحية · مستند مرحّل رصيده خلص · نص مقصوص على 1366×700 · سعر صنف على صنف تاني في الكارت · السعر في رسايل الرفض (الكتابة جوه `with self._writing() as tx` من `CostAccess`) · المراجعة غير كلام الحفظ أو الترحيل (صنف موقوف، حركة بعد التاريخ، معامل وحدة اتغيّر) · استعلام لكل سطر.
سكريبت القياس: رسايل الشاشة (`messages.info`) بتوقفه، سكّتها.

مثال للاختبارات: `grep -n "^def test" tests/test_purchase_return_costs_screen.py`، وبعدها الاختبار المطلوب بس.
