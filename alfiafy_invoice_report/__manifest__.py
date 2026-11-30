{
    'name': 'Al Fiafy Invoice Layout (A4)',
    'summary': 'Bilingual (English / Arabic) A4 invoice in the Al Fiafy for Veterinary Care receipt style',
    'description': """
Adds a print option "Al Fiafy Invoice (A4)" on customer invoices and credit notes
(Accounting / Invoicing > Customers > Invoices > Print).
Layout matches the Al Fiafy POS receipt: logo, bold company header, bilingual labels,
item table, totals, bilingual terms & conditions, barcode and signature boxes.
    """,
    'version': '1.0.0',
    'category': 'Accounting/Accounting',
    'author': 'Al Fiafy for Veterinary Care',
    'license': 'LGPL-3',
    'depends': ['account'],
    'data': [
        'data/paperformat.xml',
        'report/invoice_report.xml',
        'report/invoice_template.xml',
    ],
    'installable': True,
    'application': False,
}
