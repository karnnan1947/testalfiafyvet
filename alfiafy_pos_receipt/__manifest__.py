# -*- coding: utf-8 -*-
{
    'name': "Alfiafy POS Receipt (80 mm, English / Arabic)",
    'version': '20.0.1.0.0',
    'category': 'Point of Sale',
    'summary': "Al Fiafy 80 mm bilingual POS receipt: logo, branch, customer, "
               "5-column items, totals, terms, barcode and QR code",
    'description': """
Al Fiafy 80 mm Bilingual POS Receipt
====================================
Replaces the standard Odoo POS receipt with the Al Fiafy layout
(AlFiafy_POS_Receipt.html) on every register where
*Settings > Al Fiafy Receipt* is enabled (enabled by default):

* Header: logo (optionally printed in black), company name in English and
  Arabic, subtitle, branch, address / phone / e-mail (from "Customise info"
  of the register, or the company).
* Order info: point of sale, customer, customer address, date and time
  (DD/MM/YYYY HH:MM:SS), receipt number, payment method(s) and the full name
  of the cashier / employee who issued the receipt.
* Items: No. / Item / Qty / Price / Total, with the unit sold (multi-UoM),
  line discount, lot / serial numbers and line notes.
* Sub total, discount, (tax, rounding,) TOTAL and change.
* Terms & conditions and thank-you line in English and Arabic, editable per
  register.
* Code 128 barcode of the receipt number and an optional QR code (custom link
  or the online receipt portal).

The same QWeb template is rendered by the POS (printer, browser print,
reprints from the Orders screen) and by the server (receipt image sent by
WhatsApp / e-mail), fed by the same keys from Python and JavaScript.
    """,
    'author': 'AGM Global Services',
    'website': 'https://www.agmglobal.co/',
    'license': 'OPL-1',
    'depends': [
        'point_of_sale',
        'alfiafy_product_base',
    ],
    'data': [
        'receipt/pos_order_receipt.xml',
        'views/res_config_settings_views.xml',
    ],
    'assets': {
        'point_of_sale._assets_pos': [
            'alfiafy_pos_receipt/static/src/**/*',
        ],
    },
    'installable': True,
    'application': False,
    'auto_install': False,
}
