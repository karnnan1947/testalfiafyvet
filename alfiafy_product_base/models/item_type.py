# -*- coding: utf-8 -*-
from odoo import fields, models


class AlfiafyItemType(models.Model):
    _name = 'alfiafy.item.type'
    _description = 'Veterinary Item Type'
    _order = 'sequence, name'

    name = fields.Char(required=True, translate=True)
    name_ar = fields.Char(string="Arabic Name")
    sequence = fields.Integer(default=10)
    is_cold_chain = fields.Boolean(
        string="Cold Chain",
        help="Check if items of this type require cold-chain handling or storage.",
    )
    active = fields.Boolean(default=True)

    _name_uniq = models.Constraint(
        'unique (name)',
        "An item type with this name already exists.",
    )
