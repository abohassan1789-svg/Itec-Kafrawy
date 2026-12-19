# ملاحظة أثناء توليد المرحلة 3 (2026-12-19)

- عند ~400 ألف مستند: السرعة نزلت من ~88 لـ ~43 مستند/ث للبرنامج كله (8 عمليات).
- pg_stat_activity: 7 من 8 عمليات واقفة `Lock/transactionid` على
  `UPDATE sales.sales_invoices SET status = 'posted'` ومستنية عملية واحدة (pg_blocking_pids) — trigger الترحيل
  بيقفل صف عدّاد الترقيم (`core.next_document_no`) لحد COMMIT.
- عيّنة 30 ثانية (1413 لقطة) للعملية اللي ماسكة القفل — الوقت موزّع على خطوات الترحيل كلها جوه القفل:
  حساب رصيد الصنف `SELECT warehouse_id, stock_kind, movement_date, sum(qty) FROM inv.stock_movements WHERE item_id=…`
  (~13%) · `SELECT DISTINCT ON (stock_kind) … kind_qty_after` (~8%) · سطور القيد · item_costs · تحديث حركات المخزن ·
  audit_log · وجزء كبير `idle in transaction / ClientRead` (رحلات ذهاب وعودة بين البرنامج والقاعدة).
- يعني زمن ترحيل فاتورة البيع جوه القفل ~22 مللي (كان ~11) ← أقصى سرعة للبرنامج كله ≈ 45 فاتورة/ث مهما زادت الأجهزة.
- السيرفر: shared_buffers = 2GB (262144 صفحة) · work_mem = 4MB · الرام فاضي منه ~0.9 جيجا من 15.7 وقت التوليد ·
  المعالج ~20% (يعني الاختناق قفل مش معالج).
