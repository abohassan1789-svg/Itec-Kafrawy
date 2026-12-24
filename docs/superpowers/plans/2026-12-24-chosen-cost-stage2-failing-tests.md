# الاختبارات الواقعة بعد المرحلة 3 (التكلفة المختارة)

على فرع الشغل بس، ومتوقّعة: خدمات التحويلات والجرد ومرتجع المشتريات لسه مابتبعتش سعر التكلفة لحد المرحلة 5.
المجموعة الكاملة 2026-12-24 بعد المرحلة 3: 84 وقعوا من 1,960 (بعد المرحلة 2 كانوا 310 من 1,945). ولا واحد مستني فاتورة البيع.

التصنيف بأول مستند وقع في الاختبار، فممكن اختبار يستنى أكتر من مرحلة. الملف ده بيتمسح بعد المرحلة 5د، لما الكل ينجح تاني.

## مستنيين «التحويلات» — المرحلة 5ج (69)

السبب: `اختر سعر التكلفة`.

- `test_access_import_stock` (1): `test_import_stock_adjustments`
- `test_control_reconciliation` (2): `test_average_cost_is_the_last_movement_of_each_kind` · `test_stock_matches_company_valuation`
- `test_fake_dispatch_print` (3): `test_accounts[False]` · `test_accounts[True]` · `test_tracking_and_conversion`
- `test_fake_dispatches` (14): `test_affects_accounts_cash_receipt_and_cash_customer` · `test_affects_accounts_credit_entry_and_customer_balance` · `test_affects_accounts_credit_limit_needs_permission` · `test_affects_accounts_database_guards` · `test_convert_cash_customer_and_permission` · `test_convert_to_sales_invoice` · `test_database_guards` · `test_post_takes_from_virtual_only_without_entry` · `test_real_warehouse_service_item_and_shortage` · `test_screen_affects_accounts_checkbox` · `test_screen_virtual_only_post_and_convert` · `test_two_devices_affects_accounts_same_customer_credit_limit` · `test_two_devices_last_virtual_stock_and_same_dispatch` · `test_unpost_delete_and_numbering`
- `test_sales_print` (7): `test_button_from_page_two_saves_all_sales_and_rechecks_permission` · `test_cancel_missing_logo_reopen_and_return_only` · `test_columns_filters_empty_and_unresolved_lookup` · `test_converted_dispatch_shows_reference_without_counting_twice` · `test_progressive_sale_carry_ignores_quantity_only_dispatch` · `test_unaccounted_dispatch_separate_from_net_cost_and_profit` · `test_wide_sales_keep_short_electronic_number_and_summary_together`
- `test_sales_report` (13): `test_default_period` · `test_fake_dispatches` · `test_filters` · `test_menu_and_registry` · `test_pages_and_totals_equal_the_lines` · `test_paging` · `test_permission` · `test_repeated_use_keeps_planning_for_the_filters` · `test_report_lines_and_totals` · `test_screen` · `test_screen_export_permission` · `test_screen_pages_and_export_have_everything` · `test_search_across_fields`
- `test_stagnant_items` (1): `test_internal_transfer_stock_count_and_virtual`
- `test_stock_documents_locking` (2): `test_saved_draft_and_new_document[transfer]` · `test_two_new_documents[transfer]`
- `test_stock_transfer_report` (4): `test_compact_filters_and_preferences` · `test_full_document_and_permissions` · `test_paging_routes_and_ledger` · `test_screen`
- `test_stock_transfer_report_print` (3): `test_button_prints_screen_state` · `test_many_pages_and_empty` · `test_permissions_logo_cancel_and_failure`
- `test_stock_transfers` (9): `test_database_guards` · `test_kind_change_cannot_exceed_company` · `test_list_count_and_posted_review` · `test_post_between_real_warehouses_no_entry` · `test_screen_new_review_post_unpost` · `test_shortage_needs_permission` · `test_two_devices_post_same_item` · `test_unpost_keeps_number_and_delete_rules` · `test_virtual_entries_both_ways`
- `test_stock_valuation` (3): `test_real_warehouses_kinds_and_partial_scope` · `test_repeating_keeps_custom_plans` · `test_screen_details_paging_reconciliation_and_export`
- `test_stock_valuation_print` (5): `test_cost_revocation` · `test_full_and_filtered` · `test_pages_gap_empty` · `test_repeated_rows_reuse_static_content_only` · `test_save_print_cancel_and_missing_logo`
- `test_top_issued_items` (1): `test_posted_only_scope_and_details`
- `test_vat_return` (1): `test_dispatch_with_financial_effect_only`

## محتاجين يتكتبوا من جديد في مرحلتهم (2)

السبب: متكتبين على حساب المتوسط (التفاصيل تحت الأسماء).

- `test_purchase_returns` (1): `test_cost_variance_when_return_empties_stock`
- `test_stock_valuation` (1): `test_average_by_kind_rounding_and_negative_stock`

`test_cost_variance_when_return_empties_stock` (المرحلة 5ب): المرتجع بيبعت سعره هو كتكلفة، والمفروض تكلفة سطر الشراء والفرق على 5206.
`test_average_by_kind_rounding_and_negative_stock` (المرحلة 9): بيحسب قيمة المخزن بمتوسط الشركة، والجديد مجموع طبقات المخزن.

## مستنيين «الجرد» — المرحلة 5د (13)

السبب: `اختر سعر التكلفة`.

- `test_stock_counts` (13): `test_backdated_shortage_needs_negative_permission` · `test_count_post_shortage_surplus_match` · `test_database_guards` · `test_direct_adjustment_with_reason` · `test_line_versions_two_devices_same_count` · `test_review_warnings_book_changed_and_big_diff` · `test_screen_count_post_unpost` · `test_screen_direct_adjustment_and_blind` · `test_statement_kind_counted_separately` · `test_two_devices_post_count_and_sale_at_once` · `test_uncounted_stays_and_zero_uncounted` · `test_unpost_keeps_number_and_delete_rules` · `test_unpost_surplus_already_sold_needs_permission`
