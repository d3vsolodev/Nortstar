"""Regenerate sample_inventory.xlsx:  python sample_data/make_sample.py"""
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font

DATA = {
    "Suppliers": [["name", "contact_name", "email", "phone"],
                  ["TechSource Ltd", "Sokha", "sales@techsource.example", ""],
                  ["Office Plus", "Dara", "orders@officeplus.example", ""]],
    "Warehouses": [["code", "name", "address"],
                   ["PP", "Phnom Penh Main", "Phnom Penh"], ["SR", "Siem Reap Branch", "Siem Reap"]],
    "Locations": [["warehouse_code", "code", "description"],
                  ["PP", "A-01", "Electronics rack"], ["PP", "B-01", "General shelf"],
                  ["SR", "A-01", "Front store room"]],
    "Products": [["sku", "name", "category", "supplier", "unit", "cost_price", "reorder_level", "allow_negative"],
                 ["IT-LAP-001", "14-inch laptop", "Computers", "TechSource Ltd", "pcs", 450, 8, "no"],
                 ["IT-MON-001", "24-inch monitor", "Computers", "TechSource Ltd", "pcs", 115, 5, "no"],
                 ["IT-MOU-001", "Wireless mouse", "Accessories", "TechSource Ltd", "pcs", 7.5, 20, "no"],
                 ["IT-CAB-001", "HDMI cable 2 m", "Accessories", "TechSource Ltd", "pcs", 2.25, 30, "no"],
                 ["OF-PAP-001", "A4 paper", "Stationery", "Office Plus", "ream", 3.2, 25, "no"],
                 ["OF-TON-001", "Laser toner", "Stationery", "Office Plus", "pcs", 38, 4, "no"]],
    "OpeningStock": [["sku", "warehouse_code", "location_code", "quantity", "unit_cost", "reference"],
                     ["IT-LAP-001", "PP", "A-01", 10, 450, "OPEN-2026"],
                     ["IT-MON-001", "PP", "A-01", 12, 115, "OPEN-2026"],
                     ["IT-MOU-001", "PP", "B-01", 60, 7.5, "OPEN-2026"],
                     ["IT-CAB-001", "PP", "B-01", 100, 2.25, "OPEN-2026"],
                     ["OF-PAP-001", "PP", "B-01", 40, 3.2, "OPEN-2026"],
                     ["OF-TON-001", "SR", "A-01", 3, 38, "OPEN-2026"]],
}

book = Workbook()
book.remove(book.active)
for title, rows in DATA.items():
    sheet = book.create_sheet(title)
    for row in rows:
        sheet.append(row)
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for column in sheet.columns:
        sheet.column_dimensions[column[0].column_letter].width = max(len(str(c.value or "")) for c in column) + 3
book.save(Path(__file__).with_name("sample_inventory.xlsx"))
