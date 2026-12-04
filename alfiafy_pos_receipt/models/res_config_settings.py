# -*- coding: utf-8 -*-
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    pos_alf_receipt_enabled = fields.Boolean(
        related='pos_config_id.alf_receipt_enabled', readonly=False)
    pos_alf_receipt_company_name = fields.Char(
        related='pos_config_id.alf_receipt_company_name', readonly=False)
    pos_alf_receipt_company_name_ar = fields.Char(
        related='pos_config_id.alf_receipt_company_name_ar', readonly=False)
    pos_alf_receipt_subtitle = fields.Char(
        related='pos_config_id.alf_receipt_subtitle', readonly=False)
    pos_alf_receipt_branch_name = fields.Char(
        related='pos_config_id.alf_receipt_branch_name', readonly=False)
    pos_alf_receipt_mono_logo = fields.Boolean(
        related='pos_config_id.alf_receipt_mono_logo', readonly=False)
    pos_alf_receipt_show_lots = fields.Boolean(
        related='pos_config_id.alf_receipt_show_lots', readonly=False)
    pos_alf_receipt_qr_mode = fields.Selection(
        related='pos_config_id.alf_receipt_qr_mode', readonly=False)
    pos_alf_receipt_qr_url = fields.Char(
        related='pos_config_id.alf_receipt_qr_url', readonly=False)
    # own labels: "Terms & Conditions" is already the label of account's invoice_terms
    pos_alf_receipt_terms = fields.Text(
        string="Receipt Terms & Conditions",
        related='pos_config_id.alf_receipt_terms', readonly=False)
    pos_alf_receipt_terms_ar = fields.Text(
        string="Receipt Terms & Conditions (Arabic)",
        related='pos_config_id.alf_receipt_terms_ar', readonly=False)
    pos_alf_receipt_thanks = fields.Char(
        related='pos_config_id.alf_receipt_thanks', readonly=False)
    pos_alf_receipt_thanks_ar = fields.Char(
        related='pos_config_id.alf_receipt_thanks_ar', readonly=False)
