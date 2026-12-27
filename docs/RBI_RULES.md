# RBI rule register (verified 27 December 2026)

This register supports preliminary decision assistance. It does not establish
that a customer's payment failed or that a regulated entity owes a particular
amount. A debit and a later credit are not sufficient incident evidence.

## Primary sources

- [RBI Digital Payments – Customer Protection Directions, 2026](https://rbi.org.in/scripts/NotificationUser.aspx?Id=13807&Mode=0), issued 24 December 2026, effective immediately. Paragraph 4.1 and Table 1 set incident-specific turnaround times and ₹100/day delay compensation. Paragraphs 4.3–4.6 specify domestic scope and calendar-day T/R meanings. Paragraph 4.8 says compensation is credited suo moto. Paragraph 8 expressly repeals the 2019 failed-transaction circular.
- [RBI Integrated Ombudsman Scheme, 2026 FAQ](https://rbi.org.in/scripts/FAQDisplay.aspx?Id=153), in force from 1 July 2026. Questions 13, 16 and 17 summarize covered entities, exclusions, first approaching the regulated entity, the higher of 30 days or a specified system period, and the 90-day filing window.

The mission's supplied NotificationUser URL with `Id=13791` currently resolves
to an unrelated Regional Rural Banks amendment, not the 2026 Ombudsman Scheme.
The supplied official Scheme PDF endpoint was not readable in the browsing
session; Scheme details here are verified against the RBI's official FAQ and the
2026 Digital Payments Directions' reference to the Scheme.

## Implemented cases

| Rule ID | Exact qualifying incident | Limit | Rate | Responsible institution described in Table 1 | Source |
|---|---|---:|---:|---|---|
| `atm_cash_not_dispensed` | ATM/Micro-ATM account debited but cash not dispensed | T+5 calendar days | ₹100/day | Originator/issuer account credited | paragraph 4.1, Table 1 row 1(a) |
| `card_to_card_beneficiary_not_credited` | Card account debited, beneficiary card not credited | T+1 | ₹100/day | Applicable card issuer/system participants; exact allocation needs review | row 2(a) |
| `pos_confirmation_missing` | Card-present POS debit; merchant confirmation/charge-slip missing | T+5 | ₹100/day | Applicable issuer/system participants; exact allocation needs review | row 2(b) |
| `imps_beneficiary_not_credited` | IMPS debit, beneficiary account not credited | T+1 | ₹100/day | Beneficiary bank initiates reversal | row 3(a) |
| `upi_transfer_beneficiary_not_credited` | UPI funds-transfer debit, beneficiary account not credited | T+1 | ₹100/day | Beneficiary bank initiates reversal | row 4(a) |
| `upi_merchant_confirmation_missing` | UPI merchant debit, merchant confirmation missing | T+5 | ₹100/day | System participants; allocation needs review | row 4(b) |

All rules are marked effective 24 December 2026 and last verified 27 December
2026 in `app/rules.py`. The implementation uses calendar-day arithmetic: the
deadline is T plus the table value; delay is the number of dates after that
deadline through the reported reversal date (or today if still pending).
Statement credit dates are only a proxy for RBI's defined R, the day funds are
received by the issuer/originator. The app cannot observe interbank receipt time.

## Deliberately unsupported

The official table text does not provide enough implementation detail in its
rendered entries for card-not-present e-commerce, AEPS beneficiary-not-credited,
NACH mandate-revocation, or the distinct PPI on-us rows. These cases receive no
deadline estimate. UPI person/merchant labels from the ML model also do not
select a scenario; the user must confirm the specific incident and domestic
scope. Partial or ambiguous reversals require manual review.

## Ombudsman timing

The current code only gives a preliminary time-window signal after the user
records the bank complaint date, evidence of bank receipt, and a verified
response-period value (at least 30 days). A dissatisfied/rejected reply can open
the route earlier; an accepted resolution suppresses it. The filing window is
calculated as 90 days after the later of the response-period expiry or last bank
communication. This is not a maintainability decision: entity coverage,
limitation, duplicate proceedings, exclusions, completeness, and other Scheme
requirements are not checked. Unknown system-specific response periods produce
manual review.
