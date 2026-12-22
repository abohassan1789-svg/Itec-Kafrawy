# Customer Lookup Speed Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans. The user approved the design and said to start: native execution.

**Goal:** Customer screens open without loading every customer, and slow statements/reports open faster.

**Architecture:** `PartyEdit(LookupEdit)` owns a `fetch(party_id | None)` callable: `None` = all rows (search only), id = one row. Services drop customers from `choices()` and expose a `fetch`-shaped method.

**Tech Stack:** Python 3.11, PySide6, psycopg 3, PostgreSQL 18, pytest.

**Spec:** docs/superpowers/specs/2026-12-22-customer-lookup-speed-design.md

## Global Constraints
- SQL only in repositories. UI text in Egyptian Arabic. Measure on `erp_perf_test`; never touch DBITEC.

## Review Focus
- Inactive customer on an old document → still shown, marked «(موقوف)», not selectable for new ones.
- Cancelled search window → the field does not keep a half-typed name as a selection.
- Customer added on another PC → appears in the next search without refresh.
- DB error during search → Arabic message, no crash.
- Code "0" (cash customer) in reports → selects it, not «الكل».

## Tasks
**قرار المستخدم 2026-12-22: مرحلة مرحلة — بعد كل مرحلة نقف ويراجع قبل اللي بعدها.**

- [x] 1. `PartyEdit` + `LookupDialog(text=)` · أوامر التوريد · فاتورة البيع · الصرف الوهمي
- [x] 2. مرتجع المبيعات ونافذة فواتيره · سند القبض / الصرف · الشيكات · بيع الأصول
- [x] 3. القيود اليومية · الأرصدة الافتتاحية (🔍 جوه الخلية)
- [ ] 4. خانة العميل في الكشوف والتقارير · دفتر الأستاذ · الربحية
- [ ] 5. 200 سطر في الصفحة + استعلام عملات الكشوف
- [ ] 6. تحميل مكتبة الطباعة بعد ما الواجهة تظهر
- [ ] 7. استعلام دفتر الأستاذ والربحية: فحص السبب ثم حل بنفس الأرقام

كل شاشة جديدة تتضاف في `SCREENS` في `tests/test_customer_lookup_loading.py`.
