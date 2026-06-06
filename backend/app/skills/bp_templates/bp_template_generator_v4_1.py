#!/usr/bin/env python3
"""
Business Plan Template Generator v4.1
=====================================

A comprehensive, professional Excel template generator for business plans.
Creates a fully-featured business plan workbook with:
- 15 interconnected sheets (Cover, Exec Summary, Assumptions, Revenue Model,
  Financial Projections, Balance Sheet, Unit Economics, Funding,
  Company Overview, Market Analysis, Products & Services, Marketing,
  Team, Risk, Milestones)
- 5-year financial projections with working scenario analysis
- P&L, Cash Flow, and Balance Sheet with automatic reconciliation check
- Unit economics (CAC, LTV, Payback, LTV/CAC) with correct references
- Configurable currency (USD, EUR, GBP, SAR, AED, TND, ...)
- Configurable start year (dynamic year labels)
- Working scenario switcher (Base/Optimistic/Pessimistic flows through P&L)

v4.1 CHANGELOG vs v4.0:
- FIX: Interest Expense now references Balance Sheet Long-term Debt (row 21,
  default 0), not the total funding raised. v4.0 was charging 6% interest on
  equity capital, which is conceptually wrong.
- FIX: Default Year 1 revenue raised from $1.2M to $2.5M; default funding
  raised from $500K to $1M. v4.0 defaults produced a business that went cash-
  negative in Year 2 and bankrupt by Year 3, which made the template look
  broken. v4.1 defaults show a credible business: modestly profitable in
  Year 1, growing healthily through Year 5.
- FIX: Market Analysis "Your Company" row now references Year 1 projected
  market share, not Year 5. Comparing our 5-yr-out share against competitors'
  current share was apples-to-oranges.

v4.0 CHANGELOG vs v3.0:
- FIX: Revenue Model customer/ARPU formulas (were dividing revenue by number
  of product lines, giving $3 ARPU).
- FIX: Revenue growth now uses annual growth rate (was compounding monthly
  rate annually); product-line split now sums to 100% (was summing to 120%).
- FIX: EBITDA now computed as EBIT + D&A where D&A is a proper P&L line
  (was hardcoded 2% of revenue).
- FIX: Income tax now computed on Pre-tax Income = EBIT + Interest Expense
  (was computed on EBIT, ignoring interest).
- FIX: Working Capital change now driven by AR/Inventory/AP days (was a flat
  -5% of revenue every year).
- FIX: Market share now computed against SAM (was computed against TAM,
  producing microscopic numbers).
- FIX: Unit Economics references now point at valid ARPU / customer cells.
- FIX: Salaries formula precedence (missing parens made Year 1 salaries $5
  instead of full cost); also applied annual salary-increase assumption.
- FIX: LTV/CAC and Exec Summary references (C18 -> C17 where LTV actually
  lands); stripped invalid `$'Sheet'!` syntax that produced #NAME? errors.
- NEW: Scenario switcher (Base/Opt/Pess) on Assumptions sheet drives live
  revenue & cost multipliers that flow through P&L and Balance Sheet.
- NEW: Balance Sheet sheet with AR, Inventory, AP, PP&E, Retained Earnings,
  and a visible A = L + E reconciliation check (red if unbalanced).
- NEW: Configurable currency parameter.
- NEW: Configurable start year parameter; year labels now show "Year 1 (YYYY)".

Version: 4.1
"""

import openpyxl
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Border, Side, Alignment
from openpyxl.utils import get_column_letter
from openpyxl.formatting.rule import CellIsRule
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.page import PageMargins
from datetime import datetime
from typing import Optional, Dict
import os


# =============================================================================
# CONFIGURATION - Corporate Color Palette & Styling
# =============================================================================

class CorporateColors:
    """Professional corporate color palette."""
    # Primary Colors
    NAVY_DARK = "1B365D"      # Deep navy for headers
    NAVY_MEDIUM = "2E4A7A"    # Medium navy for subheaders
    NAVY_LIGHT = "4A6FA5"     # Light navy for accents
    
    # Secondary Colors
    SLATE_DARK = "3D4F5F"     # Dark slate for body text
    SLATE_MEDIUM = "5D6D7E"   # Medium slate for secondary text
    SLATE_LIGHT = "8E99A4"    # Light slate for borders
    
    # Accent Colors
    TEAL = "008080"           # Teal for positive highlights
    GOLD = "C9A227"           # Gold for important metrics
    CORAL = "E07A5F"          # Coral for warnings/negative
    SAGE = "81B29A"           # Sage for positive indicators
    
    # Background Colors
    WHITE = "FFFFFF"
    CREAM = "FDFBF7"
    LIGHT_GRAY = "F5F5F5"
    MEDIUM_GRAY = "E8E8E8"
    
    # Semantic Colors
    POSITIVE_GREEN = "27AE60"
    NEGATIVE_RED = "E74C3C"
    WARNING_YELLOW = "F39C12"
    INFO_BLUE = "3498DB"


class FontConfig:
    """Typography configuration."""
    HEADER_FONT = "Calibri"
    BODY_FONT = "Calibri"
    TITLE_SIZE = 24
    HEADER_SIZE = 16
    SUBHEADER_SIZE = 14
    BODY_SIZE = 11
    SMALL_SIZE = 9


class BorderStyles:
    """Border style configurations."""
    THIN = Side(style='thin', color=CorporateColors.SLATE_LIGHT)
    MEDIUM = Side(style='medium', color=CorporateColors.NAVY_DARK)
    THICK = Side(style='thick', color=CorporateColors.NAVY_DARK)
    
    @classmethod
    def all_thin(cls):
        return Border(left=cls.THIN, right=cls.THIN, top=cls.THIN, bottom=cls.THIN)
    
    @classmethod
    def grid_border(cls):
        return Border(left=cls.THIN, right=cls.THIN, top=cls.THIN, bottom=cls.THIN)
    
    @classmethod
    def header_border(cls):
        return Border(bottom=cls.MEDIUM)


# =============================================================================
# CURRENCY CONFIGURATION - Format strings per currency
# =============================================================================

class CurrencyConfig:
    """
    Per-currency Excel number format strings.
    Access via .int_fmt (integer-precision) and .dec_fmt (2dp decimal).
    """
    # Excel format strings. Prefix symbols use direct glyph; suffix codes
    # (e.g., SAR, AED, TND) use quoted text + non-breaking space.
    _FORMATS = {
        "USD": ("$#,##0",       "$#,##0.00"),
        "EUR": ("€#,##0",       "€#,##0.00"),
        "GBP": ("£#,##0",       "£#,##0.00"),
        "JPY": ("¥#,##0",       "¥#,##0.00"),
        "SAR": ('#,##0" SAR"',  '#,##0.00" SAR"'),
        "AED": ('#,##0" AED"',  '#,##0.00" AED"'),
        "TND": ('#,##0" TND"',  '#,##0.00" TND"'),
        "EGP": ('#,##0" EGP"',  '#,##0.00" EGP"'),
        "MAD": ('#,##0" MAD"',  '#,##0.00" MAD"'),
    }

    def __init__(self, code: str = "USD"):
        code = code.upper()
        if code not in self._FORMATS:
            raise ValueError(
                f"Unsupported currency '{code}'. Supported: "
                f"{sorted(self._FORMATS.keys())}"
            )
        self.code = code
        self.int_fmt, self.dec_fmt = self._FORMATS[code]


# =============================================================================
# STYLE BUILDER - Helper class for applying styles
# =============================================================================

class StyleBuilder:
    """Builder class for creating and applying cell styles."""
    
    @staticmethod
    def apply_title_style(cell, color: str = CorporateColors.NAVY_DARK):
        """Apply title style to a cell."""
        cell.font = Font(name=FontConfig.HEADER_FONT, size=FontConfig.TITLE_SIZE,
                        bold=True, color=color)
        cell.alignment = Alignment(horizontal='left', vertical='center')
    
    @staticmethod
    def apply_header_style(cell, bg_color: str = CorporateColors.NAVY_DARK, 
                          font_color: str = CorporateColors.WHITE):
        """Apply header style to a cell."""
        cell.font = Font(name=FontConfig.HEADER_FONT, size=FontConfig.HEADER_SIZE,
                        bold=True, color=font_color)
        cell.fill = PatternFill(start_color=bg_color, end_color=bg_color, fill_type='solid')
        cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        cell.border = BorderStyles.header_border()
    
    @staticmethod
    def apply_subheader_style(cell, bg_color: str = CorporateColors.NAVY_MEDIUM,
                             font_color: str = CorporateColors.WHITE):
        """Apply subheader style to a cell."""
        cell.font = Font(name=FontConfig.HEADER_FONT, size=FontConfig.SUBHEADER_SIZE,
                        bold=True, color=font_color)
        cell.fill = PatternFill(start_color=bg_color, end_color=bg_color, fill_type='solid')
        cell.alignment = Alignment(horizontal='left', vertical='center')
    
    @staticmethod
    def apply_input_style(cell):
        """Apply style for user input cells."""
        cell.fill = PatternFill(start_color=CorporateColors.CREAM, 
                               end_color=CorporateColors.CREAM, fill_type='solid')
        cell.font = Font(name=FontConfig.BODY_FONT, size=FontConfig.BODY_SIZE,
                        bold=False, color=CorporateColors.NAVY_DARK)
        cell.border = BorderStyles.all_thin()
        cell.alignment = Alignment(horizontal='left', vertical='center')

    @staticmethod
    def apply_column_header_style(cell, bg_color: str = CorporateColors.NAVY_DARK):
        """Apply column-header style (dark fill + bold white text).

        Used for year-row headers and table column headers throughout the
        workbook. Centralized here so visual drift (slightly different fills,
        missing alignment, inconsistent fonts) can't creep in across 15+ sheets.
        """
        cell.fill = PatternFill(start_color=bg_color, end_color=bg_color,
                                fill_type='solid')
        cell.font = Font(bold=True, color=CorporateColors.WHITE)
        cell.alignment = Alignment(horizontal='center', vertical='center')


# =============================================================================
# WORKSHEET UTILITIES - Helper functions for worksheet operations
# =============================================================================

class WorksheetUtils:
    """Utility functions for worksheet operations."""
    
    @staticmethod
    def set_column_widths(ws, widths: Dict[str, float]):
        """Set multiple column widths at once."""
        for col, width in widths.items():
            ws.column_dimensions[col].width = width
    
    @staticmethod
    def add_data_validation(ws, cell_range: str, validation_type: str, 
                           formula: str, allow_blank: bool = True):
        """Add data validation to a range."""
        dv = DataValidation(type=validation_type, formula1=formula, allow_blank=allow_blank)
        dv.error = 'Please select from the dropdown list'
        dv.errorTitle = 'Invalid Entry'
        ws.add_data_validation(dv)
        dv.add(cell_range)
    
    @staticmethod
    def add_conditional_formatting_positive_negative(ws, cell_range: str):
        """Add conditional formatting for positive/negative values."""
        green_rule = CellIsRule(operator='greaterThan', formula=['0'], 
                               fill=PatternFill(start_color='C6EFCE', end_color='C6EFCE', fill_type='solid'),
                               font=Font(color='006100'))
        red_rule = CellIsRule(operator='lessThan', formula=['0'],
                             fill=PatternFill(start_color='FFC7CE', end_color='FFC7CE', fill_type='solid'),
                             font=Font(color='9C0006'))
        ws.conditional_formatting.add(cell_range, green_rule)
        ws.conditional_formatting.add(cell_range, red_rule)
    
    @staticmethod
    def freeze_panes_at(ws, cell: str):
        """Freeze panes at specified cell."""
        ws.freeze_panes = cell
    
    @staticmethod
    def print_setup(ws, orientation: str = 'landscape', fit_to_page: bool = True):
        """Configure print settings."""
        ws.page_setup.orientation = orientation
        if fit_to_page:
            ws.page_setup.fitToPage = True
            ws.page_setup.fitToWidth = 1
            ws.page_setup.fitToHeight = 0
        ws.page_margins = PageMargins(left=0.5, right=0.5, top=0.75, bottom=0.75)
        ws.print_options.gridLines = False


# =============================================================================
# MAIN BUSINESS PLAN GENERATOR CLASS
# =============================================================================

class BusinessPlanGenerator:
    """Main class for generating comprehensive business plan Excel templates."""
    
    def __init__(self, currency: str = "USD", start_year: Optional[int] = None,
                 projection_years: int = 5):
        """Initialize the business plan generator.

        Args:
            currency: ISO-like code. Supported: USD, EUR, GBP, JPY, SAR, AED,
                      TND, EGP, MAD. Drives number_format strings throughout.
            start_year: First fiscal year of the projection. Defaults to current
                        calendar year. Used for Year N (YYYY) labels and Q1..Q4
                        quarterly labels.
            projection_years: Number of years in the projection. Fixed at 5
                              in v4 — the P&L, Cash Flow, and Balance Sheet
                              layouts assume 5 year columns (C..G) and will
                              produce a broken workbook if another value is
                              passed. A ValueError is raised on other inputs
                              to fail loudly rather than silently.
        """
        if projection_years != 5:
            raise ValueError(
                f"projection_years=5 is required in v4 (got {projection_years}). "
                "Multi-length projections are on the v5 roadmap."
            )
        self.wb = Workbook()
        self.style_builder = StyleBuilder()
        self.utils = WorksheetUtils()
        self.currency = CurrencyConfig(currency)
        self.CUR_INT = self.currency.int_fmt
        self.CUR_DEC = self.currency.dec_fmt
        self.start_year = start_year if start_year is not None else datetime.now().year
        self.projection_years = projection_years
        # Year labels include the fiscal year, e.g. "Year 1 (2026)"
        self.years = [f"Year {i+1} ({self.start_year + i})"
                      for i in range(projection_years)]
        # Column letters for the projection years (C..G for 5 years)
        self.year_cols = [get_column_letter(3 + i) for i in range(projection_years)]
        
    def create_business_plan(self, output_path: str, company_name: str = "Your Company") -> str:
        """Create a complete business plan template."""
        if 'Sheet' in self.wb.sheetnames:
            self.wb.remove(self.wb['Sheet'])
        
        self._create_cover_sheet(company_name)
        self._create_executive_summary_sheet()
        self._create_assumptions_sheet()
        self._create_revenue_model_sheet()
        self._create_financial_projections_sheet()
        self._create_balance_sheet()
        self._create_unit_economics_sheet()
        self._create_funding_requirements_sheet()
        self._create_company_overview_sheet()
        self._create_market_analysis_sheet()
        self._create_products_services_sheet()
        self._create_marketing_strategy_sheet()
        self._create_team_organization_sheet()
        self._create_risk_analysis_sheet()
        self._create_milestones_sheet()
        
        self.wb.save(output_path)
        return output_path

    # =========================================================================
    # SHEET 1: COVER PAGE
    # =========================================================================
    def _create_cover_sheet(self, company_name: str):
        """Create professional cover page."""
        ws = self.wb.create_sheet("Cover", 0)
        
        self.utils.set_column_widths(ws, {'A': 3, 'B': 25, 'C': 35, 'D': 25, 'E': 3})
        
        ws.merge_cells('B3:D3')
        title_cell = ws['B3']
        title_cell.value = "BUSINESS PLAN"
        self.style_builder.apply_title_style(title_cell, CorporateColors.NAVY_DARK)
        ws.row_dimensions[3].height = 40
        
        ws.merge_cells('B5:D5')
        company_cell = ws['B5']
        company_cell.value = company_name
        self.style_builder.apply_header_style(company_cell, CorporateColors.NAVY_MEDIUM)
        ws.row_dimensions[5].height = 35
        
        ws.merge_cells('B7:D7')
        subtitle = ws['B7']
        subtitle.value = "Strategic Plan & Financial Projections"
        subtitle.font = Font(name=FontConfig.HEADER_FONT, size=14, 
                            color=CorporateColors.SLATE_MEDIUM, italic=True)
        subtitle.alignment = Alignment(horizontal='center', vertical='center')
        
        ws['B9'] = "Date Prepared:"
        ws['C9'] = datetime.now().strftime("%B %d, %Y")
        ws['B10'] = "Version:"
        ws['C10'] = "1.0"
        
        for row in [9, 10]:
            ws[f'B{row}'].font = Font(bold=True, color=CorporateColors.SLATE_DARK)
            ws[f'C{row}'].font = Font(color=CorporateColors.SLATE_MEDIUM)
        
        ws.merge_cells('B13:D13')
        conf = ws['B13']
        conf.value = "CONFIDENTIAL"
        conf.font = Font(name=FontConfig.HEADER_FONT, size=12, 
                        color=CorporateColors.CORAL, bold=True)
        conf.alignment = Alignment(horizontal='center', vertical='center')
        
        ws.merge_cells('B15:D18')
        desc = ws['B15']
        desc.value = ("This document contains proprietary and confidential information. "
                     "Distribution or reproduction without prior written consent is prohibited.")
        desc.font = Font(name=FontConfig.BODY_FONT, size=10, 
                        color=CorporateColors.SLATE_MEDIUM, italic=True)
        desc.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        
        ws.merge_cells('B21:D21')
        nav_header = ws['B21']
        nav_header.value = "QUICK NAVIGATION"
        nav_header.font = Font(name=FontConfig.HEADER_FONT, size=12, 
                              bold=True, color=CorporateColors.NAVY_DARK)
        nav_header.alignment = Alignment(horizontal='center', vertical='center')
        
        nav_items = [
            ("Executive Summary", "'Executive Summary'!A1"),
            ("Assumptions", "'Assumptions'!A1"),
            ("Revenue Model", "'Revenue Model'!A1"),
            ("Financial Projections", "'Financial Projections'!A1"),
            ("Balance Sheet", "'Balance Sheet'!A1"),
            ("Unit Economics", "'Unit Economics'!A1"),
            ("Market Analysis", "'Market Analysis'!A1"),
        ]
        
        start_row = 23
        for i, (label, target) in enumerate(nav_items):
            cell = ws[f'C{start_row + i}']
            cell.hyperlink = target
            cell.value = f"→ {label}"
            cell.font = Font(color=CorporateColors.NAVY_MEDIUM, underline='single', size=11)
            cell.alignment = Alignment(horizontal='left', vertical='center')
        
        self.utils.print_setup(ws, 'portrait')
    
    # =========================================================================
    # SHEET 2: EXECUTIVE SUMMARY
    # =========================================================================
    def _create_executive_summary_sheet(self):
        """Create executive summary with key metrics."""
        ws = self.wb.create_sheet("Executive Summary", 1)
        
        self.utils.set_column_widths(ws, {'A': 3, 'B': 30, 'C': 15, 'D': 15, 'E': 15, 'F': 15, 'G': 15, 'H': 3})
        
        ws.merge_cells('B2:G2')
        header = ws['B2']
        header.value = "EXECUTIVE SUMMARY"
        self.style_builder.apply_header_style(header)
        ws.row_dimensions[2].height = 30
        
        ws.merge_cells('B4:G4')
        section = ws['B4']
        section.value = "Company Overview"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        headers = ['Metric'] + self.years
        for i, h in enumerate(headers):
            cell = ws.cell(row=6, column=2+i, value=h)
            cell.fill = PatternFill(start_color=CorporateColors.NAVY_DARK, 
                                   end_color=CorporateColors.NAVY_DARK, fill_type='solid')
            cell.font = Font(bold=True, color=CorporateColors.WHITE)
            cell.alignment = Alignment(horizontal='center', vertical='center')
        
        ws['B7'] = 'Revenue'
        for i, col in enumerate(self.year_cols):
            ws[f'{col}7'] = f"='Revenue Model'!{col}12"
            ws[f'{col}7'].number_format = self.CUR_INT
        
        ws['B8'] = 'Gross Profit'
        for i, col in enumerate(self.year_cols):
            ws[f'{col}8'] = f"='Financial Projections'!{col}9"
            ws[f'{col}8'].number_format = self.CUR_INT
        
        ws['B9'] = 'Net Income'
        for i, col in enumerate(self.year_cols):
            ws[f'{col}9'] = f"='Financial Projections'!{col}30"
            ws[f'{col}9'].number_format = self.CUR_INT
        
        ws['B10'] = 'EBITDA'
        for i, col in enumerate(self.year_cols):
            ws[f'{col}10'] = f"='Financial Projections'!{col}23"
            ws[f'{col}10'].number_format = self.CUR_INT
        
        ws['B11'] = 'YoY Growth %'
        for i, col in enumerate(self.year_cols):
            if i == 0:
                ws[f'{col}11'] = 'N/A'
            else:
                prev_col = self.year_cols[i-1]
                ws[f'{col}11'] = f'=IFERROR(({col}7-{prev_col}7)/{prev_col}7,"N/A")'
            ws[f'{col}11'].number_format = '0.0%'
        
        for row in range(6, 12):
            for col in ['B', 'C', 'D', 'E', 'F', 'G']:
                ws[f'{col}{row}'].border = BorderStyles.grid_border()
        
        ws.merge_cells('B14:G14')
        highlights = ws['B14']
        highlights.value = "Key Highlights"
        self.style_builder.apply_subheader_style(highlights, CorporateColors.NAVY_LIGHT)
        
        highlights_data = [
            ("Total Addressable Market (TAM)", "='Market Analysis'!C6", self.CUR_INT),
            ("Serviceable Addressable Market (SAM)", "='Market Analysis'!C7", self.CUR_INT),
            ("Serviceable Obtainable Market (SOM)", "='Market Analysis'!C8", self.CUR_INT),
            ("Customer Acquisition Cost (CAC)", "='Unit Economics'!C8", self.CUR_DEC),
            ("Lifetime Value (LTV)", "='Unit Economics'!C17", self.CUR_DEC),
            ("LTV/CAC Ratio", "='Unit Economics'!C22", '0.00'),
        ]
        
        start_row = 16
        for i, (label, formula, fmt) in enumerate(highlights_data):
            ws[f'B{start_row+i}'] = label
            ws[f'B{start_row+i}'].font = Font(bold=True)
            ws[f'C{start_row+i}'] = formula
            ws[f'C{start_row+i}'].number_format = fmt
        
        ws.merge_cells('B24:G24')
        funding = ws['B24']
        funding.value = "Funding Requirements"
        self.style_builder.apply_subheader_style(funding, CorporateColors.NAVY_LIGHT)
        
        funding_data = [
            ("Total Funding Required", "='Funding Requirements'!C6", self.CUR_INT),
            ("Use of Funds - Product Development", "='Funding Requirements'!C11", self.CUR_INT),
            ("Use of Funds - Marketing", "='Funding Requirements'!C12", self.CUR_INT),
            ("Use of Funds - Operations", "='Funding Requirements'!C13", self.CUR_INT),
        ]
        
        start_row = 26
        for i, (label, formula, fmt) in enumerate(funding_data):
            ws[f'B{start_row+i}'] = label
            ws[f'B{start_row+i}'].font = Font(bold=True)
            ws[f'C{start_row+i}'] = formula
            ws[f'C{start_row+i}'].number_format = fmt
        
        self.utils.freeze_panes_at(ws, 'C7')
        self.utils.print_setup(ws, 'landscape')

    # =========================================================================
    # SHEET 3: ASSUMPTIONS
    # =========================================================================
    def _create_assumptions_sheet(self):
        """Create centralized assumptions sheet."""
        ws = self.wb.create_sheet("Assumptions", 2)
        
        self.utils.set_column_widths(ws, {'A': 3, 'B': 35, 'C': 20, 'D': 50, 'E': 3})
        
        ws.merge_cells('B2:D2')
        header = ws['B2']
        header.value = "KEY ASSUMPTIONS"
        self.style_builder.apply_header_style(header)
        ws.row_dimensions[2].height = 30
        
        ws.merge_cells('B3:D3')
        instr = ws['B3']
        instr.value = "Edit the highlighted cells below to update all financial projections"
        instr.font = Font(italic=True, color=CorporateColors.SLATE_MEDIUM, size=10)
        instr.alignment = Alignment(horizontal='center')
        
        ws.merge_cells('B5:D5')
        section = ws['B5']
        section.value = "Revenue Assumptions"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        # Row layout (rows 7-11) — DO NOT reorder; referenced by name elsewhere:
        #   C7  Year 1 Annual Revenue (base)
        #   C8  Annual Revenue Growth Rate
        #   C9  Annual ARPU (Average Revenue Per Customer)
        #   C10 Annual ARPU Growth Rate
        #   C11 Customer Retention Rate (annual)
        #
        # Defaults are sized so the business is profitable by Year 2 with the
        # rest of the cost structure. v4.0 had $1.2M Y1 revenue which could
        # not support 5 employees + 37% non-COGS overhead + 40% COGS, driving
        # EBITDA negative for 4 years and cash negative for 3 years. v4.1
        # raises this to $2.5M which makes the template show a credible
        # business with default inputs.
        revenue_assumptions = [
            ("Year 1 Annual Revenue", 2500000, "Total revenue target for Year 1"),
            ("Annual Revenue Growth Rate", 0.40, "Year-over-year revenue growth"),
            ("Annual ARPU", 2500, "Average annual revenue per customer"),
            ("Annual ARPU Growth Rate", 0.03, "Year-over-year ARPU growth"),
            ("Customer Retention Rate", 0.85, "Annual customer retention %"),
        ]

        start_row = 7
        for i, (label, default, desc) in enumerate(revenue_assumptions):
            ws[f'B{start_row+i}'] = label
            ws[f'B{start_row+i}'].font = Font(bold=True)
            cell = ws[f'C{start_row+i}']
            cell.value = default
            self.style_builder.apply_input_style(cell)
            ws[f'D{start_row+i}'] = desc
            ws[f'D{start_row+i}'].font = Font(italic=True, size=9, color=CorporateColors.SLATE_MEDIUM)

        # Format: C7 and C9 are currency; C8, C10, C11 are percentages
        ws['C7'].number_format = self.CUR_INT
        ws['C8'].number_format = '0.0%'
        ws['C9'].number_format = self.CUR_INT
        ws['C10'].number_format = '0.0%'
        ws['C11'].number_format = '0.0%'
        
        ws.merge_cells('B14:D14')
        section = ws['B14']
        section.value = "Cost Assumptions"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        cost_assumptions = [
            ("Cost of Goods Sold %", 0.40, "COGS as percentage of revenue"),
            ("Gross Margin Target", 0.60, "Target gross margin percentage"),
            ("Operating Expense Growth", 0.03, "Annual OpEx growth rate"),
            ("Marketing Budget %", 0.15, "Marketing as % of revenue"),
            ("R&D Budget %", 0.10, "R&D as % of revenue"),
            ("G&A Budget %", 0.12, "G&A as % of revenue"),
        ]
        
        start_row = 16
        for i, (label, default, desc) in enumerate(cost_assumptions):
            ws[f'B{start_row+i}'] = label
            ws[f'B{start_row+i}'].font = Font(bold=True)
            cell = ws[f'C{start_row+i}']
            cell.value = default
            self.style_builder.apply_input_style(cell)
            cell.number_format = '0.0%'
            ws[f'D{start_row+i}'] = desc
            ws[f'D{start_row+i}'].font = Font(italic=True, size=9, color=CorporateColors.SLATE_MEDIUM)
        
        ws.merge_cells('B24:D24')
        section = ws['B24']
        section.value = "Headcount Assumptions"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        headcount_data = [
            ("Starting Employees", 5, "Initial team size"),
            ("Average Salary", 75000, "Average annual salary"),
            ("Annual Salary Increase", 0.03, "Annual salary adjustment"),
            ("Benefits & Payroll Tax %", 0.25, "Benefits as % of salary"),
        ]
        
        start_row = 26
        for i, (label, default, desc) in enumerate(headcount_data):
            ws[f'B{start_row+i}'] = label
            ws[f'B{start_row+i}'].font = Font(bold=True)
            cell = ws[f'C{start_row+i}']
            cell.value = default
            self.style_builder.apply_input_style(cell)
            if 'Salary' in label and '%' not in label:
                cell.number_format = self.CUR_INT
            elif '%' in label:
                cell.number_format = '0.0%'
            ws[f'D{start_row+i}'] = desc
            ws[f'D{start_row+i}'].font = Font(italic=True, size=9, color=CorporateColors.SLATE_MEDIUM)
        
        ws.merge_cells('B32:D32')
        section = ws['B32']
        section.value = "Working Capital & Other Assumptions"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)

        # Row layout (34-40) — referenced by name elsewhere:
        #   C34 AR Days
        #   C35 Inventory Days
        #   C36 AP Days
        #   C37 CapEx % of Revenue
        #   C38 Depreciation Rate
        #   C39 Interest Rate on Debt
        #   C40 Effective Tax Rate
        wc_assumptions = [
            ("Accounts Receivable Days", 45, "Avg collection period (days)"),
            ("Inventory Days", 30, "Avg days of inventory on hand (0 for services)"),
            ("Accounts Payable Days", 30, "Avg days to pay suppliers"),
            ("CapEx % of Revenue", 0.03, "Annual capital expenditure as % of revenue"),
            ("Depreciation Rate (straight-line)", 0.20, "Annual depreciation on PP&E (20% = 5-yr life)"),
            ("Interest Rate on Debt", 0.06, "Effective cost of debt"),
            ("Effective Tax Rate", 0.25, "Corporate income tax rate"),
        ]

        start_row = 34
        for i, (label, default, desc) in enumerate(wc_assumptions):
            ws[f'B{start_row+i}'] = label
            ws[f'B{start_row+i}'].font = Font(bold=True)
            cell = ws[f'C{start_row+i}']
            cell.value = default
            self.style_builder.apply_input_style(cell)
            ws[f'D{start_row+i}'] = desc
            ws[f'D{start_row+i}'].font = Font(italic=True, size=9, color=CorporateColors.SLATE_MEDIUM)

        # Format: C34, C35, C36 are day counts; rest are percentages
        ws['C34'].number_format = '0'
        ws['C35'].number_format = '0'
        ws['C36'].number_format = '0'
        for r in [37, 38, 39, 40]:
            ws[f'C{r}'].number_format = '0.0%'

        ws.merge_cells('B42:D42')
        section = ws['B42']
        section.value = "Scenario Analysis Parameters"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)

        # Row layout (44-49): each scenario has a revenue and cost multiplier
        scenario_data = [
            ("Base Case Revenue Multiplier", 1.0, "Revenue multiplier for base case"),
            ("Optimistic Revenue Multiplier", 1.3, "Revenue multiplier for optimistic case"),
            ("Pessimistic Revenue Multiplier", 0.7, "Revenue multiplier for pessimistic case"),
            ("Base Case Cost Multiplier", 1.0, "Cost multiplier for base case"),
            ("Optimistic Cost Multiplier", 0.85, "Cost multiplier for optimistic case"),
            ("Pessimistic Cost Multiplier", 1.15, "Cost multiplier for pessimistic case"),
        ]

        start_row = 44
        for i, (label, default, desc) in enumerate(scenario_data):
            ws[f'B{start_row+i}'] = label
            ws[f'B{start_row+i}'].font = Font(bold=True)
            cell = ws[f'C{start_row+i}']
            cell.value = default
            self.style_builder.apply_input_style(cell)
            cell.number_format = '0.00'
            ws[f'D{start_row+i}'] = desc
            ws[f'D{start_row+i}'].font = Font(italic=True, size=9, color=CorporateColors.SLATE_MEDIUM)

        # Active Scenario switcher + LIVE multipliers that flow into P&L.
        # C52 = dropdown; C53/C54 = live revenue/cost multipliers resolved via CHOOSE.
        ws['B52'] = "Active Scenario"
        ws['B52'].font = Font(bold=True)
        ws['C52'] = "Base"
        self.style_builder.apply_input_style(ws['C52'])
        self.utils.add_data_validation(ws, 'C52', 'list', '"Base,Optimistic,Pessimistic"')
        ws['D52'] = "Switch Base/Optimistic/Pessimistic — flows through to P&L"
        ws['D52'].font = Font(italic=True, size=9, color=CorporateColors.SLATE_MEDIUM)

        ws['B53'] = "Live Revenue Multiplier"
        ws['B53'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)
        ws['C53'] = '=CHOOSE(MATCH($C$52,{"Base","Optimistic","Pessimistic"},0),$C$44,$C$45,$C$46)'
        ws['C53'].number_format = '0.00'
        ws['C53'].font = Font(bold=True, color=CorporateColors.TEAL)
        ws['D53'] = "Referenced by Revenue Model (do not edit directly)"
        ws['D53'].font = Font(italic=True, size=9, color=CorporateColors.SLATE_MEDIUM)

        ws['B54'] = "Live Cost Multiplier"
        ws['B54'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)
        ws['C54'] = '=CHOOSE(MATCH($C$52,{"Base","Optimistic","Pessimistic"},0),$C$47,$C$48,$C$49)'
        ws['C54'].number_format = '0.00'
        ws['C54'].font = Font(bold=True, color=CorporateColors.TEAL)
        ws['D54'] = "Referenced by P&L operating costs (do not edit directly)"
        ws['D54'].font = Font(italic=True, size=9, color=CorporateColors.SLATE_MEDIUM)

        self.utils.freeze_panes_at(ws, 'B7')
        self.utils.print_setup(ws, 'portrait')
    
    # =========================================================================
    # SHEET 4: REVENUE MODEL
    # =========================================================================
    def _create_revenue_model_sheet(self):
        """Create detailed revenue model sheet.

        Key rows (referenced from other sheets — do not reorder):
          Row 7-11  : Product line revenue (5 lines)
          Row 12    : TOTAL REVENUE (already scaled by Live Revenue Multiplier)
          Row 17    : Total Customers
          Row 18    : ARPU (Average Revenue Per Customer)
          Row 19    : MRR
          Row 20    : YoY Revenue Growth Rate
        """
        ws = self.wb.create_sheet("Revenue Model", 3)

        self.utils.set_column_widths(ws, {'A': 3, 'B': 30, 'C': 15, 'D': 15, 'E': 15, 'F': 15, 'G': 15, 'H': 3})

        ws.merge_cells('B2:G2')
        header = ws['B2']
        header.value = "REVENUE MODEL"
        self.style_builder.apply_header_style(header)
        ws.row_dimensions[2].height = 30

        ws.merge_cells('B4:G4')
        section = ws['B4']
        section.value = "Revenue by Product Line (scaled by active scenario)"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)

        # Year labels use self.years which include fiscal year (e.g. "Year 1 (2026)")
        headers = ['Product/Service'] + self.years
        for i, h in enumerate(headers):
            cell = ws.cell(row=6, column=2+i, value=h)
            cell.fill = PatternFill(start_color=CorporateColors.NAVY_DARK,
                                    end_color=CorporateColors.NAVY_DARK, fill_type='solid')
            cell.font = Font(bold=True, color=CorporateColors.WHITE)
            cell.alignment = Alignment(horizontal='center', vertical='center')

        products = ["Product Line A", "Product Line B", "Product Line C", "Service Revenue", "Other Revenue"]
        # Product-line share of total revenue — sums to 1.00 exactly.
        product_split = [0.40, 0.25, 0.20, 0.10, 0.05]

        start_row = 7
        # Formula pattern (year j, product i):
        #   = Year1Revenue * (1 + AnnualGrowth)^(j-1) * productShare_i * LiveRevenueMult
        # Year1Revenue  = Assumptions!$C$7
        # AnnualGrowth  = Assumptions!$C$8
        # LiveRevMult   = Assumptions!$C$53 (flows from Active Scenario)
        for i, product in enumerate(products):
            ws[f'B{start_row+i}'] = product
            ws[f'B{start_row+i}'].font = Font(bold=True)
            for j, col in enumerate(self.year_cols):
                year_index = j  # Year 1 uses exponent 0
                share = product_split[i]
                formula = (
                    f'=Assumptions!$C$7*(1+Assumptions!$C$8)^{year_index}'
                    f'*{share}*Assumptions!$C$53'
                )
                ws[f'{col}{start_row+i}'] = formula
                ws[f'{col}{start_row+i}'].number_format = self.CUR_INT

        # TOTAL REVENUE (row 12) — critical reference across the model
        ws['B12'] = 'TOTAL REVENUE'
        ws['B12'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)
        ws['B12'].fill = PatternFill(start_color=CorporateColors.MEDIUM_GRAY,
                                     end_color=CorporateColors.MEDIUM_GRAY, fill_type='solid')

        for col in self.year_cols:
            ws[f'{col}12'] = f'=SUM({col}7:{col}11)'
            ws[f'{col}12'].number_format = self.CUR_INT
            ws[f'{col}12'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)
            ws[f'{col}12'].fill = PatternFill(start_color=CorporateColors.MEDIUM_GRAY,
                                              end_color=CorporateColors.MEDIUM_GRAY, fill_type='solid')

        for row in range(6, 13):
            for col in ['B', 'C', 'D', 'E', 'F', 'G']:
                ws[f'{col}{row}'].border = BorderStyles.grid_border()

        ws.merge_cells('B15:G15')
        section = ws['B15']
        section.value = "Revenue Metrics"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)

        # Headers under Revenue Metrics
        ws['B16'] = 'Metric'
        for i, h in enumerate(self.years):
            ws.cell(row=16, column=3+i, value=h)
        for col in ['B', 'C', 'D', 'E', 'F', 'G']:
            ws[f'{col}16'].fill = PatternFill(start_color=CorporateColors.NAVY_MEDIUM,
                                              end_color=CorporateColors.NAVY_MEDIUM, fill_type='solid')
            ws[f'{col}16'].font = Font(bold=True, color=CorporateColors.WHITE)

        # Row 17: Total Customers = Revenue / ARPU_year
        # ARPU_year = Assumptions!$C$9 * (1+$C$10)^(year_index)
        ws['B17'] = 'Total Customers'
        ws['B17'].font = Font(bold=True)
        for j, col in enumerate(self.year_cols):
            ws[f'{col}17'] = (
                f'=IFERROR({col}12 / (Assumptions!$C$9 * '
                f'(1+Assumptions!$C$10)^{j}), 0)'
            )
            ws[f'{col}17'].number_format = '#,##0'

        # Row 18: ARPU (annual) = $C$9 * (1+$C$10)^year_index
        ws['B18'] = 'ARPU (Annual)'
        ws['B18'].font = Font(bold=True)
        for j, col in enumerate(self.year_cols):
            ws[f'{col}18'] = f'=Assumptions!$C$9 * (1+Assumptions!$C$10)^{j}'
            ws[f'{col}18'].number_format = self.CUR_DEC

        # Row 19: MRR (avg) = Annual Revenue / 12
        ws['B19'] = 'Monthly Recurring Revenue (Avg)'
        ws['B19'].font = Font(bold=True)
        for j, col in enumerate(self.year_cols):
            ws[f'{col}19'] = f'={col}12/12'
            ws[f'{col}19'].number_format = self.CUR_INT

        # Row 20: YoY Revenue Growth (Year 1 = N/A)
        ws['B20'] = 'Revenue Growth Rate (YoY)'
        ws['B20'].font = Font(bold=True)
        for j, col in enumerate(self.year_cols):
            if j == 0:
                ws[f'{col}20'] = 'N/A'
            else:
                prev = self.year_cols[j-1]
                ws[f'{col}20'] = f'=IFERROR(({col}12-{prev}12)/{prev}12, "N/A")'
            ws[f'{col}20'].number_format = '0.0%'

        # Scenario comparison table — now uses the updated assumption rows
        # (C44/C45/C46 for revenue multipliers, C47/C48/C49 for cost multipliers).
        ws.merge_cells('B23:G23')
        section = ws['B23']
        section.value = "Scenario Analysis - Total Revenue (Comparison)"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)

        scenarios = ['Base Case', 'Optimistic', 'Pessimistic']
        scenario_multipliers = ['Assumptions!$C$44', 'Assumptions!$C$45', 'Assumptions!$C$46']

        ws['B25'] = 'Scenario'
        for i, h in enumerate(self.years):
            ws.cell(row=25, column=3+i, value=h)

        for col in ['B', 'C', 'D', 'E', 'F', 'G']:
            ws[f'{col}25'].fill = PatternFill(start_color=CorporateColors.NAVY_MEDIUM,
                                              end_color=CorporateColors.NAVY_MEDIUM, fill_type='solid')
            ws[f'{col}25'].font = Font(bold=True, color=CorporateColors.WHITE)

        # Each scenario row shows what Total Revenue would be under that scenario.
        # We compute the "un-scaled" base (dividing out the live multiplier) and
        # re-scale by the hypothetical scenario multiplier, so all three rows are
        # directly comparable regardless of the active scenario.
        for i, (scenario, multiplier) in enumerate(zip(scenarios, scenario_multipliers)):
            ws[f'B{26+i}'] = scenario
            ws[f'B{26+i}'].font = Font(bold=True)
            for j, col in enumerate(self.year_cols):
                ws[f'{col}{26+i}'] = (
                    f'=IFERROR({col}12 / Assumptions!$C$53 * {multiplier}, 0)'
                )
                ws[f'{col}{26+i}'].number_format = self.CUR_INT

        self.utils.freeze_panes_at(ws, 'C7')
        self.utils.print_setup(ws, 'landscape')

    # =========================================================================
    # SHEET 5: FINANCIAL PROJECTIONS
    # =========================================================================
    def _create_financial_projections_sheet(self):
        """Create comprehensive financial projections (P&L + Cash Flow).

        P&L ROW LAYOUT (v4 — referenced by name from other sheets, DO NOT reorder):
          Row 7  Revenue                     (from Revenue Model row 12)
          Row 8  Cost of Goods Sold
          Row 9  Gross Profit                <-- Exec Summary refs 9
          Row 10 Gross Margin %
          Row 13 Marketing & Sales           (× Live Cost Multiplier)
          Row 14 Research & Development      (× Live Cost Multiplier)
          Row 15 General & Administrative    (× Live Cost Multiplier)
          Row 16 Salaries & Benefits         (× Live Cost Multiplier)
          Row 17 Depreciation & Amortization   [NEW]
          Row 18 Total Operating Expenses
          Row 20 Operating Income (EBIT)
          Row 21 Operating Margin %
          Row 23 EBITDA = EBIT + D&A           <-- Exec Summary refs 23
          Row 24 EBITDA Margin %
          Row 26 Interest Expense (negative)
          Row 27 Pre-tax Income = EBIT + Interest  [NEW]
          Row 28 Income Tax Expense (on pre-tax, not EBIT)
          Row 30 NET INCOME                    <-- Exec Summary refs 30
          Row 31 Net Margin %

        CASH FLOW ROW LAYOUT:
          Row 34 Cash Flow Statement (header)
          Row 37 Net Income                  (ref P&L 30)
          Row 38 + D&A (add back)            (ref P&L 17)
          Row 39 Changes in Working Capital  (AR + Inv - AP days model)
          Row 40 Cash from Operations
          Row 42 Capital Expenditures        (-CapEx% × Revenue)
          Row 43 Cash from Investing
          Row 45 Proceeds from Financing     (Funding Y1 only)
          Row 46 Debt Service (interest)
          Row 47 Cash from Financing
          Row 49 Net Change in Cash
          Row 51 Beginning Cash Balance
          Row 52 ENDING CASH BALANCE         <-- Balance Sheet refs 52
        """
        ws = self.wb.create_sheet("Financial Projections", 4)

        self.utils.set_column_widths(ws, {'A': 3, 'B': 35, 'C': 15, 'D': 15, 'E': 15, 'F': 15, 'G': 15, 'H': 3})

        ws.merge_cells('B2:G2')
        header = ws['B2']
        header.value = "FINANCIAL PROJECTIONS"
        self.style_builder.apply_header_style(header)
        ws.row_dimensions[2].height = 30

        # -------- INCOME STATEMENT --------
        ws.merge_cells('B4:G4')
        section = ws['B4']
        section.value = "Income Statement"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)

        headers = ['Line Item'] + self.years
        for i, h in enumerate(headers):
            cell = ws.cell(row=6, column=2+i, value=h)
            cell.fill = PatternFill(start_color=CorporateColors.NAVY_DARK,
                                    end_color=CorporateColors.NAVY_DARK, fill_type='solid')
            cell.font = Font(bold=True, color=CorporateColors.WHITE)
            cell.alignment = Alignment(horizontal='center', vertical='center')

        # Live cost multiplier reference (from scenario switcher)
        COST_MULT = "Assumptions!$C$54"

        # Row 7 - Revenue (pulls from Revenue Model which already has the live REVENUE multiplier baked in)
        ws['B7'] = 'Revenue'
        ws['B7'].font = Font(bold=True)
        for col in self.year_cols:
            ws[f'{col}7'] = f"='Revenue Model'!{col}12"
            ws[f'{col}7'].number_format = self.CUR_INT

        # Row 8 - COGS = Revenue × COGS% × Live Cost Multiplier
        ws['B8'] = 'Cost of Goods Sold'
        ws['B8'].font = Font(bold=True)
        for col in self.year_cols:
            ws[f'{col}8'] = f'={col}7*Assumptions!$C$16*{COST_MULT}'
            ws[f'{col}8'].number_format = self.CUR_INT

        # Row 9 - Gross Profit
        ws['B9'] = 'Gross Profit'
        ws['B9'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)
        ws['B9'].fill = PatternFill(start_color=CorporateColors.LIGHT_GRAY, fill_type='solid')
        for col in self.year_cols:
            ws[f'{col}9'] = f'={col}7-{col}8'
            ws[f'{col}9'].number_format = self.CUR_INT
            ws[f'{col}9'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)
            ws[f'{col}9'].fill = PatternFill(start_color=CorporateColors.LIGHT_GRAY, fill_type='solid')

        # Row 10 - Gross Margin %
        ws['B10'] = 'Gross Margin %'
        ws['B10'].font = Font(bold=True, italic=True)
        for col in self.year_cols:
            ws[f'{col}10'] = f'=IFERROR({col}9/{col}7,0)'
            ws[f'{col}10'].number_format = '0.0%'
            ws[f'{col}10'].font = Font(italic=True)

        # Row 12 - OPEX header
        ws['B12'] = 'OPERATING EXPENSES'
        ws['B12'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)

        # Rows 13-16 - opex items (all scaled by cost multiplier)
        opex_items = [
            ("Marketing & Sales", "Assumptions!$C$19"),
            ("Research & Development", "Assumptions!$C$20"),
            ("General & Administrative", "Assumptions!$C$21"),
            ("Salaries & Benefits", None),
        ]

        start_row = 13
        for i, (label, pct_ref) in enumerate(opex_items):
            ws[f'B{start_row+i}'] = label
            ws[f'B{start_row+i}'].font = Font(bold=True)
            for j, col in enumerate(self.year_cols):
                if pct_ref:
                    ws[f'{col}{start_row+i}'] = f'={col}7*{pct_ref}*{COST_MULT}'
                else:
                    # Fix for v3 bug: parentheses around (headcount) were missing,
                    # so "Assumptions!$C$26+0*..." evaluated as "5 + 0" = 5 instead
                    # of "5 × 75000 × 1.25" = 468,750. Also apply annual salary
                    # increase (Assumptions!$C$28), which v3 ignored entirely.
                    headcount = f"(Assumptions!$C$26+{j})"
                    salary_growth = f"(1+Assumptions!$C$28)^{j}"
                    avg_salary = f"Assumptions!$C$27*{salary_growth}"
                    benefits = "Assumptions!$C$29"
                    ws[f'{col}{start_row+i}'] = (
                        f'={headcount}*{avg_salary}*(1+{benefits})*{COST_MULT}'
                    )
                ws[f'{col}{start_row+i}'].number_format = self.CUR_INT

        # Row 17 - Depreciation & Amortization (NEW in v4)
        # Straight-line depreciation over 1/DepRate years. Applied to the
        # running gross PP&E balance: D&A_y = Cum(CapEx_1..y) × DepRate.
        # For a 5-year horizon with 20% rate (5-year asset life), D&A in the
        # early years is materially less than CapEx, so Net PP&E is positive.
        ws['B17'] = 'Depreciation & Amortization'
        ws['B17'].font = Font(bold=True)
        for j, col in enumerate(self.year_cols):
            # Sum of Revenue × CapEx% for years 1..current — matches the
            # Gross PP&E line on the Balance Sheet (same cumulative CapEx).
            capex_cum = "+".join(
                f"{self.year_cols[k]}7*Assumptions!$C$37"
                for k in range(j + 1)
            )
            ws[f'{col}17'] = f'=({capex_cum})*Assumptions!$C$38'
            ws[f'{col}17'].number_format = self.CUR_INT

        # Row 18 - Total OpEx
        ws['B18'] = 'Total Operating Expenses'
        ws['B18'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)
        ws['B18'].fill = PatternFill(start_color=CorporateColors.LIGHT_GRAY, fill_type='solid')
        for col in self.year_cols:
            ws[f'{col}18'] = f'=SUM({col}13:{col}17)'
            ws[f'{col}18'].number_format = self.CUR_INT
            ws[f'{col}18'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)
            ws[f'{col}18'].fill = PatternFill(start_color=CorporateColors.LIGHT_GRAY, fill_type='solid')

        # Row 20 - EBIT
        ws['B20'] = 'Operating Income (EBIT)'
        ws['B20'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)
        for col in self.year_cols:
            ws[f'{col}20'] = f'={col}9-{col}18'
            ws[f'{col}20'].number_format = self.CUR_INT
            ws[f'{col}20'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)

        # Row 21 - Operating Margin %
        ws['B21'] = 'Operating Margin %'
        ws['B21'].font = Font(bold=True, italic=True)
        for col in self.year_cols:
            ws[f'{col}21'] = f'=IFERROR({col}20/{col}7,0)'
            ws[f'{col}21'].number_format = '0.0%'
            ws[f'{col}21'].font = Font(italic=True)

        # Row 23 - EBITDA = EBIT + D&A  [FIXED — was hardcoded 2% of revenue]
        ws['B23'] = 'EBITDA'
        ws['B23'].font = Font(bold=True, color=CorporateColors.TEAL)
        for col in self.year_cols:
            ws[f'{col}23'] = f'={col}20+{col}17'
            ws[f'{col}23'].number_format = self.CUR_INT
            ws[f'{col}23'].font = Font(bold=True, color=CorporateColors.TEAL)

        # Row 24 - EBITDA Margin %
        ws['B24'] = 'EBITDA Margin %'
        ws['B24'].font = Font(bold=True, italic=True, color=CorporateColors.TEAL)
        for col in self.year_cols:
            ws[f'{col}24'] = f'=IFERROR({col}23/{col}7,0)'
            ws[f'{col}24'].number_format = '0.0%'
            ws[f'{col}24'].font = Font(italic=True, color=CorporateColors.TEAL)

        # Row 26 - Interest Expense (stored as negative) = -Rate × LT Debt.
        # FIX (v4.1): previously this was -Rate × Total Funding Raised. But the
        # $500K funding is classified as Paid-in Capital (equity) on the Balance
        # Sheet and as Seed/Series A investors on the Cap Table — equity does
        # not pay interest. Users modeling debt should enter an amount on the
        # Balance Sheet's Long-term Debt row (row 21); with the default of 0,
        # interest defaults to 0.
        ws['B26'] = 'Interest Expense'
        ws['B26'].font = Font(bold=True)
        for col in self.year_cols:
            ws[f'{col}26'] = f"=-Assumptions!$C$39*'Balance Sheet'!{col}21"
            ws[f'{col}26'].number_format = self.CUR_INT

        # Row 27 - Pre-tax Income = EBIT + Interest (interest already negative)  [NEW]
        ws['B27'] = 'Pre-tax Income'
        ws['B27'].font = Font(bold=True)
        for col in self.year_cols:
            ws[f'{col}27'] = f'={col}20+{col}26'
            ws[f'{col}27'].number_format = self.CUR_INT

        # Row 28 - Tax on PRE-TAX income, not EBIT  [FIXED]
        ws['B28'] = 'Income Tax Expense'
        ws['B28'].font = Font(bold=True)
        for col in self.year_cols:
            ws[f'{col}28'] = f'=IF({col}27>0,{col}27*Assumptions!$C$40,0)'
            ws[f'{col}28'].number_format = self.CUR_INT

        # Row 30 - NET INCOME = Pre-tax - Tax
        ws['B30'] = 'NET INCOME'
        ws['B30'].font = Font(bold=True, color=CorporateColors.NAVY_DARK, size=12)
        ws['B30'].fill = PatternFill(start_color=CorporateColors.MEDIUM_GRAY, fill_type='solid')
        for col in self.year_cols:
            ws[f'{col}30'] = f'={col}27-{col}28'
            ws[f'{col}30'].number_format = self.CUR_INT
            ws[f'{col}30'].font = Font(bold=True, color=CorporateColors.NAVY_DARK, size=12)
            ws[f'{col}30'].fill = PatternFill(start_color=CorporateColors.MEDIUM_GRAY, fill_type='solid')

        # Row 31 - Net Margin %
        ws['B31'] = 'Net Margin %'
        ws['B31'].font = Font(bold=True, italic=True)
        for col in self.year_cols:
            ws[f'{col}31'] = f'=IFERROR({col}30/{col}7,0)'
            ws[f'{col}31'].number_format = '0.0%'
            ws[f'{col}31'].font = Font(italic=True)

        for row in range(6, 32):
            for col in ['B', 'C', 'D', 'E', 'F', 'G']:
                if ws[f'{col}{row}'].value is not None:
                    ws[f'{col}{row}'].border = BorderStyles.grid_border()

        # -------- CASH FLOW STATEMENT --------
        ws.merge_cells('B34:G34')
        section = ws['B34']
        section.value = "Cash Flow Statement"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)

        for i, h in enumerate(headers):
            cell = ws.cell(row=36, column=2+i, value=h)
            cell.fill = PatternFill(start_color=CorporateColors.NAVY_DARK, fill_type='solid')
            cell.font = Font(bold=True, color=CorporateColors.WHITE)
            cell.alignment = Alignment(horizontal='center', vertical='center')

        # Row 37 - Net Income (ref P&L row 30)
        ws['B37'] = 'Net Income'
        ws['B37'].font = Font(bold=True)
        for col in self.year_cols:
            ws[f'{col}37'] = f'={col}30'
            ws[f'{col}37'].number_format = self.CUR_INT

        # Row 38 - D&A add-back (ref P&L row 17)
        ws['B38'] = '(+) Depreciation & Amortization'
        ws['B38'].font = Font(bold=True)
        for col in self.year_cols:
            ws[f'{col}38'] = f'={col}17'
            ws[f'{col}38'].number_format = self.CUR_INT

        # Row 39 - Changes in Working Capital  [FIXED]
        # Working Capital = AR + Inventory - AP
        #   AR_y        = Revenue_y × AR_days / 365
        #   Inventory_y = COGS_y    × Inv_days / 365
        #   AP_y        = COGS_y    × AP_days / 365
        # ΔWC_cash = -(WC_y - WC_{y-1});  for Year 1, WC_0 = 0 so ΔWC_cash = -WC_Y1.
        ws['B39'] = '(-) Change in Working Capital'
        ws['B39'].font = Font(bold=True)
        def wc_expr(col):
            """Build WC = AR + Inv - AP for a given year column."""
            return (f"({col}7*Assumptions!$C$34/365"
                    f"+{col}8*Assumptions!$C$35/365"
                    f"-{col}8*Assumptions!$C$36/365)")
        for j, col in enumerate(self.year_cols):
            if j == 0:
                # Year 1: -WC_Y1 (assumes zero opening balances)
                ws[f'{col}39'] = f'=-({wc_expr(col)})'
            else:
                prev = self.year_cols[j-1]
                ws[f'{col}39'] = f'=-({wc_expr(col)}-{wc_expr(prev)})'
            ws[f'{col}39'].number_format = self.CUR_INT

        # Row 40 - Cash from Operations
        ws['B40'] = 'Cash from Operations'
        ws['B40'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)
        ws['B40'].fill = PatternFill(start_color=CorporateColors.LIGHT_GRAY, fill_type='solid')
        for col in self.year_cols:
            ws[f'{col}40'] = f'=SUM({col}37:{col}39)'
            ws[f'{col}40'].number_format = self.CUR_INT
            ws[f'{col}40'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)
            ws[f'{col}40'].fill = PatternFill(start_color=CorporateColors.LIGHT_GRAY, fill_type='solid')

        # Row 42 - CapEx (negative) = -Revenue × CapEx%
        ws['B42'] = 'Capital Expenditures'
        ws['B42'].font = Font(bold=True)
        for col in self.year_cols:
            ws[f'{col}42'] = f'=-{col}7*Assumptions!$C$37'
            ws[f'{col}42'].number_format = self.CUR_INT

        # Row 43 - Cash from Investing
        ws['B43'] = 'Cash from Investing'
        ws['B43'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)
        for col in self.year_cols:
            ws[f'{col}43'] = f'={col}42'
            ws[f'{col}43'].number_format = self.CUR_INT
            ws[f'{col}43'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)

        # Row 45 - Proceeds from Financing (Year 1 only)
        ws['B45'] = 'Proceeds from Financing'
        ws['B45'].font = Font(bold=True)
        for i, col in enumerate(self.year_cols):
            if i == 0:
                ws[f'{col}45'] = "='Funding Requirements'!$C$6"
            else:
                ws[f'{col}45'] = 0
            ws[f'{col}45'].number_format = self.CUR_INT

        # Row 46 - Debt Principal Repayment (placeholder: 0). NOTE: interest is
        # already expensed in P&L row 26 and flows through Net Income; it must
        # NOT be subtracted again here, or the Balance Sheet will not balance.
        ws['B46'] = 'Debt Principal Repayment'
        ws['B46'].font = Font(bold=True)
        for col in self.year_cols:
            ws[f'{col}46'] = 0
            ws[f'{col}46'].number_format = self.CUR_INT

        # Row 47 - Cash from Financing
        ws['B47'] = 'Cash from Financing'
        ws['B47'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)
        for col in self.year_cols:
            ws[f'{col}47'] = f'=SUM({col}45:{col}46)'
            ws[f'{col}47'].number_format = self.CUR_INT
            ws[f'{col}47'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)

        # Row 49 - Net Change in Cash
        ws['B49'] = 'Net Change in Cash'
        ws['B49'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)
        for col in self.year_cols:
            ws[f'{col}49'] = f'={col}40+{col}43+{col}47'
            ws[f'{col}49'].number_format = self.CUR_INT
            ws[f'{col}49'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)

        # Row 51 - Beginning Cash Balance
        ws['B51'] = 'Beginning Cash Balance'
        ws['B51'].font = Font(bold=True)
        for i, col in enumerate(self.year_cols):
            if i == 0:
                ws[f'{col}51'] = 0  # Opening cash before funding
            else:
                prev_col = self.year_cols[i-1]
                ws[f'{col}51'] = f'={prev_col}52'
            ws[f'{col}51'].number_format = self.CUR_INT

        # Row 52 - ENDING CASH BALANCE
        ws['B52'] = 'ENDING CASH BALANCE'
        ws['B52'].font = Font(bold=True, color=CorporateColors.NAVY_DARK, size=12)
        ws['B52'].fill = PatternFill(start_color=CorporateColors.MEDIUM_GRAY, fill_type='solid')
        for col in self.year_cols:
            ws[f'{col}52'] = f'={col}51+{col}49'
            ws[f'{col}52'].number_format = self.CUR_INT
            ws[f'{col}52'].font = Font(bold=True, color=CorporateColors.NAVY_DARK, size=12)
            ws[f'{col}52'].fill = PatternFill(start_color=CorporateColors.MEDIUM_GRAY, fill_type='solid')

        for row in range(36, 53):
            for col in ['B', 'C', 'D', 'E', 'F', 'G']:
                if ws[f'{col}{row}'].value is not None:
                    ws[f'{col}{row}'].border = BorderStyles.grid_border()

        self.utils.add_conditional_formatting_positive_negative(ws, 'C49:G49')
        self.utils.freeze_panes_at(ws, 'C7')
        self.utils.print_setup(ws, 'landscape')

    # =========================================================================
    # SHEET 6: BALANCE SHEET (NEW in v4)
    # =========================================================================
    def _create_balance_sheet(self):
        """Create Balance Sheet with A = L + E reconciliation check.

        Built from primary statements:
          Cash            <- Financial Projections row 52 (ending cash balance)
          AR              <- Revenue × AR days / 365          (P&L row 7)
          Inventory       <- COGS × Inventory days / 365      (P&L row 8)
          Gross PP&E      <- cumulative CapEx from Year 1
          Accum. Dep.     <- cumulative D&A from Year 1       (P&L row 17)
          Net PP&E        <- Gross PP&E - Accum. Dep.
          AP              <- COGS × AP days / 365
          Paid-in Capital <- Funding Required (constant Y1+)
          Retained Earn.  <- cumulative Net Income            (P&L row 30)
          Check           <- Assets - (Liabilities + Equity)  (should = 0)
        """
        ws = self.wb.create_sheet("Balance Sheet", 5)

        self.utils.set_column_widths(ws, {'A': 3, 'B': 35, 'C': 15, 'D': 15,
                                          'E': 15, 'F': 15, 'G': 15, 'H': 3})

        # Header
        ws.merge_cells('B2:G2')
        header = ws['B2']
        header.value = "BALANCE SHEET"
        self.style_builder.apply_header_style(header)
        ws.row_dimensions[2].height = 30

        ws.merge_cells('B4:G4')
        sub = ws['B4']
        sub.value = "Statement of Financial Position — As at end of each fiscal year"
        self.style_builder.apply_subheader_style(sub, CorporateColors.NAVY_LIGHT)

        # Year column headers
        col_headers = ['Line Item'] + self.years
        for i, h in enumerate(col_headers):
            cell = ws.cell(row=6, column=2+i, value=h)
            cell.fill = PatternFill(start_color=CorporateColors.NAVY_DARK,
                                    end_color=CorporateColors.NAVY_DARK, fill_type='solid')
            cell.font = Font(bold=True, color=CorporateColors.WHITE)
            cell.alignment = Alignment(horizontal='center', vertical='center')

        fp = "'Financial Projections'"  # alias

        # ------------- ASSETS -------------
        ws['B7'] = 'ASSETS'
        ws['B7'].font = Font(bold=True, color=CorporateColors.NAVY_DARK, size=12)
        ws['B7'].fill = PatternFill(start_color=CorporateColors.MEDIUM_GRAY, fill_type='solid')

        # Row 9: Cash  (<- Financial Projections ending cash row 52)
        ws['B9'] = 'Cash and Cash Equivalents'
        ws['B9'].font = Font(bold=True)
        for col in self.year_cols:
            ws[f'{col}9'] = f'={fp}!{col}52'
            ws[f'{col}9'].number_format = self.CUR_INT

        # Row 10: Accounts Receivable = Revenue × AR_days/365
        ws['B10'] = 'Accounts Receivable'
        ws['B10'].font = Font(bold=True)
        for col in self.year_cols:
            ws[f'{col}10'] = f'={fp}!{col}7*Assumptions!$C$34/365'
            ws[f'{col}10'].number_format = self.CUR_INT

        # Row 11: Inventory = COGS × Inv_days/365
        ws['B11'] = 'Inventory'
        ws['B11'].font = Font(bold=True)
        for col in self.year_cols:
            ws[f'{col}11'] = f'={fp}!{col}8*Assumptions!$C$35/365'
            ws[f'{col}11'].number_format = self.CUR_INT

        # Row 12: Total Current Assets
        ws['B12'] = 'Total Current Assets'
        ws['B12'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)
        ws['B12'].fill = PatternFill(start_color=CorporateColors.LIGHT_GRAY, fill_type='solid')
        for col in self.year_cols:
            ws[f'{col}12'] = f'=SUM({col}9:{col}11)'
            ws[f'{col}12'].number_format = self.CUR_INT
            ws[f'{col}12'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)
            ws[f'{col}12'].fill = PatternFill(start_color=CorporateColors.LIGHT_GRAY, fill_type='solid')

        # Row 14: Gross PP&E = cumulative CapEx.
        # CapEx each year = Revenue × CapEx% (positive here).
        ws['B14'] = 'Gross Property, Plant & Equipment'
        ws['B14'].font = Font(bold=True)
        for j, col in enumerate(self.year_cols):
            # Sum CapEx from year 1 to current year: sum of Rev_i × CapEx%
            rev_sum = "+".join(
                f"{self.year_cols[k]}7" for k in range(j + 1)
            )
            # Use cross-sheet references to P&L row 7 (Revenue)
            rev_sum_ref = "+".join(
                f"{fp}!{self.year_cols[k]}7" for k in range(j + 1)
            )
            ws[f'{col}14'] = f'=({rev_sum_ref})*Assumptions!$C$37'
            ws[f'{col}14'].number_format = self.CUR_INT

        # Row 15: Accumulated Depreciation = cumulative D&A (ref FP row 17)
        ws['B15'] = '(-) Accumulated Depreciation'
        ws['B15'].font = Font(bold=True)
        for j, col in enumerate(self.year_cols):
            da_sum_ref = "+".join(
                f"{fp}!{self.year_cols[k]}17" for k in range(j + 1)
            )
            ws[f'{col}15'] = f'=-({da_sum_ref})'
            ws[f'{col}15'].number_format = self.CUR_INT

        # Row 16: Net PP&E
        ws['B16'] = 'Net Property, Plant & Equipment'
        ws['B16'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)
        ws['B16'].fill = PatternFill(start_color=CorporateColors.LIGHT_GRAY, fill_type='solid')
        for col in self.year_cols:
            ws[f'{col}16'] = f'={col}14+{col}15'
            ws[f'{col}16'].number_format = self.CUR_INT
            ws[f'{col}16'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)
            ws[f'{col}16'].fill = PatternFill(start_color=CorporateColors.LIGHT_GRAY, fill_type='solid')

        # Row 17: TOTAL ASSETS
        ws['B17'] = 'TOTAL ASSETS'
        ws['B17'].font = Font(bold=True, color=CorporateColors.NAVY_DARK, size=12)
        ws['B17'].fill = PatternFill(start_color=CorporateColors.MEDIUM_GRAY, fill_type='solid')
        for col in self.year_cols:
            ws[f'{col}17'] = f'={col}12+{col}16'
            ws[f'{col}17'].number_format = self.CUR_INT
            ws[f'{col}17'].font = Font(bold=True, color=CorporateColors.NAVY_DARK, size=12)
            ws[f'{col}17'].fill = PatternFill(start_color=CorporateColors.MEDIUM_GRAY, fill_type='solid')

        # ------------- LIABILITIES -------------
        ws['B19'] = 'LIABILITIES'
        ws['B19'].font = Font(bold=True, color=CorporateColors.NAVY_DARK, size=12)
        ws['B19'].fill = PatternFill(start_color=CorporateColors.MEDIUM_GRAY, fill_type='solid')

        # Row 20: Accounts Payable = COGS × AP_days/365
        ws['B20'] = 'Accounts Payable'
        ws['B20'].font = Font(bold=True)
        for col in self.year_cols:
            ws[f'{col}20'] = f'={fp}!{col}8*Assumptions!$C$36/365'
            ws[f'{col}20'].number_format = self.CUR_INT

        # Row 21: Long-term Debt (placeholder, user enters manually)
        ws['B21'] = 'Long-term Debt'
        ws['B21'].font = Font(bold=True)
        for col in self.year_cols:
            ws[f'{col}21'] = 0
            ws[f'{col}21'].number_format = self.CUR_INT
            self.style_builder.apply_input_style(ws[f'{col}21'])
            ws[f'{col}21'].number_format = self.CUR_INT  # re-apply after input styling

        # Row 22: TOTAL LIABILITIES
        ws['B22'] = 'TOTAL LIABILITIES'
        ws['B22'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)
        ws['B22'].fill = PatternFill(start_color=CorporateColors.LIGHT_GRAY, fill_type='solid')
        for col in self.year_cols:
            ws[f'{col}22'] = f'=SUM({col}20:{col}21)'
            ws[f'{col}22'].number_format = self.CUR_INT
            ws[f'{col}22'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)
            ws[f'{col}22'].fill = PatternFill(start_color=CorporateColors.LIGHT_GRAY, fill_type='solid')

        # ------------- EQUITY -------------
        ws['B24'] = 'EQUITY'
        ws['B24'].font = Font(bold=True, color=CorporateColors.NAVY_DARK, size=12)
        ws['B24'].fill = PatternFill(start_color=CorporateColors.MEDIUM_GRAY, fill_type='solid')

        # Row 25: Paid-in Capital (equals funding raised in Year 1, carried forward)
        ws['B25'] = 'Paid-in Capital'
        ws['B25'].font = Font(bold=True)
        for col in self.year_cols:
            ws[f'{col}25'] = "='Funding Requirements'!$C$6"
            ws[f'{col}25'].number_format = self.CUR_INT

        # Row 26: Retained Earnings = cumulative Net Income
        ws['B26'] = 'Retained Earnings'
        ws['B26'].font = Font(bold=True)
        for j, col in enumerate(self.year_cols):
            ni_sum_ref = "+".join(
                f"{fp}!{self.year_cols[k]}30" for k in range(j + 1)
            )
            ws[f'{col}26'] = f'={ni_sum_ref}'
            ws[f'{col}26'].number_format = self.CUR_INT

        # Row 27: TOTAL EQUITY
        ws['B27'] = 'TOTAL EQUITY'
        ws['B27'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)
        ws['B27'].fill = PatternFill(start_color=CorporateColors.LIGHT_GRAY, fill_type='solid')
        for col in self.year_cols:
            ws[f'{col}27'] = f'=SUM({col}25:{col}26)'
            ws[f'{col}27'].number_format = self.CUR_INT
            ws[f'{col}27'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)
            ws[f'{col}27'].fill = PatternFill(start_color=CorporateColors.LIGHT_GRAY, fill_type='solid')

        # Row 29: TOTAL L + E (should equal TOTAL ASSETS)
        ws['B29'] = 'TOTAL LIABILITIES + EQUITY'
        ws['B29'].font = Font(bold=True, color=CorporateColors.NAVY_DARK, size=12)
        ws['B29'].fill = PatternFill(start_color=CorporateColors.MEDIUM_GRAY, fill_type='solid')
        for col in self.year_cols:
            ws[f'{col}29'] = f'={col}22+{col}27'
            ws[f'{col}29'].number_format = self.CUR_INT
            ws[f'{col}29'].font = Font(bold=True, color=CorporateColors.NAVY_DARK, size=12)
            ws[f'{col}29'].fill = PatternFill(start_color=CorporateColors.MEDIUM_GRAY, fill_type='solid')

        # --------- RECONCILIATION CHECK ---------
        ws['B31'] = 'Balance Check (A - L - E)'
        ws['B31'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)
        for col in self.year_cols:
            ws[f'{col}31'] = f'=ROUND({col}17-{col}29, 2)'
            ws[f'{col}31'].number_format = self.CUR_INT
            ws[f'{col}31'].font = Font(bold=True)

        ws['B32'] = 'Balanced?'
        ws['B32'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)
        for col in self.year_cols:
            # Tolerant to tiny rounding: call balanced if |diff| < 1 currency unit
            ws[f'{col}32'] = f'=IF(ABS({col}31)<1,"✓ BALANCED","✗ UNBALANCED")'
            ws[f'{col}32'].font = Font(bold=True)
            ws[f'{col}32'].alignment = Alignment(horizontal='center')

        # Conditional formatting on the check row: green if ~0, red otherwise
        green_ok = CellIsRule(
            operator='between', formula=['-1', '1'],
            fill=PatternFill(start_color='C6EFCE', end_color='C6EFCE', fill_type='solid'),
            font=Font(color='006100', bold=True)
        )
        red_bad = CellIsRule(
            operator='notBetween', formula=['-1', '1'],
            fill=PatternFill(start_color='FFC7CE', end_color='FFC7CE', fill_type='solid'),
            font=Font(color='9C0006', bold=True)
        )
        ws.conditional_formatting.add('C31:G31', green_ok)
        ws.conditional_formatting.add('C31:G31', red_bad)
        ws.conditional_formatting.add('C32:G32', green_ok)
        ws.conditional_formatting.add('C32:G32', red_bad)

        # Borders
        for row in range(6, 33):
            for col in ['B', 'C', 'D', 'E', 'F', 'G']:
                if ws[f'{col}{row}'].value is not None:
                    ws[f'{col}{row}'].border = BorderStyles.grid_border()

        self.utils.freeze_panes_at(ws, 'C7')
        self.utils.print_setup(ws, 'landscape')

    # =========================================================================
    # SHEET 7: UNIT ECONOMICS
    # =========================================================================
    def _create_unit_economics_sheet(self):
        """Create unit economics analysis sheet."""
        ws = self.wb.create_sheet("Unit Economics", 6)
        
        self.utils.set_column_widths(ws, {'A': 3, 'B': 35, 'C': 18, 'D': 40, 'E': 3})
        
        ws.merge_cells('B2:D2')
        header = ws['B2']
        header.value = "UNIT ECONOMICS"
        self.style_builder.apply_header_style(header)
        ws.row_dimensions[2].height = 30
        
        ws.merge_cells('B4:D4')
        section = ws['B4']
        section.value = "Customer Acquisition Cost (CAC)"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        cac_components = [
            ("Marketing Spend", "='Financial Projections'!C13", "Annual marketing and sales expenses"),
            ("New Customers Acquired", "='Revenue Model'!C17", "Number of new customers in Year 1"),
            ("CAC", "=C6/C7", "Cost to acquire one customer"),
        ]
        
        start_row = 6
        for i, (label, formula, desc) in enumerate(cac_components):
            ws[f'B{start_row+i}'] = label
            ws[f'B{start_row+i}'].font = Font(bold=True)
            ws[f'C{start_row+i}'] = formula
            if 'CAC' in label:
                ws[f'C{start_row+i}'].number_format = self.CUR_DEC
                ws[f'C{start_row+i}'].font = Font(bold=True, color=CorporateColors.NAVY_DARK, size=12)
            elif 'Spend' in label:
                ws[f'C{start_row+i}'].number_format = self.CUR_INT
            else:
                ws[f'C{start_row+i}'].number_format = '#,##0'
            ws[f'D{start_row+i}'] = desc
            ws[f'D{start_row+i}'].font = Font(italic=True, size=9, color=CorporateColors.SLATE_MEDIUM)
        
        ws.merge_cells('B11:D11')
        section = ws['B11']
        section.value = "Lifetime Value (LTV)"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        ltv_components = [
            ("Average Revenue per Customer", "='Revenue Model'!C18", "Annual revenue per customer"),
            ("Gross Margin", "=Assumptions!$C$17", "Gross margin percentage"),
            ("Annual Profit per Customer", "=C13*C14", "Profit contribution per customer per year"),
            ("Customer Lifetime (Years)", "=1/(1-Assumptions!$C$11)", "Average customer lifetime"),
            ("LTV", "=C15*C16", "Total lifetime value of a customer"),
        ]
        
        start_row = 13
        for i, (label, formula, desc) in enumerate(ltv_components):
            ws[f'B{start_row+i}'] = label
            ws[f'B{start_row+i}'].font = Font(bold=True)
            ws[f'C{start_row+i}'] = formula
            if 'LTV' in label:
                ws[f'C{start_row+i}'].number_format = self.CUR_DEC
                ws[f'C{start_row+i}'].font = Font(bold=True, color=CorporateColors.TEAL, size=12)
            elif 'Margin' in label:
                ws[f'C{start_row+i}'].number_format = '0.0%'
            elif 'Lifetime' in label:
                ws[f'C{start_row+i}'].number_format = '0.0'
            else:
                ws[f'C{start_row+i}'].number_format = self.CUR_DEC
            ws[f'D{start_row+i}'] = desc
            ws[f'D{start_row+i}'].font = Font(italic=True, size=9, color=CorporateColors.SLATE_MEDIUM)
        
        ws.merge_cells('B20:D20')
        section = ws['B20']
        section.value = "Unit Economics Metrics"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        metrics = [
            ("LTV/CAC Ratio", "=C17/C8", "Ratio of lifetime value to acquisition cost"),
            ("Payback Period (Months)", "=C8/(C15/12)", "Months to recover CAC"),
            ("Monthly Churn Rate", "=1-Assumptions!$C$11^(1/12)", "Monthly customer churn percentage"),
            ("Annual Churn Rate", "=1-Assumptions!$C$11", "Annual customer churn percentage"),
        ]
        
        start_row = 22
        for i, (label, formula, desc) in enumerate(metrics):
            ws[f'B{start_row+i}'] = label
            ws[f'B{start_row+i}'].font = Font(bold=True)
            ws[f'C{start_row+i}'] = formula
            if 'Ratio' in label:
                ws[f'C{start_row+i}'].number_format = '0.00'
                ws[f'C{start_row+i}'].font = Font(bold=True, color=CorporateColors.GOLD, size=12)
            elif 'Months' in label:
                ws[f'C{start_row+i}'].number_format = '0.0'
            else:
                ws[f'C{start_row+i}'].number_format = '0.0%'
            ws[f'D{start_row+i}'] = desc
            ws[f'D{start_row+i}'].font = Font(italic=True, size=9, color=CorporateColors.SLATE_MEDIUM)
        
        ws.merge_cells('B28:D28')
        section = ws['B28']
        section.value = "Industry Benchmarks"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        benchmarks = [
            ("Target LTV/CAC Ratio", 3.0, "Healthy SaaS benchmark"),
            ("Target Payback Period", 12, "Months (shorter is better)"),
            ("Target Gross Margin", 0.75, "Healthy SaaS gross margin"),
            ("Target Net Revenue Retention", 1.1, "Above 100% indicates growth"),
        ]
        
        start_row = 30
        for i, (label, value, desc) in enumerate(benchmarks):
            ws[f'B{start_row+i}'] = label
            ws[f'B{start_row+i}'].font = Font(bold=True)
            ws[f'C{start_row+i}'] = value
            if 'Ratio' in label or 'Retention' in label:
                ws[f'C{start_row+i}'].number_format = '0.00'
            elif 'Margin' in label:
                ws[f'C{start_row+i}'].number_format = '0.0%'
            else:
                ws[f'C{start_row+i}'].number_format = '0'
            ws[f'D{start_row+i}'] = desc
            ws[f'D{start_row+i}'].font = Font(italic=True, size=9, color=CorporateColors.SLATE_MEDIUM)
        
        ws.merge_cells('B36:D36')
        section = ws['B36']
        section.value = "LTV Sensitivity Analysis"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        ws['B38'] = 'Retention Rate'
        ws['C38'] = 'LTV'
        ws['D38'] = 'LTV/CAC'
        
        for col in ['B', 'C', 'D']:
            ws[f'{col}38'].fill = PatternFill(start_color=CorporateColors.NAVY_DARK, fill_type='solid')
            ws[f'{col}38'].font = Font(bold=True, color=CorporateColors.WHITE)
        
        retention_rates = [0.70, 0.75, 0.80, 0.85, 0.90, 0.95]
        start_row = 39
        for i, rate in enumerate(retention_rates):
            ws[f'B{start_row+i}'] = rate
            ws[f'B{start_row+i}'].number_format = '0%'
            ws[f'C{start_row+i}'] = f"='Revenue Model'!C18*Assumptions!$C$17*(1/(1-{rate}))"
            ws[f'C{start_row+i}'].number_format = self.CUR_DEC
            ws[f'D{start_row+i}'] = f'=C{start_row+i}/C8'
            ws[f'D{start_row+i}'].number_format = '0.00'
        
        self.utils.freeze_panes_at(ws, 'C6')
        self.utils.print_setup(ws, 'portrait')
    
    # =========================================================================
    # SHEET 7: FUNDING REQUIREMENTS
    # =========================================================================
    def _create_funding_requirements_sheet(self):
        """Create funding requirements and use of funds sheet."""
        ws = self.wb.create_sheet("Funding Requirements", 7)
        
        self.utils.set_column_widths(ws, {'A': 3, 'B': 35, 'C': 20, 'D': 40, 'E': 3})
        
        ws.merge_cells('B2:D2')
        header = ws['B2']
        header.value = "FUNDING REQUIREMENTS"
        self.style_builder.apply_header_style(header)
        ws.row_dimensions[2].height = 30
        
        ws.merge_cells('B4:D4')
        section = ws['B4']
        section.value = "Funding Summary"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        ws['B6'] = "Total Funding Required"
        ws['B6'].font = Font(bold=True, size=12)
        ws['C6'] = 1000000  # v4.1: raised from 500K to cover WC absorption at 2.5M Y1 revenue
        self.style_builder.apply_input_style(ws['C6'])
        ws['C6'].number_format = self.CUR_INT
        ws['C6'].font = Font(bold=True, size=12, color=CorporateColors.NAVY_DARK)
        ws['D6'] = "Total capital needed for 18-month runway"
        ws['D6'].font = Font(italic=True, size=9, color=CorporateColors.SLATE_MEDIUM)
        
        ws.merge_cells('B9:D9')
        section = ws['B9']
        section.value = "Use of Funds"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        use_of_funds = [
            ("Product Development", 0.30, "Engineering, R&D, product management"),
            ("Marketing & Sales", 0.35, "Customer acquisition, brand building"),
            ("Operations", 0.20, "Day-to-day business operations"),
            ("General & Administrative", 0.10, "Legal, finance, HR, facilities"),
            ("Working Capital Reserve", 0.05, "Emergency fund and contingencies"),
        ]
        
        start_row = 11
        for i, (category, pct, desc) in enumerate(use_of_funds):
            ws[f'B{start_row+i}'] = category
            ws[f'B{start_row+i}'].font = Font(bold=True)
            ws[f'C{start_row+i}'] = f'=$C$6*{pct}'
            ws[f'C{start_row+i}'].number_format = self.CUR_INT
            ws[f'D{start_row+i}'] = desc
            ws[f'D{start_row+i}'].font = Font(italic=True, size=9, color=CorporateColors.SLATE_MEDIUM)
        
        ws['B16'] = "TOTAL ALLOCATION"
        ws['B16'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)
        ws['B16'].fill = PatternFill(start_color=CorporateColors.MEDIUM_GRAY, fill_type='solid')
        ws['C16'] = '=SUM(C11:C15)'
        ws['C16'].number_format = self.CUR_INT
        ws['C16'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)
        ws['C16'].fill = PatternFill(start_color=CorporateColors.MEDIUM_GRAY, fill_type='solid')
        
        ws.merge_cells('B19:D19')
        section = ws['B19']
        section.value = "Funding Milestones"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        milestones = [
            ("Seed Round", 250000, "Product development, initial team"),
            ("Series A", 1000000, "Market expansion, scale operations"),
            ("Series B", 5000000, "International expansion, acquisitions"),
        ]
        
        start_row = 21
        for i, (round_name, amount, purpose) in enumerate(milestones):
            ws[f'B{start_row+i}'] = round_name
            ws[f'B{start_row+i}'].font = Font(bold=True)
            ws[f'C{start_row+i}'] = amount
            ws[f'C{start_row+i}'].number_format = self.CUR_INT
            ws[f'D{start_row+i}'] = purpose
            ws[f'D{start_row+i}'].font = Font(italic=True, size=9, color=CorporateColors.SLATE_MEDIUM)
        
        ws.merge_cells('B26:D26')
        section = ws['B26']
        section.value = "Capitalization Table (Post-Money)"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        ws['B28'] = 'Shareholder'
        ws['C28'] = 'Ownership %'
        ws['D28'] = 'Shares'
        
        for col in ['B', 'C', 'D']:
            ws[f'{col}28'].fill = PatternFill(start_color=CorporateColors.NAVY_DARK, fill_type='solid')
            ws[f'{col}28'].font = Font(bold=True, color=CorporateColors.WHITE)
        
        shareholders = [("Founders", 0.60), ("Seed Investors", 0.15), ("Option Pool", 0.15), ("Series A Investors", 0.10)]
        
        start_row = 29
        for i, (name, pct) in enumerate(shareholders):
            ws[f'B{start_row+i}'] = name
            ws[f'B{start_row+i}'].font = Font(bold=True)
            ws[f'C{start_row+i}'] = pct
            ws[f'C{start_row+i}'].number_format = '0.0%'
            ws[f'D{start_row+i}'] = f'={pct}*10000000'
            ws[f'D{start_row+i}'].number_format = '#,##0'
        
        ws['B33'] = "TOTAL"
        ws['B33'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)
        ws['B33'].fill = PatternFill(start_color=CorporateColors.MEDIUM_GRAY, fill_type='solid')
        ws['C33'] = '=SUM(C29:C32)'
        ws['C33'].number_format = '0.0%'
        ws['C33'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)
        ws['C33'].fill = PatternFill(start_color=CorporateColors.MEDIUM_GRAY, fill_type='solid')
        ws['D33'] = '=SUM(D29:D32)'
        ws['D33'].number_format = '#,##0'
        ws['D33'].font = Font(bold=True, color=CorporateColors.NAVY_DARK)
        ws['D33'].fill = PatternFill(start_color=CorporateColors.MEDIUM_GRAY, fill_type='solid')
        
        self.utils.freeze_panes_at(ws, 'C6')
        self.utils.print_setup(ws, 'portrait')

    # =========================================================================
    # SHEET 8: COMPANY OVERVIEW
    # =========================================================================
    def _create_company_overview_sheet(self):
        """Create company overview sheet."""
        ws = self.wb.create_sheet("Company Overview", 8)
        
        self.utils.set_column_widths(ws, {'A': 3, 'B': 25, 'C': 60, 'D': 3})
        
        ws.merge_cells('B2:C2')
        header = ws['B2']
        header.value = "COMPANY OVERVIEW"
        self.style_builder.apply_header_style(header)
        ws.row_dimensions[2].height = 30
        
        ws.merge_cells('B4:C4')
        section = ws['B4']
        section.value = "Mission Statement"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        ws.merge_cells('B6:C8')
        mission = ws['B6']
        mission.value = "[Enter your company's mission statement here - A clear, concise statement of your company's purpose and the value you provide to customers.]"
        self.style_builder.apply_input_style(mission)
        mission.alignment = Alignment(wrap_text=True, vertical='top')
        
        ws.merge_cells('B11:C11')
        section = ws['B11']
        section.value = "Vision Statement"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        ws.merge_cells('B13:C15')
        vision = ws['B13']
        vision.value = "[Enter your company's vision statement here - Your long-term aspiration and what you aim to achieve in the future.]"
        self.style_builder.apply_input_style(vision)
        vision.alignment = Alignment(wrap_text=True, vertical='top')
        
        ws.merge_cells('B18:C18')
        section = ws['B18']
        section.value = "Core Values"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        values = ["[Value 1: Description]", "[Value 2: Description]", "[Value 3: Description]", "[Value 4: Description]"]
        
        start_row = 20
        for i, value in enumerate(values):
            ws[f'B{start_row+i}'] = "•"
            ws[f'B{start_row+i}'].font = Font(bold=True, color=CorporateColors.TEAL)
            ws[f'C{start_row+i}'] = value
            self.style_builder.apply_input_style(ws[f'C{start_row+i}'])
        
        ws.merge_cells('B26:C26')
        section = ws['B26']
        section.value = "Business Model"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        business_model_items = [
            ("Revenue Model", "[e.g., Subscription, Transaction-based, Freemium, etc.]"),
            ("Target Customer", "[Description of your ideal customer]"),
            ("Value Proposition", "[What unique value do you provide?]"),
            ("Distribution Channels", "[How do you reach your customers?]"),
            ("Key Partnerships", "[Strategic partners and alliances]"),
        ]
        
        start_row = 28
        for i, (label, placeholder) in enumerate(business_model_items):
            ws[f'B{start_row+i}'] = label
            ws[f'B{start_row+i}'].font = Font(bold=True)
            ws[f'C{start_row+i}'] = placeholder
            self.style_builder.apply_input_style(ws[f'C{start_row+i}'])
        
        ws.merge_cells('B35:C35')
        section = ws['B35']
        section.value = "Key Performance Indicators"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        ws['B37'] = 'Metric'
        ws['C37'] = 'Current Value'
        for col in ['B', 'C']:
            ws[f'{col}37'].fill = PatternFill(start_color=CorporateColors.NAVY_DARK, fill_type='solid')
            ws[f'{col}37'].font = Font(bold=True, color=CorporateColors.WHITE)
        
        kpi_items = [
            ("Monthly Active Users", "[Enter value]"),
            ("Customer Satisfaction Score", "[Enter value]"),
            ("Net Promoter Score", "[Enter value]"),
            ("Monthly Recurring Revenue", "[Enter value]"),
        ]
        
        start_row = 38
        for i, (label, placeholder) in enumerate(kpi_items):
            ws[f'B{start_row+i}'] = label
            ws[f'B{start_row+i}'].font = Font(bold=True)
            ws[f'C{start_row+i}'] = placeholder
            self.style_builder.apply_input_style(ws[f'C{start_row+i}'])
        
        self.utils.freeze_panes_at(ws, 'B6')
        self.utils.print_setup(ws, 'portrait')
    
    # =========================================================================
    # SHEET 9: MARKET ANALYSIS
    # =========================================================================
    def _create_market_analysis_sheet(self):
        """Create market analysis with TAM/SAM/SOM."""
        ws = self.wb.create_sheet("Market Analysis", 9)
        
        self.utils.set_column_widths(ws, {'A': 3, 'B': 35, 'C': 20, 'D': 40, 'E': 3})
        
        ws.merge_cells('B2:D2')
        header = ws['B2']
        header.value = "MARKET ANALYSIS"
        self.style_builder.apply_header_style(header)
        ws.row_dimensions[2].height = 30
        
        ws.merge_cells('B4:D4')
        section = ws['B4']
        section.value = "Market Size Analysis (TAM/SAM/SOM)"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        market_data = [
            ("Total Addressable Market (TAM)", 1000000000, "Total global market for your product category"),
            ("Serviceable Addressable Market (SAM)", 250000000, "Portion of TAM you can realistically serve"),
            ("Serviceable Obtainable Market (SOM)", 50000000, "Realistic market share you can capture in 5 years"),
        ]
        
        start_row = 6
        for i, (label, default, desc) in enumerate(market_data):
            ws[f'B{start_row+i}'] = label
            ws[f'B{start_row+i}'].font = Font(bold=True)
            ws[f'C{start_row+i}'] = default
            self.style_builder.apply_input_style(ws[f'C{start_row+i}'])
            ws[f'C{start_row+i}'].number_format = self.CUR_INT
            ws[f'D{start_row+i}'] = desc
            ws[f'D{start_row+i}'].font = Font(italic=True, size=9, color=CorporateColors.SLATE_MEDIUM)
        
        ws.merge_cells('B11:D11')
        section = ws['B11']
        section.value = "Market Share Projection"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        ws['B13'] = 'Year'
        ws['C13'] = 'Revenue'
        ws['D13'] = 'Market Share % (of SAM)'
        
        for col in ['B', 'C', 'D']:
            ws[f'{col}13'].fill = PatternFill(start_color=CorporateColors.NAVY_DARK, fill_type='solid')
            ws[f'{col}13'].font = Font(bold=True, color=CorporateColors.WHITE)
        
        for i, year in enumerate(self.years):
            ws[f'B{14+i}'] = year
            ws[f'B{14+i}'].font = Font(bold=True)
            ws[f'C{14+i}'] = f"='Revenue Model'!{self.year_cols[i]}12"
            ws[f'C{14+i}'].number_format = self.CUR_INT
            ws[f'D{14+i}'] = f'=IFERROR(C{14+i}/$C$7, 0)'
            ws[f'D{14+i}'].number_format = '0.00%'
        
        ws.merge_cells('B21:D21')
        section = ws['B21']
        section.value = "Competitive Analysis"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        ws['B23'] = 'Competitor'
        ws['C23'] = 'Market Share'
        ws['D23'] = 'Key Strengths/Weaknesses'
        
        for col in ['B', 'C', 'D']:
            ws[f'{col}23'].fill = PatternFill(start_color=CorporateColors.NAVY_DARK, fill_type='solid')
            ws[f'{col}23'].font = Font(bold=True, color=CorporateColors.WHITE)
        
        competitors = [
            ("[Competitor 1]", 0.25, "[Strengths/Weaknesses]"),
            ("[Competitor 2]", 0.20, "[Strengths/Weaknesses]"),
            ("[Competitor 3]", 0.15, "[Strengths/Weaknesses]"),
            # v4.1: Reference Year 1 share (=D14) not Year 5 (=D18). Comparing
            # our projected 5-yr-out share against competitors' current share
            # is apples-to-oranges.
            ("Your Company (Y1)", '=D14', "[Your competitive advantages]"),
        ]
        
        start_row = 24
        for i, (name, share, notes) in enumerate(competitors):
            ws[f'B{start_row+i}'] = name
            ws[f'B{start_row+i}'].font = Font(bold=True)
            if isinstance(share, str):
                ws[f'C{start_row+i}'] = share
            else:
                ws[f'C{start_row+i}'] = share
                ws[f'C{start_row+i}'].number_format = '0.0%'
            ws[f'D{start_row+i}'] = notes
            self.style_builder.apply_input_style(ws[f'D{start_row+i}'])
        
        ws.merge_cells('B30:D30')
        section = ws['B30']
        section.value = "Market Trends & Opportunities"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        trends = [
            "[Trend 1: Description and impact on your business]",
            "[Trend 2: Description and impact on your business]",
            "[Trend 3: Description and impact on your business]",
        ]
        
        start_row = 32
        for i, trend in enumerate(trends):
            ws[f'B{start_row+i}'] = "•"
            ws[f'B{start_row+i}'].font = Font(bold=True, color=CorporateColors.TEAL)
            ws.merge_cells(f'C{start_row+i}:D{start_row+i}')
            ws[f'C{start_row+i}'] = trend
            self.style_builder.apply_input_style(ws[f'C{start_row+i}'])
        
        self.utils.freeze_panes_at(ws, 'B6')
        self.utils.print_setup(ws, 'portrait')
    
    # =========================================================================
    # SHEET 10: PRODUCTS & SERVICES
    # =========================================================================
    def _create_products_services_sheet(self):
        """Create products and services portfolio sheet."""
        ws = self.wb.create_sheet("Products & Services", 10)
        
        self.utils.set_column_widths(ws, {'A': 3, 'B': 25, 'C': 20, 'D': 15, 'E': 15, 'F': 30, 'G': 3})
        
        ws.merge_cells('B2:F2')
        header = ws['B2']
        header.value = "PRODUCTS & SERVICES"
        self.style_builder.apply_header_style(header)
        ws.row_dimensions[2].height = 30
        
        ws.merge_cells('B4:F4')
        section = ws['B4']
        section.value = "Product Portfolio"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        ws['B6'] = 'Product/Service'
        ws['C6'] = 'Price'
        ws['D6'] = 'Margin %'
        ws['E6'] = 'Status'
        ws['F6'] = 'Description'
        
        for col in ['B', 'C', 'D', 'E', 'F']:
            ws[f'{col}6'].fill = PatternFill(start_color=CorporateColors.NAVY_DARK, fill_type='solid')
            ws[f'{col}6'].font = Font(bold=True, color=CorporateColors.WHITE)
        
        products = [
            ("[Product A]", 99, 0.65, "Active", "[Description]"),
            ("[Product B]", 199, 0.70, "Active", "[Description]"),
            ("[Product C]", 499, 0.75, "Development", "[Description]"),
            ("[Service Package]", 999, 0.80, "Planned", "[Description]"),
        ]
        
        start_row = 7
        for i, (name, price, margin, status, desc) in enumerate(products):
            ws[f'B{start_row+i}'] = name
            self.style_builder.apply_input_style(ws[f'B{start_row+i}'])
            ws[f'C{start_row+i}'] = price
            ws[f'C{start_row+i}'].number_format = self.CUR_INT
            self.style_builder.apply_input_style(ws[f'C{start_row+i}'])
            ws[f'D{start_row+i}'] = margin
            ws[f'D{start_row+i}'].number_format = '0%'
            self.style_builder.apply_input_style(ws[f'D{start_row+i}'])
            ws[f'E{start_row+i}'] = status
            self.style_builder.apply_input_style(ws[f'E{start_row+i}'])
            self.utils.add_data_validation(ws, f'E{start_row+i}', 'list', '"Active,Development,Planned,Discontinued"')
            ws[f'F{start_row+i}'] = desc
            self.style_builder.apply_input_style(ws[f'F{start_row+i}'])
        
        ws.merge_cells('B13:F13')
        section = ws['B13']
        section.value = "Pricing Strategy"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        pricing_items = [
            ("Pricing Model", "[e.g., Subscription, One-time, Usage-based]"),
            ("Payment Terms", "[e.g., Monthly, Annual, Net 30]"),
            ("Discount Policy", "[Volume discounts, early payment discounts]"),
            ("Price Positioning", "[Premium, Competitive, Value]"),
        ]
        
        start_row = 15
        for i, (label, placeholder) in enumerate(pricing_items):
            ws[f'B{start_row+i}'] = label
            ws[f'B{start_row+i}'].font = Font(bold=True)
            ws.merge_cells(f'C{start_row+i}:F{start_row+i}')
            ws[f'C{start_row+i}'] = placeholder
            self.style_builder.apply_input_style(ws[f'C{start_row+i}'])
        
        ws.merge_cells('B21:F21')
        section = ws['B21']
        section.value = "Product Roadmap"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        ws['B23'] = 'Quarter'
        ws['C23'] = 'Milestone'
        ws['D23'] = 'Priority'
        ws['E23'] = 'Owner'
        ws['F23'] = 'Status'
        
        for col in ['B', 'C', 'D', 'E', 'F']:
            ws[f'{col}23'].fill = PatternFill(start_color=CorporateColors.NAVY_DARK, fill_type='solid')
            ws[f'{col}23'].font = Font(bold=True, color=CorporateColors.WHITE)
        
        roadmap_items = [
            (f"Q1 {self.start_year}", "[Milestone 1]", "High", "[Owner]", "Not Started"),
            (f"Q2 {self.start_year}", "[Milestone 2]", "Medium", "[Owner]", "Not Started"),
            (f"Q3 {self.start_year}", "[Milestone 3]", "High", "[Owner]", "Not Started"),
            (f"Q4 {self.start_year}", "[Milestone 4]", "Low", "[Owner]", "Not Started"),
        ]
        
        start_row = 24
        for i, (quarter, milestone, priority, owner, status) in enumerate(roadmap_items):
            ws[f'B{start_row+i}'] = quarter
            ws[f'C{start_row+i}'] = milestone
            ws[f'D{start_row+i}'] = priority
            self.utils.add_data_validation(ws, f'D{start_row+i}', 'list', '"High,Medium,Low"')
            ws[f'E{start_row+i}'] = owner
            ws[f'F{start_row+i}'] = status
            self.utils.add_data_validation(ws, f'F{start_row+i}', 'list', '"Not Started,In Progress,Completed,On Hold"')
            for col in ['B', 'C', 'D', 'E', 'F']:
                self.style_builder.apply_input_style(ws[f'{col}{start_row+i}'])
        
        self.utils.freeze_panes_at(ws, 'B7')
        self.utils.print_setup(ws, 'landscape')

    # =========================================================================
    # SHEET 11: MARKETING STRATEGY
    # =========================================================================
    def _create_marketing_strategy_sheet(self):
        """Create marketing strategy and GTM sheet."""
        ws = self.wb.create_sheet("Marketing Strategy", 11)
        
        self.utils.set_column_widths(ws, {'A': 3, 'B': 25, 'C': 60, 'D': 3})
        
        ws.merge_cells('B2:C2')
        header = ws['B2']
        header.value = "MARKETING STRATEGY"
        self.style_builder.apply_header_style(header)
        ws.row_dimensions[2].height = 30
        
        ws.merge_cells('B4:C4')
        section = ws['B4']
        section.value = "Go-to-Market Strategy"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        gtm_items = [
            ("Target Market Segment", "[Primary customer segment to focus on]"),
            ("Value Proposition", "[Key message to communicate]"),
            ("Positioning Statement", "[How you differentiate from competitors]"),
            ("Launch Strategy", "[Plan for product/service launch]"),
        ]
        
        start_row = 6
        for i, (label, placeholder) in enumerate(gtm_items):
            ws[f'B{start_row+i}'] = label
            ws[f'B{start_row+i}'].font = Font(bold=True)
            ws[f'C{start_row+i}'] = placeholder
            self.style_builder.apply_input_style(ws[f'C{start_row+i}'])
        
        ws.merge_cells('B12:C12')
        section = ws['B12']
        section.value = "Marketing Channels"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        ws['B14'] = 'Channel'
        ws['C14'] = 'Description & Budget Allocation'
        for col in ['B', 'C']:
            ws[f'{col}14'].fill = PatternFill(start_color=CorporateColors.NAVY_DARK, fill_type='solid')
            ws[f'{col}14'].font = Font(bold=True, color=CorporateColors.WHITE)
        
        channels = [
            ("Digital Marketing", "[SEO, SEM, social media, content marketing]"),
            ("Content Marketing", "[Blog, whitepapers, webinars, case studies]"),
            ("Events & Trade Shows", "[Industry conferences, networking events]"),
            ("Partnerships", "[Strategic partnerships and co-marketing]"),
            ("Direct Sales", "[Sales team and outbound outreach]"),
        ]
        
        start_row = 15
        for i, (channel, desc) in enumerate(channels):
            ws[f'B{start_row+i}'] = channel
            ws[f'B{start_row+i}'].font = Font(bold=True)
            ws[f'C{start_row+i}'] = desc
            self.style_builder.apply_input_style(ws[f'C{start_row+i}'])
        
        ws.merge_cells('B22:C22')
        section = ws['B22']
        section.value = "Marketing Metrics & KPIs"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        ws['B24'] = 'Metric'
        ws['C24'] = 'Target / Current Value'
        for col in ['B', 'C']:
            ws[f'{col}24'].fill = PatternFill(start_color=CorporateColors.NAVY_DARK, fill_type='solid')
            ws[f'{col}24'].font = Font(bold=True, color=CorporateColors.WHITE)
        
        metrics = [
            ("Customer Acquisition Cost (CAC)", "='Unit Economics'!C8"),
            ("Marketing Qualified Leads (MQLs)", "[Enter target]"),
            ("Sales Qualified Leads (SQLs)", "[Enter target]"),
            ("Conversion Rate (MQL to Customer)", "[Enter target %]"),
            ("Return on Ad Spend (ROAS)", "[Enter target]"),
            ("Website Traffic", "[Enter target]"),
        ]
        
        start_row = 25
        for i, (metric, value) in enumerate(metrics):
            ws[f'B{start_row+i}'] = metric
            ws[f'B{start_row+i}'].font = Font(bold=True)
            if 'Unit Economics' in value:
                ws[f'C{start_row+i}'] = value
                ws[f'C{start_row+i}'].number_format = self.CUR_DEC
            else:
                ws[f'C{start_row+i}'] = value
                self.style_builder.apply_input_style(ws[f'C{start_row+i}'])
        
        ws.merge_cells('B33:C33')
        section = ws['B33']
        section.value = "Sales Funnel"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        ws['B35'] = 'Stage'
        ws['C35'] = 'Description'
        for col in ['B', 'C']:
            ws[f'{col}35'].fill = PatternFill(start_color=CorporateColors.NAVY_DARK, fill_type='solid')
            ws[f'{col}35'].font = Font(bold=True, color=CorporateColors.WHITE)
        
        funnel_stages = [
            ("Awareness", "[How prospects become aware of your brand]"),
            ("Interest", "[How prospects show interest in your solution]"),
            ("Consideration", "[Evaluation and comparison stage]"),
            ("Intent", "[Prospects indicating purchase intent]"),
            ("Purchase", "[Conversion to paying customer]"),
            ("Retention", "[Ongoing customer engagement and upsells]"),
        ]
        
        start_row = 36
        for i, (stage, desc) in enumerate(funnel_stages):
            ws[f'B{start_row+i}'] = stage
            ws[f'B{start_row+i}'].font = Font(bold=True)
            ws[f'C{start_row+i}'] = desc
            self.style_builder.apply_input_style(ws[f'C{start_row+i}'])
        
        self.utils.freeze_panes_at(ws, 'B6')
        self.utils.print_setup(ws, 'portrait')
    
    # =========================================================================
    # SHEET 12: TEAM & ORGANIZATION
    # =========================================================================
    def _create_team_organization_sheet(self):
        """Create team and organization structure sheet."""
        ws = self.wb.create_sheet("Team & Organization", 12)
        
        self.utils.set_column_widths(ws, {'A': 3, 'B': 25, 'C': 25, 'D': 30, 'E': 20, 'F': 3})
        
        ws.merge_cells('B2:E2')
        header = ws['B2']
        header.value = "TEAM & ORGANIZATION"
        self.style_builder.apply_header_style(header)
        ws.row_dimensions[2].height = 30
        
        ws.merge_cells('B4:E4')
        section = ws['B4']
        section.value = "Leadership Team"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        ws['B6'] = 'Name'
        ws['C6'] = 'Title'
        ws['D6'] = 'Background'
        ws['E6'] = 'Responsibilities'
        
        for col in ['B', 'C', 'D', 'E']:
            ws[f'{col}6'].fill = PatternFill(start_color=CorporateColors.NAVY_DARK, fill_type='solid')
            ws[f'{col}6'].font = Font(bold=True, color=CorporateColors.WHITE)
        
        leadership = [
            ("[Name]", "CEO", "[Background summary]", "[Key responsibilities]"),
            ("[Name]", "CTO", "[Background summary]", "[Key responsibilities]"),
            ("[Name]", "CFO", "[Background summary]", "[Key responsibilities]"),
            ("[Name]", "VP Sales", "[Background summary]", "[Key responsibilities]"),
            ("[Name]", "VP Marketing", "[Background summary]", "[Key responsibilities]"),
        ]
        
        start_row = 7
        for i, (name, title, background, resp) in enumerate(leadership):
            ws[f'B{start_row+i}'] = name
            ws[f'C{start_row+i}'] = title
            ws[f'D{start_row+i}'] = background
            ws[f'E{start_row+i}'] = resp
            for col in ['B', 'C', 'D', 'E']:
                self.style_builder.apply_input_style(ws[f'{col}{start_row+i}'])
        
        ws.merge_cells('B14:E14')
        section = ws['B14']
        section.value = "Organizational Structure"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        ws['B16'] = 'Department'
        ws['C16'] = 'Current Headcount'
        ws['D16'] = 'Year 3 Target'
        ws['E16'] = 'Key Roles'
        
        for col in ['B', 'C', 'D', 'E']:
            ws[f'{col}16'].fill = PatternFill(start_color=CorporateColors.NAVY_DARK, fill_type='solid')
            ws[f'{col}16'].font = Font(bold=True, color=CorporateColors.WHITE)
        
        departments = [
            ("Engineering", 3, 12, "[Key roles to fill]"),
            ("Sales", 1, 8, "[Key roles to fill]"),
            ("Marketing", 1, 5, "[Key roles to fill]"),
            ("Customer Success", 0, 4, "[Key roles to fill]"),
            ("Operations", 0, 3, "[Key roles to fill]"),
            ("Finance & Admin", 0, 3, "[Key roles to fill]"),
        ]
        
        start_row = 17
        for i, (dept, current, target, roles) in enumerate(departments):
            ws[f'B{start_row+i}'] = dept
            ws[f'B{start_row+i}'].font = Font(bold=True)
            ws[f'C{start_row+i}'] = current
            ws[f'C{start_row+i}'].number_format = '0'
            ws[f'D{start_row+i}'] = target
            ws[f'D{start_row+i}'].number_format = '0'
            ws[f'E{start_row+i}'] = roles
            for col in ['B', 'C', 'D', 'E']:
                if col == 'B':
                    continue
                self.style_builder.apply_input_style(ws[f'{col}{start_row+i}'])
        
        ws.merge_cells('B25:E25')
        section = ws['B25']
        section.value = "Hiring Plan (Next 12 Months)"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        ws['B27'] = 'Role'
        ws['C27'] = 'Department'
        ws['D27'] = 'Target Date'
        ws['E27'] = 'Priority'
        
        for col in ['B', 'C', 'D', 'E']:
            ws[f'{col}27'].fill = PatternFill(start_color=CorporateColors.NAVY_DARK, fill_type='solid')
            ws[f'{col}27'].font = Font(bold=True, color=CorporateColors.WHITE)
        
        hiring_plan = [
            ("[Role 1]", "[Department]", "[Q1 2024]", "High"),
            ("[Role 2]", "[Department]", "[Q1 2024]", "High"),
            ("[Role 3]", "[Department]", "[Q2 2024]", "Medium"),
            ("[Role 4]", "[Department]", "[Q3 2024]", "Medium"),
            ("[Role 5]", "[Department]", "[Q4 2024]", "Low"),
        ]
        
        start_row = 28
        for i, (role, dept, date, priority) in enumerate(hiring_plan):
            ws[f'B{start_row+i}'] = role
            ws[f'C{start_row+i}'] = dept
            ws[f'D{start_row+i}'] = date
            ws[f'E{start_row+i}'] = priority
            self.utils.add_data_validation(ws, f'E{start_row+i}', 'list', '"High,Medium,Low"')
            for col in ['B', 'C', 'D', 'E']:
                self.style_builder.apply_input_style(ws[f'{col}{start_row+i}'])
        
        self.utils.freeze_panes_at(ws, 'B7')
        self.utils.print_setup(ws, 'landscape')
    
    # =========================================================================
    # SHEET 13: RISK ANALYSIS
    # =========================================================================
    def _create_risk_analysis_sheet(self):
        """Create risk analysis and mitigation sheet."""
        ws = self.wb.create_sheet("Risk Analysis", 13)
        
        self.utils.set_column_widths(ws, {'A': 3, 'B': 25, 'C': 15, 'D': 15, 'E': 30, 'F': 30, 'G': 3})
        
        ws.merge_cells('B2:F2')
        header = ws['B2']
        header.value = "RISK ANALYSIS"
        self.style_builder.apply_header_style(header)
        ws.row_dimensions[2].height = 30
        
        ws.merge_cells('B4:F4')
        section = ws['B4']
        section.value = "Risk Assessment Matrix"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        ws['B6'] = 'Risk'
        ws['C6'] = 'Impact'
        ws['D6'] = 'Likelihood'
        ws['E6'] = 'Mitigation Strategy'
        ws['F6'] = 'Contingency Plan'
        
        for col in ['B', 'C', 'D', 'E', 'F']:
            ws[f'{col}6'].fill = PatternFill(start_color=CorporateColors.NAVY_DARK, fill_type='solid')
            ws[f'{col}6'].font = Font(bold=True, color=CorporateColors.WHITE)
        
        risks = [
            ("Market Risk", "High", "Medium", "[Strategy]", "[Plan]"),
            ("Competitive Risk", "Medium", "High", "[Strategy]", "[Plan]"),
            ("Technology Risk", "Medium", "Low", "[Strategy]", "[Plan]"),
            ("Financial Risk", "High", "Medium", "[Strategy]", "[Plan]"),
            ("Operational Risk", "Medium", "Medium", "[Strategy]", "[Plan]"),
            ("Regulatory Risk", "High", "Low", "[Strategy]", "[Plan]"),
            ("Talent Risk", "Medium", "Medium", "[Strategy]", "[Plan]"),
        ]
        
        start_row = 7
        for i, (risk, impact, likelihood, mitigation, contingency) in enumerate(risks):
            ws[f'B{start_row+i}'] = risk
            ws[f'B{start_row+i}'].font = Font(bold=True)
            ws[f'C{start_row+i}'] = impact
            self.utils.add_data_validation(ws, f'C{start_row+i}', 'list', '"High,Medium,Low"')
            ws[f'D{start_row+i}'] = likelihood
            self.utils.add_data_validation(ws, f'D{start_row+i}', 'list', '"High,Medium,Low"')
            ws[f'E{start_row+i}'] = mitigation
            ws[f'F{start_row+i}'] = contingency
            for col in ['B', 'C', 'D', 'E', 'F']:
                if col == 'B':
                    continue
                self.style_builder.apply_input_style(ws[f'{col}{start_row+i}'])
        
        for row in range(7, 14):
            impact_cell = ws[f'C{row}']
            likelihood_cell = ws[f'D{row}']
            if impact_cell.value == 'High' or likelihood_cell.value == 'High':
                ws[f'B{row}'].fill = PatternFill(start_color='FFC7CE', fill_type='solid')
                ws[f'B{row}'].font = Font(bold=True, color='9C0006')
        
        ws.merge_cells('B16:F16')
        section = ws['B16']
        section.value = "SWOT Analysis"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        ws.merge_cells('B18:C18')
        ws['B18'] = "STRENGTHS"
        ws['B18'].fill = PatternFill(start_color=CorporateColors.SAGE, fill_type='solid')
        ws['B18'].font = Font(bold=True, color=CorporateColors.WHITE)
        ws['B18'].alignment = Alignment(horizontal='center')
        
        for i in range(3):
            ws.merge_cells(f'B{19+i}:C{19+i}')
            ws[f'B{19+i}'] = "[Strength]"
            self.style_builder.apply_input_style(ws[f'B{19+i}'])
        
        ws.merge_cells('D18:E18')
        ws['D18'] = "WEAKNESSES"
        ws['D18'].fill = PatternFill(start_color=CorporateColors.CORAL, fill_type='solid')
        ws['D18'].font = Font(bold=True, color=CorporateColors.WHITE)
        ws['D18'].alignment = Alignment(horizontal='center')
        
        for i in range(3):
            ws.merge_cells(f'D{19+i}:E{19+i}')
            ws[f'D{19+i}'] = "[Weakness]"
            self.style_builder.apply_input_style(ws[f'D{19+i}'])
        
        ws.merge_cells('B23:C23')
        ws['B23'] = "OPPORTUNITIES"
        ws['B23'].fill = PatternFill(start_color=CorporateColors.TEAL, fill_type='solid')
        ws['B23'].font = Font(bold=True, color=CorporateColors.WHITE)
        ws['B23'].alignment = Alignment(horizontal='center')
        
        for i in range(3):
            ws.merge_cells(f'B{24+i}:C{24+i}')
            ws[f'B{24+i}'] = "[Opportunity]"
            self.style_builder.apply_input_style(ws[f'B{24+i}'])
        
        ws.merge_cells('D23:E23')
        ws['D23'] = "THREATS"
        ws['D23'].fill = PatternFill(start_color=CorporateColors.SLATE_MEDIUM, fill_type='solid')
        ws['D23'].font = Font(bold=True, color=CorporateColors.WHITE)
        ws['D23'].alignment = Alignment(horizontal='center')
        
        for i in range(3):
            ws.merge_cells(f'D{24+i}:E{24+i}')
            ws[f'D{24+i}'] = "[Threat]"
            self.style_builder.apply_input_style(ws[f'D{24+i}'])
        
        self.utils.freeze_panes_at(ws, 'B7')
        self.utils.print_setup(ws, 'landscape')
    
    # =========================================================================
    # SHEET 14: MILESTONES
    # =========================================================================
    def _create_milestones_sheet(self):
        """Create milestones and timeline sheet."""
        ws = self.wb.create_sheet("Milestones", 14)
        
        self.utils.set_column_widths(ws, {'A': 3, 'B': 30, 'C': 15, 'D': 15, 'E': 15, 'F': 20, 'G': 15, 'H': 3})
        
        ws.merge_cells('B2:G2')
        header = ws['B2']
        header.value = "MILESTONES & TIMELINE"
        self.style_builder.apply_header_style(header)
        ws.row_dimensions[2].height = 30
        
        ws.merge_cells('B4:G4')
        section = ws['B4']
        section.value = "Key Milestones"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        ws['B6'] = 'Milestone'
        ws['C6'] = 'Target Date'
        ws['D6'] = 'Owner'
        ws['E6'] = 'Status'
        ws['F6'] = 'Dependencies'
        ws['G6'] = 'KPI Target'
        
        for col in ['B', 'C', 'D', 'E', 'F', 'G']:
            ws[f'{col}6'].fill = PatternFill(start_color=CorporateColors.NAVY_DARK, fill_type='solid')
            ws[f'{col}6'].font = Font(bold=True, color=CorporateColors.WHITE)
        
        milestones = [
            ("Product Launch", "[Date]", "[Owner]", "Not Started", "[Dependencies]", "[KPI]"),
            ("First 100 Customers", "[Date]", "[Owner]", "Not Started", "[Dependencies]", "[KPI]"),
            ("Series A Funding", "[Date]", "[Owner]", "Not Started", "[Dependencies]", "[KPI]"),
            ("Break-even", "[Date]", "[Owner]", "Not Started", "[Dependencies]", "[KPI]"),
            ("Market Expansion", "[Date]", "[Owner]", "Not Started", "[Dependencies]", "[KPI]"),
            ("Series B Funding", "[Date]", "[Owner]", "Not Started", "[Dependencies]", "[KPI]"),
            ("International Launch", "[Date]", "[Owner]", "Not Started", "[Dependencies]", "[KPI]"),
        ]
        
        start_row = 7
        for i, (milestone, date, owner, status, deps, kpi) in enumerate(milestones):
            ws[f'B{start_row+i}'] = milestone
            ws[f'B{start_row+i}'].font = Font(bold=True)
            ws[f'C{start_row+i}'] = date
            ws[f'D{start_row+i}'] = owner
            ws[f'E{start_row+i}'] = status
            self.utils.add_data_validation(ws, f'E{start_row+i}', 'list', 
                                          '"Not Started,In Progress,Completed,Delayed,On Hold"')
            ws[f'F{start_row+i}'] = deps
            ws[f'G{start_row+i}'] = kpi
            for col in ['B', 'C', 'D', 'E', 'F', 'G']:
                if col == 'B':
                    continue
                self.style_builder.apply_input_style(ws[f'{col}{start_row+i}'])
        
        ws.merge_cells('B16:G16')
        section = ws['B16']
        section.value = "Quarterly Goals"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        ws['B18'] = 'Quarter'
        ws['C18'] = 'Revenue Target'
        ws['D18'] = 'Customer Target'
        ws['E18'] = 'Product Goals'
        ws['F18'] = 'Team Goals'
        ws['G18'] = 'Status'
        
        for col in ['B', 'C', 'D', 'E', 'F', 'G']:
            ws[f'{col}18'].fill = PatternFill(start_color=CorporateColors.NAVY_DARK, fill_type='solid')
            ws[f'{col}18'].font = Font(bold=True, color=CorporateColors.WHITE)
        
        quarters = [
            (f"Q1 {self.start_year}", "[Target]", "[Target]", "[Goals]", "[Goals]", "Not Started"),
            (f"Q2 {self.start_year}", "[Target]", "[Target]", "[Goals]", "[Goals]", "Not Started"),
            (f"Q3 {self.start_year}", "[Target]", "[Target]", "[Goals]", "[Goals]", "Not Started"),
            (f"Q4 {self.start_year}", "[Target]", "[Target]", "[Goals]", "[Goals]", "Not Started"),
        ]
        
        start_row = 19
        for i, (quarter, rev, cust, prod, team, status) in enumerate(quarters):
            ws[f'B{start_row+i}'] = quarter
            ws[f'B{start_row+i}'].font = Font(bold=True)
            ws[f'C{start_row+i}'] = rev
            ws[f'D{start_row+i}'] = cust
            ws[f'E{start_row+i}'] = prod
            ws[f'F{start_row+i}'] = team
            ws[f'G{start_row+i}'] = status
            self.utils.add_data_validation(ws, f'G{start_row+i}', 'list', '"Not Started,In Progress,Completed,Delayed"')
            for col in ['B', 'C', 'D', 'E', 'F', 'G']:
                if col == 'B':
                    continue
                self.style_builder.apply_input_style(ws[f'{col}{start_row+i}'])
        
        ws.merge_cells('B25:G25')
        section = ws['B25']
        section.value = "Critical Path Items"
        self.style_builder.apply_subheader_style(section, CorporateColors.NAVY_LIGHT)
        
        ws['B27'] = 'Critical Task'
        ws['C27'] = 'Duration'
        ws['D27'] = 'Start Date'
        ws['E27'] = 'End Date'
        ws['F27'] = 'Predecessors'
        ws['G27'] = 'Critical?'
        
        for col in ['B', 'C', 'D', 'E', 'F', 'G']:
            ws[f'{col}27'].fill = PatternFill(start_color=CorporateColors.NAVY_DARK, fill_type='solid')
            ws[f'{col}27'].font = Font(bold=True, color=CorporateColors.WHITE)
        
        critical_tasks = [
            ("[Task 1]", "[Duration]", "[Start]", "[End]", "[Predecessors]", "Yes"),
            ("[Task 2]", "[Duration]", "[Start]", "[End]", "[Predecessors]", "Yes"),
            ("[Task 3]", "[Duration]", "[Start]", "[End]", "[Predecessors]", "No"),
            ("[Task 4]", "[Duration]", "[Start]", "[End]", "[Predecessors]", "Yes"),
        ]
        
        start_row = 28
        for i, (task, duration, start, end, pred, critical) in enumerate(critical_tasks):
            ws[f'B{start_row+i}'] = task
            ws[f'C{start_row+i}'] = duration
            ws[f'D{start_row+i}'] = start
            ws[f'E{start_row+i}'] = end
            ws[f'F{start_row+i}'] = pred
            ws[f'G{start_row+i}'] = critical
            self.utils.add_data_validation(ws, f'G{start_row+i}', 'list', '"Yes,No"')
            for col in ['B', 'C', 'D', 'E', 'F', 'G']:
                self.style_builder.apply_input_style(ws[f'{col}{start_row+i}'])
        
        self.utils.freeze_panes_at(ws, 'B7')
        self.utils.print_setup(ws, 'landscape')


# =============================================================================
# MAIN ENTRY POINT
# =============================================================================

def generate_business_plan_template(
    output_path: Optional[str] = None,
    company_name: str = "Your Company",
    currency: str = "USD",
    start_year: Optional[int] = None,
    projection_years: int = 5,
) -> str:
    """
    Generate a comprehensive business plan Excel template.

    Args:
        output_path: Path where the Excel file will be saved. If None, a file
                     is created in the current working directory with a
                     timestamped name.
        company_name: Name of the company for the cover page.
        currency: ISO-like currency code — drives all number formats.
                  Supported: USD, EUR, GBP, JPY, SAR, AED, TND, EGP, MAD.
        start_year: First fiscal year of the projection. Defaults to the
                    current calendar year. Year labels show "Year N (YYYY)".
        projection_years: Number of projection years (default 5).

    Returns:
        Path to the generated Excel file.
    """
    if output_path is None:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        # Write next to wherever the script is run. Earlier versions hardcoded
        # /mnt/okcomputer/output/... which does not exist outside the author's
        # environment.
        output_path = os.path.join(
            os.getcwd(), f"business_plan_template_{timestamp}.xlsx"
        )

    generator = BusinessPlanGenerator(
        currency=currency,
        start_year=start_year,
        projection_years=projection_years,
    )
    result_path = generator.create_business_plan(output_path, company_name)

    print(f"✓ Business Plan template generated successfully!")
    print(f"✓ File saved to:      {result_path}")
    print(f"✓ Company name:       {company_name}")
    print(f"✓ Currency:           {generator.currency.code}")
    print(f"✓ Start year:         {generator.start_year}")
    print(f"✓ Projection years:   {projection_years}")
    print(f"✓ Total sheets:       15 (Cover, Exec Summary, Assumptions, "
          f"Revenue Model, Financial Projections, Balance Sheet, "
          f"Unit Economics, Funding, Company, Market, Products, "
          f"Marketing, Team, Risk, Milestones)")

    return result_path


if __name__ == "__main__":
    # Default run: USD, current year.
    # Examples for other currencies / years:
    #   generate_business_plan_template(currency="SAR", start_year=2026,
    #                                   company_name="Acme Arabia Ltd")
    #   generate_business_plan_template(currency="EUR", start_year=2027)
    generate_business_plan_template()
