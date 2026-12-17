"""Generate sample CRYPPY Sales and Fintech Payments Excel files for local testing."""
from pathlib import Path
from openpyxl import Workbook


def generate():
    out_dir = Path(__file__).resolve().parent

    # Sample Excel File 1: CRYPPY Sales Records
    sales_wb = Workbook()
    ws_s = sales_wb.active
    ws_s.title = 'CRYPPY_Sales'
    ws_s.append(['Sale Date', 'Client Name', 'Client Code', 'CRYPPY Qty', 'Selling Rate', 'Total Amount', 'Reference No', 'Fintech', 'Remarks'])
    ws_s.append(['2026-12-01', 'Aarav Traders', 'CL-101', 1000, 86.50, 86500, 'AIR-90112', 'Airtel', 'Batch 1'])
    ws_s.append(['2026-12-02', 'Meera Exports', 'CL-102', 2500, 86.50, 216250, 'FINO-44210', 'Finopay', 'Partial payment expected'])
    ws_s.append(['2026-12-03', 'Aarav Traders', 'CL-101', 1500, 86.50, 129750, 'NSDL-77801', 'NSDL', ''])
    ws_s.append(['2026-12-04', 'Kiran Retail', 'CL-103', 800, 86.50, 69200, 'SPICE-3309', 'Spice Money', 'Needs verification'])
    ws_s.append(['2026-12-05', '', '', 400, 86.50, 34600, '', 'Airtel', 'Missing client and ref (should flag)'])
    sales_wb.save(out_dir / 'sample_usdt_sales.xlsx')

    # Sample Excel File 2: Payments Received Records
    pay_wb = Workbook()
    ws_p = pay_wb.active
    ws_p.title = 'Payments_Received'
    ws_p.append(['Payment Date', 'Client', 'Fintech Company', 'UTR / Reference', 'Amount Received', 'Status', 'Bank Details', 'Remarks'])
    ws_p.append(['2026-12-01 14:20', 'Aarav Traders', 'Airtel Payments Bank', 'AIR-90112', 86500, 'Received', 'APB Acct **4412', 'Settled'])
    ws_p.append(['2026-12-02 11:05', 'Meera Exports', 'FinoPay', 'FINO-44210', 150000, 'Received', 'Fino Merchant ID 991', 'First tranche'])
    ws_p.append(['2026-12-03 16:40', 'Aarav Traders', 'NSDL', 'NSDL-77801', 129750, 'Received', 'NSDL PB **8821', 'Settled'])
    ws_p.append(['2026-12-04 17:15', 'Kiran Retail', 'Spice Money', 'UTR-881234', 69200, 'Received', 'Spice Wallet', 'Different ref -> manual review'])
    ws_p.append(['2026-12-06 10:00', 'Unmatched Payer', 'Finopay', 'FINO-99900', 45000, 'Received', 'Fino **1100', 'No matching sale'])
    pay_wb.save(out_dir / 'sample_payments_received.xlsx')
    print(f'Generated sample Excel files in {out_dir}')


if __name__ == '__main__':
    generate()
