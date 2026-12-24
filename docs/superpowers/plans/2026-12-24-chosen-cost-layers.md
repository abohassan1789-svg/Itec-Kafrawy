# البيع بسعر التكلفة المختار (زي الأكسس) — خطة المراحل

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** المستخدم يختار سعر تكلفة عليه رصيد في كل خروج بضاعة، وتكلفة البضاعة المباعة والمخزون والربح يمشوا عليه بدل المتوسط المرجّح.

**Architecture:** دفتر المخزون (`StockLedgerService`) يفضل المكان الوحيد اللي بيكتب الحركات. كل حركة بتتسجّل على «طبقة» = (الصنف + فاتورة/بيان + سعر التكلفة)، وجدول `inv.stock_layers` فيه رصيد كل طبقة في كل مخزن. المستند بيبعت التكلفة المختارة، والمحرك بيتأكد من رصيدها جوه قفل الصنف. **طريقة المتوسط بتفضل شغالة في الكود**، ومفتاح واحد في القاعدة (`average` / `chosen`) بيختار الطريقة.

**Tech Stack:** Python 3.11 · PySide6 · psycopg 3 · PostgreSQL 18 · pytest.

**Spec:** القسم «1. المطلوب» و«2. القرارات» في الملف ده (اتفاق الشات 2026-12-24).

---

## 1. المطلوب (كلام المستخدم 2026-12-24)

- «الفكرة بتاعت أكسس أنا عايزها بالظبط زيها»: الصنف ← سعر التكلفة ← رصيد السعر ده ← سعر البيع ← الكمية.
- القايمة فيها الأسعار اللي عليها رصيد بس، «حتى لو الصنف عليه 100 سعر». السعر اللي رصيده صفر مابيظهرش.
- اخترت 100 وبعت 10 ← تكلفة البضاعة المباعة 1,000. المتوسط مالوش دخل.
- الرصيد بيتحدّث مع البيع والشراء ومرتجع البيع ومرتجع المشتريات. مرتجع البيع من فاتورة بيرجع لنفس تكلفتها.
- البيانات تتنقل من جديد من نسخة أكسس محدّثة هيرفعها المستخدم.
- «شغل المتوسط اعمله كومنت، عشان لو قلت لك ارجع بالحساب المتوسط تاني ما ياخدش وقت» ← كود المتوسط مابيتمسحش. **بمفتاح بدل الكومنت**: الكود المتعلّق مابيتجرّبش وبيبوظ مع أول تعديل بعده، أما بالمفتاح فاختبارات المتوسط بتفضل شغالة مع كل مرحلة.

**اللي بيتغيّر:** قرار «متوسط مرجّح مستمر» (2026-11-07 و2026-11-28) بيبقى الطريقة الاحتياطية.

## 2. القرارات (ردود المستخدم 2026-12-24)

| # | السؤال | القرار |
|---|---|---|
| ق1 | نوع البضاعة (فاتورة / بيان) | **لكل صنف لوحده** زي الأكسس: خانة على السطر بتبدأ بنوع الفاتورة وتتغيّر. ض.ق.م تفضل على نوع الفاتورة |
| ق2 | بيع أكتر من رصيد التكلفة المختارة | **يسمح بصلاحية** «من غير رصيد» الموجودة (كانت توصيتنا المنع). من غيرها ممنوع. رصيد التكلفة دي بيبقى بالسالب لحد ما يدخل شراء **بنفس السعر**، والشراء بسعر تاني مابيغطّيهوش |
| ق3 | مين يشوف أسعار التكلفة | **كل اللي بيبيع**، والربح يفضل بصلاحية «إظهار التكلفة والربح» |
| ق4 | فرق الجرد على أنهي تكلفة | **المستخدم يختار**، وممكن يقسّم الفرق على أكتر من تكلفة. العدّ للصنف كله زي دلوقتي |

**نتيجة ق2 (بالاقتراح):** القايمة بتعرض اللي عليه رصيد بس للكل. الصنف اللي مالوش أي رصيد: اللي معاه الصلاحية بيظهرله آخر سعر شراء للصنف عشان يقدر يبيع. والتكاليف اللي بالسالب ليها كشف بيتراجع، وتتقفل بتسوية جرد.

## 3. ملاحظات من فحص البيانات (نسخة الأكسس 25-06-2026)

- 7,955 سطر بيع: 7,555 (95%) تكلفتهم مطابقة لسعر دخل فعلاً · 40 الفرق أقل من قرش · 290 الصنف ليه أسعار تانية · 26 مالوش أي سعر · 44 صنفهم ممسوح.
- 184 من 276 سطر مرتجع بيع تكلفتهم مطابقة.
- 463 سعر تكلفة رصيده بالسالب، و1,835 موجب. أكبر عدد أسعار لصنف واحد 14.
- 14 سطر شراء بسعر سالب (خصم): تكلفة الشراء عندنا بعد الخصم، فالسعر المختار لازم يتحوّل للتكلفة بعد الخصم.

## Global Constraints

- المفتاح الافتراضي `average`. كل مرحلة بتدخل على `main` المحلي أول ما تتراجع، و**DBITEC بتفضل بنفس شكلها وأرقامها** لحد مرحلة التشغيل. سكريبتات الجزء الأول بتضيف جداول وأعمدة بس، ومابتغيّرش بيانات.
- التجربة بالطريقة الجديدة على `itec_trial` بس. مفيش push غير لما المستخدم يقول.
- **ممنوع مسح كود المتوسط أو اختباراته.** كل اختبارات المتوسط الحالية لازم تنجح من غير تعديل بعد كل مرحلة، واختبارات الطريقة الجديدة في ملفات أو دوال لوحدها.
- الفرق بين الطريقتين في مكانين بس: المحرك (الحساب) و`uses_chosen_cost()` (الشاشة تظهر خانة التكلفة ولا لأ).
- SQL في الـ Repository بس · نصوص الشاشات الجديدة بالفصحى · الأسماء إنجليزي snake_case.
- الرصيد بيتفحص جوه قفل الصنف (`FOR NO KEY UPDATE`) في نفس الـ transaction، ومع كل مستند اختبار بجهازين.
- سعر التكلفة `numeric(18,6)` بالجنيه للوحدة الأساسية، بعد الخصم وقبل ض.ق.م.
- كل مرحلة: اختبارات ← قياس على `erp_perf_test` لو ليها علاقة بحجم البيانات ← عرض على المستخدم ← وقوف للمراجعة.

## Review Focus

1. إلغاء ترحيل شراء (أو تغيير سعره) واتباع منه ← يترفض برسالة فيها الصنف والتكلفة والناقص (المرحلة 2).
2. سطرين في نفس الفاتورة على نفس التكلفة ومجموعهم أكبر من الرصيد ← يترفض من غير صلاحية «من غير رصيد» (المرحلة 3).
3. بيع بتاريخ قديم والتكلفة اتصرفت بعده ← المتاح = أقل رصيد من اليوم ده لقدّام (المرحلة 1).
4. مسودة اتحفظت بتكلفة، وجهاز تاني باع رصيدها قبل الترحيل ← الترحيل يترفض والمسودة تفضل (المرحلة 3).
5. فاتورة بالدستة أو الكرتونة ← التكلفة للوحدة الأساسية، والرصيد يتقارن بالكمية × المعامل (المرحلة 3).

## خريطة الملفات

| الملف | الدور |
|---|---|
| `app/database/migrations/0079_stock_layers.sql` | جديد: الطبقات وأوضاع الحركة |
| `app/repositories/stock_layer_repository.py` | جديد: قراية أرصدة التكلفة |
| `app/services/stock_ledger_service.py` · `app/repositories/stock_ledger_repository.py` | المحرك بالطريقتين: المتوسط زي ما هو، والتكلفة المختارة جنبه |
| `app/ui/common/cost_combo.py` | جديد: قايمة سعر التكلفة المشتركة بين الشاشات |
| خدمات وشاشات: `sales_invoice` · `sales_return` · `purchase_return` · `stock_transfer` · `stock_count` | بتبعت التكلفة المختارة |
| `stock_valuation` · `warehouse_balances` · `stagnant_items` (repositories) | القيمة من الطبقات |
| `app/services/access_import_docs.py` · `access_import_stock.py` | نقل `price5` ونوع السطر |

---

# الجزء الأول: البرنامج

### المرحلة 0: مكان آمن للتجربة

**Files:** Create `app/tools/trial_db.py` · Test `tests/test_trial_db.py`

**Interfaces — Produces:** `py -3.11 -m app.tools.trial_db create` (نسخة من DBITEC لـ `itec_trial`، قراية بس من الأصل) · `py -3.11 -m app.tools.trial_db run` (يفتح البرنامج على `itec_trial`، والعنوان مكتوب فيه «نسخة تجربة») · `trial_settings() -> Settings`

- [ ] اختبار: `trial_settings().db_name == "itec_trial"`، و`create` بيرفض لو اسم الهدف `DBITEC`.
- [ ] تنفيذ بنفس طريقة الحماية في `perf_tests/common.py` (أي اتصال بقاعدة تانية ← خطأ).
- [ ] تشغيل `pytest tests/test_trial_db.py` ← ينجح، وcommit.

### المرحلة 1: جدول أرصدة التكلفة

**Files:** Create `0079_stock_layers.sql`, `stock_layer_repository.py` · Test `tests/test_stock_layers.py`

**Interfaces — Produces:**
- جدول `inv.stock_layers (item_id, warehouse_id, stock_kind, cost numeric(18,6), qty numeric(18,6), PRIMARY KEY (item_id, warehouse_id, stock_kind, cost))` من غير الوهمي وبنود الصفر، وفهرس على `warehouse_id`.
- عمود `inv.stock_movements.layer_cost numeric(18,6)` (NULL للوهمي بس)، وفهرس `(item_id, stock_kind, layer_cost, movement_date)`.
- وضع حركة جديد `layer` (خارج بتكلفة مختارة) جنب الأوضاع الحالية كلها.
- المفتاح: `inv.costing_settings (id = 1, method varchar(10) NOT NULL DEFAULT 'average' CHECK (method IN ('average', 'chosen')), row_version, updated_at, updated_by)` · `StockLayerRepository.method(ex=None) -> str`.
- `StockLayerRepository.layers(item_id: int, warehouse_id: int, stock_kind: str, on_date: date | None = None, ex=None) -> list[dict]` = `[{"cost", "qty"}]` الموجب بس، من الأرخص للأغلى. بتاريخ: أقل رصيد من اليوم ده لقدّام.

- [ ] اختبارات: `test_layers_hide_zero_balance` (100×5 و200×12 و105×0 ← `[(100, 5), (200, 12)]`) · `test_layers_split_by_warehouse_and_kind` · `test_layers_on_old_date_use_lowest_later_balance` (شراء 10 يوم 1، بيع 7 يوم 10 ← المتاح يوم 5 = 3) · `test_default_method_is_average`.
- [ ] تشغيلهم ← يفشلوا ← تنفيذ ← ينجحوا ← commit.

### المرحلة 2: المحرك بالتكلفة المختارة

**Files:** Modify `stock_ledger_service.py`, `stock_ledger_repository.py` · Test `tests/test_stock_ledger.py` (زي ما هو) و`tests/test_stock_ledger_chosen.py` (جديد)

**Interfaces:**
- Consumes: المرحلة 1.
- Produces: `StockLedgerService.uses_chosen_cost(ex=None) -> bool` · مع `chosen`: `StockLine.unit_cost` **إجباري لأي خارج حقيقي**، وإلا `BusinessError("… اختر سعر التكلفة.")` · `StockLedgerService.layers(item_id, warehouse_id, stock_kind, on_date=None, ex=None) -> list[dict]` · `allow_negative` زي دلوقتي لكن على مستوى التكلفة · عناصر `NegativeStockError.shortages` بتزيد `"cost": Decimal`.

**قواعد الحساب:** قيمة الخارج = `round(qty × cost, 2)`، وآخر خروج بيصفّر الطبقة بياخد قيمتها الباقية كلها. `kind_value_after` = مجموع الطبقات، و`avg_cost_after` بيفضل للعرض = القيمة ÷ الكمية. منطق «الناقص اللي بيتصلّح بالشراء الجاي» بيشتغل مع المتوسط بس. مع `average` الحركة اللي وضعها `layer` بتتحسب بالمتوسط، وتكلفتها المختارة بتفضل متسجّلة.

- [ ] اختبارات: `test_chosen_cost_is_cogs` (شراء 10×100 و5×115، بيع 10 بتكلفة 100 ← القيمة −1,000 والباقي 5 وقيمته 575) · `test_same_price_purchase_joins_layer` · `test_cannot_exceed_layer_even_if_other_layers_have_stock` · `test_permission_allows_negative_layer` (رصيد 5، بيع 8 بتكلفة 100 ← القيمة −800 والرصيد −3، ومابيظهرش في القايمة) · `test_same_price_purchase_closes_negative_layer` (شراء 10×100 بعدها ← 7) · `test_other_price_purchase_leaves_negative_layer` · `test_unpost_purchase_already_sold_is_blocked` (الرسالة فيها 100 والكمية الناقصة) · `test_last_issue_takes_remaining_cents` (3 × 33.333333) · `test_two_devices_sell_last_unit` (واحد بس ينجح) · `test_average_method_ignores_chosen_cost` (نفس البيع بالمتوسط ← −1,050).
- [ ] تشغيلهم ← يفشلوا ← تنفيذ ← `pytest tests/test_stock_ledger.py tests/test_stock_ledger_chosen.py tests/test_stock_layers.py tests/test_stock_documents_locking.py` ينجح ← commit.

### المرحلة 3: فاتورة البيع (من غير شاشة)

**Files:** Create `0080_sales_line_cost.sql` · Modify `sales_invoice_service.py`, `sales_invoice_repository.py`, `fake_dispatch_service.py` · Test `tests/test_sales_invoices.py`

**Interfaces — Produces:** `sales.sales_invoice_lines.stock_kind varchar(10) NOT NULL` (القديم = نوع فاتورته) و`layer_cost numeric(18,6)` (القديم فاضي) · سطر `save_draft` بياخد `"stock_kind"` و`"layer_cost"` · `SalesInvoiceService.cost_layers(item_id, warehouse_id, stock_kind, invoice_date) -> list[dict]` بصلاحية التسجيل (ق3).

- [ ] اختبارات: `test_post_books_chosen_cost` (قيد تكلفة المبيعات 1,000 والمخزون −1,000) · `test_draft_without_cost_saves_but_post_asks_for_it` · `test_two_lines_same_cost_are_summed` · `test_layer_sold_by_other_device_blocks_post_and_keeps_draft` · `test_box_unit_checks_base_quantity` (معامل 12) · `test_statement_goods_on_invoice_line` (ق1) · `test_fake_dispatch_converted_invoice_needs_cost` · `test_cost_list_visible_without_profit_permission` · `test_over_balance_needs_negative_permission` · `test_no_stock_item_offers_last_purchase_cost_with_permission`.
- [ ] يفشلوا ← تنفيذ ← `pytest tests/test_sales_invoices.py` ينجح ← commit.

### المرحلة 4: نماذج شاشة البيع

**Files:** Create `mockups/phase8/03_sales_chosen_cost.html`

- [ ] 3 نماذج تفاعلية ببيانات وهمية، كل نموذج في صفحة لوحده: مكان «نوع البضاعة» و«سعر التكلفة» ورصيده في «إضافة صنف» وفي الجدول. (الشاشة موجودة أصلاً، فـ 3 بدل 10.)
- [ ] **وقوف:** المستخدم يختار.

### المرحلة 5: شاشة فاتورة البيع

**Files:** Create `app/ui/common/cost_combo.py` · Modify `sales_invoices_screen.py` · Test `tests/test_sales_invoices.py`, `tests/test_cost_combo.py`

**Interfaces — Produces:** `CostCombo(QComboBox)`: `load(layers: list[dict], unit_name: str)` · `cost() -> Decimal | None` · `available() -> Decimal`. النص «100.00 — الرصيد 5 قطعة»، ولو سعرين متساويين في رقمين عشريين بيظهروا بكل الكسور.

- [ ] ترتيب الخانات: الصنف ← نوع البضاعة ← سعر التكلفة ← سعر البيع ← الكمية. لو فيه سعر واحد بس بيتختار لوحده.
- [ ] اختبارات: `test_combo_lists_only_stocked_costs` · `test_changing_kind_or_warehouse_reloads_costs` · `test_quantity_over_layer_shows_message` · `test_multi_pick_leaves_cost_empty_when_many` (اختيار أكتر من صنف: السطر اللي ليه كذا سعر يتعلّم لحد ما يتختار) · `test_average_method_hides_cost_fields` (الشاشة زي دلوقتي بالظبط).
- [ ] تنفيذ ← لقطة 1366×768 ← قياس فتح الشاشة وتحميل القايمة على `erp_perf_test` ← commit ← **وقوف للمراجعة على `itec_trial`**.

### المرحلة 6: مرتجع البيع

**Files:** Modify `sales_return_service.py`, `sales_return_repository.py`, `sales_returns_screen.py` · Test `tests/test_sales_returns.py`

- [ ] المربوط بفاتورة بيرجع لنفس تكلفة سطرها ونوع بضاعته. من غير فاتورة: المستخدم يختار من تكاليف الصنف (ومنها اللي رصيدها صفر)، والسعر إجباري.
- [ ] اختبارات: `test_linked_return_goes_back_to_same_layer` (رصيد 100 يرجع من 0 لـ 2 ويظهر في القايمة تاني) · `test_free_return_requires_cost`.
- [ ] تنفيذ ← ينجحوا ← commit ← وقوف.

### المرحلة 7: مرتجع المشتريات

**Files:** Modify `purchase_return_service.py`, `purchase_returns_screen.py` · Test `tests/test_purchase_returns.py`

- [ ] المربوط بفاتورة بينقص من تكلفة سطر الشراء. من غير فاتورة: اختيار من التكاليف اللي عليها رصيد. فرق سعر المرتجع عن التكلفة يفضل على 5206.
- [ ] اختبارات: `test_return_takes_from_purchase_layer` · `test_return_blocked_when_layer_sold` (اشترى 10 وباع 8، يرجّع 3 ← يترفض) · `test_return_price_difference_goes_to_5206`.
- [ ] تنفيذ ← ينجحوا ← commit ← وقوف.

### المرحلة 8: التحويلات

**Files:** Create `0081_transfer_line_cost.sql` · Modify `stock_transfer_service.py`, `stock_transfer_repository.py`, `stock_transfers_screen.py` · Test `tests/test_stock_transfers.py`

- [ ] السطر فيه سعر تكلفة، والبضاعة بتوصل المخزن أو النوع التاني بنفس السعر. من الوهمي للحقيقي: المستخدم يختار تكلفة الرجوع.
- [ ] اختبارات: `test_transfer_moves_layer_between_warehouses` (قيمة الشركة ماتتغيّرش) · `test_invoice_to_statement_keeps_cost` · `test_virtual_to_real_requires_cost`.
- [ ] تنفيذ ← ينجحوا ← commit ← وقوف.

### المرحلة 9: الجرد

**Files:** Create `0082_count_line_costs.sql` (جدول `inv.stock_count_line_costs (line_id, cost, qty)`) · Modify `stock_count_service.py`, `stock_count_repository.py`, `stock_counts_screen.py` · Test `tests/test_stock_counts.py`

- [ ] العدّ زي ما هو. الفرق بيتوزّع على تكلفة أو أكتر، ومجموع التوزيع لازم = الفرق. تكلفة رصيدها بالسالب تظهر في التوزيع عشان تتقفل. لو الصنف ليه سعر واحد بيتوزّع لوحده.
- [ ] اختبارات: `test_shortage_split_over_two_costs` · `test_split_must_equal_difference` · `test_single_cost_is_automatic` · `test_surplus_accepts_new_cost`.
- [ ] تنفيذ ← ينجحوا ← commit ← وقوف.

### المرحلة 10: التقارير

**Files:** Modify `stock_valuation_repository.py`, `warehouse_balances_repository.py`, `stagnant_items_repository.py`, `item_service.py`, ونص «بالمتوسط» في الشاشات والطباعة · Test ملفات اختبار التقارير دي

- [ ] مع `chosen`: قيمة المخزن الواحد = مجموع طبقاته (مش الكمية × متوسط الشركة). تقييم المخزون يعرض سطور التكاليف تحت الصنف.
- [ ] اختبار `test_warehouse_values_add_up_to_company_value`: مجموع المخازن = قيمة الشركة = حساب المخزون في الأستاذ.
- [ ] ربحية أمر التوريد وقائمة الدخل ولوحة المؤشرات بتقرا من القيود: `test_project_profit_uses_chosen_cost` من غير تعديل كود متوقّع.
- [ ] قياس على `erp_perf_test` قبل وبعد ← كل الاختبارات ← commit ← وقوف.

### المرحلة 11: تجربة الرجوع للمتوسط

**Files:** Create `app/tools/costing_method.py` · Test `tests/test_costing_method_switch.py`

**Interfaces — Produces:** `py -3.11 -m app.tools.costing_method average|chosen --db <name>`: نسخة احتياطية ← تغيير المفتاح ← إعادة حساب كل الأصناف (`run_recompute_requests` الموجودة من `0052`).

- [ ] الرجوع لـ `average`: الحركات في السنين المفتوحة بتتحسب بالمتوسط، والفرق عن القيود بيظهر في شاشة «فروق التكلفة» الموجودة ويتقيّد منها. السنين المقفولة محمية: لو الحساب هيغيّر فيها حاجة الأداة بتقف وتقول السنة، ومابتغيّرش أي حاجة.
- [ ] الرجوع لـ `chosen`: مسموح لو كل خارج عليه تكلفة مختارة، وإلا الأداة بتقف وتعرض عدد الحركات الناقصة.
- [ ] اختبارات: `test_switch_to_average_matches_average_ledger` (نفس أرقام قاعدة اتسجّلت بالمتوسط من الأول) · `test_switch_back_restores_chosen_values` · `test_switch_stops_on_closed_year`.
- [ ] تنفيذ ← ينجحوا ← commit ← وقوف.

---

# الجزء الثاني: نقل البيانات والتشغيل

بيبدأ لما المستخدم يرفع نسخة الأكسس الجديدة. الخطوات دي بتتكتب كخطة مستقلة بعد فحص الملف، لأن أرقامها وقراراتها بتعتمد عليه:

12. **كشف بالمستندات اللي مش من الأكسس** على DBITEC (بعد يوم النقل 2026-12-10 فيه فاتورتين بيع وفاتورة شراء على الأقل)، والمستخدم يقرر كل واحد يفضل ولا لأ.
13. **نقل `price5` ونوع السطر** في `access_import_docs.py` و`access_import_stock.py`: مطابقة السعر · الفرق أقل من قرش يروح لأقرب تكلفة · تحويل السعر للتكلفة بعد الخصم · السالب مسموح للنقل بس.
14. **تجربة كاملة على `itec_trial`**: نسخة من DBITEC ← مسح المستندات المنقولة وإقفال 2024 و2025 ← نقل من جديد ← إقفال من جديد.
15. **المطابقة مع الأكسس**: رصيد كل (صنف + نوع + تكلفة) قصاد `Q-store`، وأرصدة العملاء والموردين والخزينة ماتتغيّرش. كشف للمستخدم بالأرصدة السالبة، وكشف بالفرق في ربح كل سنة قبل وبعد.
16. **التشغيل** بعد موافقة صريحة: نسخة احتياطية من DBITEC ← نفس خطوات التجربة ← المفتاح على `chosen`. الرجوع للمتوسط = أداة المرحلة 11، أو استرجاع النسخة الاحتياطية لو في نفس اليوم.
