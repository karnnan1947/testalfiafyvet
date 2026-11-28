# -*- coding: utf-8 -*-
from odoo import api, models


class IrUiView(models.Model):
    _inherit = 'ir.ui.view'

    @api.model
    def _get_xml_ids_to_load(self):
        # The POS renders the receipt templates itself (registerPythonTemplate):
        # the template t-called by point_of_sale.pos_order_receipt must be sent too.
        return super()._get_xml_ids_to_load() + ['alfiafy_pos_receipt.alf_order_receipt']
