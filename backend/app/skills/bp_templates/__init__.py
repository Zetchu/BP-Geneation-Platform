"""
BP Excel templates package.

Re-exports the canonical generator so callers can do:
    from app.skills.bp_templates import generate_business_plan_template, BusinessPlanGenerator

The module file itself is the canonical read-only template. The iteration skill
(`bp_excel_iteration_skill`) copies this file into a per-BP sandbox and the
agent edits the sandbox — never this original.
"""

from app.skills.bp_templates.bp_template_generator_v4_1 import (  # noqa: F401
    BusinessPlanGenerator,
    generate_business_plan_template,
)

TEMPLATE_VERSION = "v4.1"

# Exact sheet names the canonical template produces, in order. The iteration
# skill's reviewer uses this list to verify the agent didn't break the
# structure (missing sheets, renamed sheets, extra sheets = rejection).
EXPECTED_SHEETS = [
    "Cover",
    "Executive Summary",
    "Assumptions",
    "Revenue Model",
    "Financial Projections",
    "Balance Sheet",
    "Unit Economics",
    "Funding Requirements",
    "Company Overview",
    "Market Analysis",
    "Products & Services",
    "Marketing Strategy",
    "Team & Organization",
    "Risk Analysis",
    "Milestones",
]

# Class-method names the agent may edit (one per sheet). Defined here rather
# than discovered by reflection so typos / renames are caught at import time.
EDITABLE_METHOD_NAMES = [
    "_create_cover_sheet",
    "_create_executive_summary_sheet",
    "_create_assumptions_sheet",
    "_create_revenue_model_sheet",
    "_create_financial_projections_sheet",
    "_create_balance_sheet",
    "_create_unit_economics_sheet",
    "_create_funding_requirements_sheet",
    "_create_company_overview_sheet",
    "_create_market_analysis_sheet",
    "_create_products_services_sheet",
    "_create_marketing_strategy_sheet",
    "_create_team_organization_sheet",
    "_create_risk_analysis_sheet",
    "_create_milestones_sheet",
]
