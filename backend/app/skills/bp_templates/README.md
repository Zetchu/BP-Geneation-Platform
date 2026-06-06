# BP Excel Template — v4.1

Canonical Python generator for the investor-grade Excel financial model. The
file is **read-only** at runtime; the BP Excel iteration skill copies it into
a per-BP sandbox and the agent diff-edits the sandbox.

## Entry point

```python
from app.skills.bp_templates import generate_business_plan_template

generate_business_plan_template(
    output_path="/tmp/bp.xlsx",
    company_name="Acme Inc.",
    currency="USD",          # USD | EUR | GBP | JPY | SAR | AED | TND | EGP | MAD
    start_year=2026,         # defaults to current year
    projection_years=5,
)
```

## Sheets (15)

| # | Sheet | Produced by |
|---|---|---|
| 1 | Cover | `_create_cover_sheet` |
| 2 | Executive Summary | `_create_executive_summary_sheet` |
| 3 | Assumptions | `_create_assumptions_sheet` |
| 4 | Revenue Model | `_create_revenue_model_sheet` |
| 5 | Financial Projections | `_create_financial_projections_sheet` |
| 6 | Balance Sheet | `_create_balance_sheet` |
| 7 | Unit Economics | `_create_unit_economics_sheet` |
| 8 | Funding Requirements | `_create_funding_requirements_sheet` |
| 9 | Company Overview | `_create_company_overview_sheet` |
| 10 | Market Analysis | `_create_market_analysis_sheet` |
| 11 | Products & Services | `_create_products_services_sheet` |
| 12 | Marketing Strategy | `_create_marketing_strategy_sheet` |
| 13 | Team & Organization | `_create_team_organization_sheet` |
| 14 | Risk Analysis | `_create_risk_analysis_sheet` |
| 15 | Milestones | `_create_milestones_sheet` |

## What the agent should edit per BP

The agent edits **only the default values written to cells** inside the per-sheet
builder methods. It should never touch:

- `CorporateColors`, `FontConfig`, `BorderStyles` (branding / styling)
- `StyleBuilder`, `WorksheetUtils` (generic helpers)
- `CurrencyConfig` (currency formats — change via the public parameter instead)
- Method signatures (`def _create_*_sheet(self):`)
- Public entry-point signature (`def generate_business_plan_template(...)`)

### Method → BP tab mapping

| Method | BP tab(s) the agent reads from | Typical edits |
|---|---|---|
| `_create_cover_sheet` | — | Only via `company_name` argument |
| `_create_executive_summary_sheet` | Executive Summary | Key metrics pulled from user-confirmed assumptions |
| `_create_assumptions_sheet` | Financials (confirm_assumptions data) | Revenue growth, cost ratios, CAC/LTV, tax rate, WC days, scenario deltas |
| `_create_revenue_model_sheet` | Business Model, Financials | Product/service lines, pricing, customer ramp, ARPU |
| `_create_financial_projections_sheet` | Financials | Period labels, one-off adjustments |
| `_create_balance_sheet` | Financials | Opening positions, debt schedule |
| `_create_unit_economics_sheet` | Business Model | CAC channels, payback targets |
| `_create_funding_requirements_sheet` | Funding Request | Raise amount, equity %, use-of-funds line items |
| `_create_company_overview_sheet` | Executive Summary, Team | Mission, vision, stage, legal vehicle |
| `_create_market_analysis_sheet` | Market Analysis | TAM/SAM/SOM, competitors, market share year-1 |
| `_create_products_services_sheet` | Problem & Solution, Business Model | Product list, descriptions, pricing tiers |
| `_create_marketing_strategy_sheet` | Go-to-Market | Channel mix, CAC per channel, milestones |
| `_create_team_organization_sheet` | Team | Leadership, hiring plan |
| `_create_risk_analysis_sheet` | Risk Factors | Top risks + mitigations |
| `_create_milestones_sheet` | Team, GTM | Phased milestone plan |

## Structural invariants (the reviewer enforces these)

The reviewer rejects any sandbox edit that breaks:

1. File parses cleanly (no `SyntaxError`).
2. Public signature `generate_business_plan_template(output_path, company_name, currency, start_year, projection_years)` is unchanged.
3. `openpyxl` is still imported.
4. Running the entry point produces a `.xlsx` without raising.
5. The produced workbook has exactly the 15 sheet names listed above.
6. Balance Sheet reconciliation (A = L + E) evaluates ≈ 0.
7. Unit Economics cells (LTV, CAC, LTV/CAC, Payback) remain formulas (not hardcoded numbers).
8. Scenario switcher data validation is preserved on the Assumptions sheet.

See `backend/app/skills/bp_excel_iteration_skill.py` for the full check list.
