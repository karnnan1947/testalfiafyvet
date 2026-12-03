# -*- coding: utf-8 -*-
from odoo import api, fields, models


class ResPartner(models.Model):
    _inherit = 'res.partner'
    _rec_names_search = ('complete_name', 'name_ar', 'email', 'ref', 'vat', 'phone_2', 'phone_3')

    name_ar = fields.Char(
        string="Arabic Name", index='trigram',
        help="Contact name in Arabic, searchable across Odoo.")
    branch_tag_id = fields.Many2one(
        'res.partner.category', string="Branch Tag", index='btree_not_null',
        help="Branch tag category for this contact. Automatically linked in Tags.")
    phone_2 = fields.Char(
        string="Phone 2", index='btree_not_null',
        help="Secondary phone number for this contact.")
    phone_3 = fields.Char(
        string="Phone 3", index='btree_not_null',
        help="Additional phone number for this contact.")

    def _sync_branch_tag_to_category(self):
        if self.env.context.get('_skip_branch_tag_sync'):
            return
        for partner in self:
            if partner.branch_tag_id and partner.branch_tag_id not in partner.category_id:
                partner.with_context(_skip_branch_tag_sync=True).write({
                    'category_id': [(4, partner.branch_tag_id.id)],
                })

    @api.model_create_multi
    def create(self, vals_list):
        partners = super().create(vals_list)
        partners._sync_branch_tag_to_category()
        return partners

    def write(self, vals):
        res = super().write(vals)
        if 'branch_tag_id' in vals:
            self._sync_branch_tag_to_category()
        return res
