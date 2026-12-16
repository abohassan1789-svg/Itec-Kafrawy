# General ledger printing implementation plan

**Goal** — Print the approved first design, one account after the other, from دفتر الأستاذ.

**Architecture** — GeneralLedgerScreen captures filters and visible columns. StatementRequest calls GeneralLedgerService.statement on its own connection for all rows. StatementPreview and render_report share the resulting snapshot, logo and layout.

**Tech stack** — PySide6, ReportLab, Arial, PostgreSQL, pytest.
**Spec** — [First model](../../../mockups/phase12/printing/general-ledger.html) and [project print rules](../../plan/execution_plan.html#report-rules).

## Global constraints

Use the existing A4 landscape geometry, database logo, RTL typography, green debit and blue credit. Keep the current working files local and preserve all other uncommitted changes.

## Review focus

- Running balances carry across pages within a group only.
- Each amount prints once even when a long description spans sheets.
- Text search keeps full-period totals and explains their scope.
- Hidden fields stay hidden, drafts remain marked, and zero-activity accounts retain opening and closing balances.
- Full output is unavailable during generation or after permission loss.

## Task 1 — Screen to printed pages

- [x] Write tests in `tests/test_general_ledger_print.py` for the toolbar, full snapshot, carry, draft and column combinations, empty/search output and permission checks. A treasury opening of 700 plus 500 less 400 must close at 800.
- [x] Run `python -m pytest -n 0 tests/test_general_ledger_print.py -q` before implementation. Expect missing button or renderer failures.
- [x] Implement `general_ledger_pdf(result, company, shown_columns, *, ...)` in `app/printing/general_ledger.py`. Use the existing service row kinds. Reserve space for the account opening, final totals, and repeat the account and carry on continuations.
- [x] Connect the existing shared print request to `app/ui/screens/general_ledger_screen.py` and include the group movement count from `app/services/general_ledger_service.py`.
- [x] Re-run ledger tests, then `python -m pytest -q`. Check the first preview against the final page, print through Qt, and review the sample with Poppler.
- [x] Record evidence in the existing status and plan files. Keep changes local for the user's existing publication workflow.

## Verification record

- Four new tests reproduced the missing screen action and renderer before implementation. The wide-column test then reproduced broken date and document numbers. Both now fit on one line in the approved sample.
- Independent review found unresolved lookups could widen the scope, and empty search results lost whole-ledger totals. Added regression tests and verified both fixes. Inactive accounts now print an explicit no-activity row.
- Qt confirmed preview, cancellation, save, PDF printer output and authorization checks. Poppler confirmed the default, single-account and all-column page layouts. Tested all 1,024 visible column combinations on the sample.
- Final full run of `python -X utf8 -m pytest -q --tb=short` passed 1,055 tests. Performance measurements are in the [project history](../../status/history.md).
- The local branch `codex/ledger-print` retains the existing working files. No integration or publication was requested.
