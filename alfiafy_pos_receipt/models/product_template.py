# -*- coding: utf-8 -*-
from odoo import api, models


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    @api.model
    def _load_pos_data_fields(self, config):
        fields = super()._load_pos_data_fields(config)
        if 'name_ar' in self._fields and 'name_ar' not in fields:
            fields = fields + ['name_ar']
        return fields
