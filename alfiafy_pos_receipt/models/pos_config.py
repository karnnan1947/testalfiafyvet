# -*- coding: utf-8 -*-
from odoo import fields, models

# Defaults of AlFiafy_POS_Receipt.html
DEFAULT_COMPANY_NAME = "AL FIAFY FOR VETERINARY CARE"
DEFAULT_COMPANY_NAME_AR = "الفيافي للرعاية البيطرية"
DEFAULT_SUBTITLE = "Veterinary Care"
DEFAULT_TERMS = (
    "Veterinary, pharmaceutical and supplement products can only be returned on "
    "the day of purchase with the original receipt, unopened and undamaged. "
    "Please check product condition and expiry date before purchase. "
    "Refrigerated items cannot be returned or exchanged."
)
DEFAULT_TERMS_AR = (
    "يمكن إرجاع المنتجات البيطرية والدوائية والمكملات الغذائية في يوم الشراء فقط "
    "مع الإيصال الأصلي، على أن تكون غير مفتوحة وغير تالفة. يُرجى التحقق من حالة "
    "المنتج وتاريخ انتهاء الصلاحية قبل الشراء. لا يمكن إرجاع أو استبدال المنتجات المبرّدة."
)
DEFAULT_THANKS = "THANK YOU FOR YOUR BUSINESS. WE APPRECIATE YOUR SUPPORT AND TRUST."
DEFAULT_THANKS_AR = "شكراً لثقتكم ودعمكم"


class PosConfig(models.Model):
    _inherit = 'pos.config'

    # All pos.config fields are loaded in the POS: no _load_pos_data_fields needed.
    alf_receipt_enabled = fields.Boolean(
        string="Al Fiafy 80 mm Receipt", default=True,
        help="Print the Al Fiafy 80 mm English / Arabic receipt on this register "
             "instead of the standard Odoo receipt (POS printers, browser print, "
             "reprints, receipts sent by WhatsApp / e-mail).")
    alf_receipt_company_name = fields.Char(
        string="Name on Receipt", default=DEFAULT_COMPANY_NAME,
        help="Empty: name of the company.")
    alf_receipt_company_name_ar = fields.Char(
        string="Name on Receipt (Arabic)", default=DEFAULT_COMPANY_NAME_AR)
    alf_receipt_subtitle = fields.Char(
        string="Line Under the Name", default=DEFAULT_SUBTITLE)
    alf_receipt_branch_name = fields.Char(
        string="Branch", help="Branch printed under the company name, e.g. Al Khor Branch.")
    alf_receipt_mono_logo = fields.Boolean(
        string="Print Logo in Black",
        help="Print every pixel of the logo in black (best for thermal printers). "
             "Use a logo with a transparent background.")
    alf_receipt_show_lots = fields.Boolean(
        string="Show Lot / Serial Numbers on Receipt", default=True,
        help="When enabled, unique lot / serial numbers are printed once per combined item row. "
             "Disable to hide lot / serial numbers on customer receipts.")
    alf_receipt_qr_mode = fields.Selection(
        selection=[
            ('none', "No QR code"),
            ('custom', "Custom link"),
            ('portal', "Online receipt (customer portal)"),
        ],
        string="QR Code", default='custom', required=True,
        help="Custom link: website, Instagram, Google Maps, WhatsApp... (no QR code "
             "while the link is empty).\nOnline receipt: link to the receipt of the "
             "order on the customer portal, where the customer can request an invoice.")
    alf_receipt_qr_url = fields.Char(string="QR Code Link")
    alf_receipt_terms = fields.Text(string="Terms & Conditions", default=DEFAULT_TERMS)
    alf_receipt_terms_ar = fields.Text(string="Terms & Conditions (Arabic)", default=DEFAULT_TERMS_AR)
    alf_receipt_thanks = fields.Char(string="Thank-you Line", default=DEFAULT_THANKS)
    alf_receipt_thanks_ar = fields.Char(string="Thank-you Line (Arabic)", default=DEFAULT_THANKS_AR)
