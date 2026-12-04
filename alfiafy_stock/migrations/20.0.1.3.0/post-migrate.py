# -*- coding: utf-8 -*-
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Backfill expiry_state on existing lots and lot_expiry_state on quants."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    env['stock.lot']._cron_refresh_expiry_states()
    quants = env['stock.quant'].sudo().search([('lot_id', '!=', False)])
    if quants:
        env.add_to_compute(env['stock.quant']._fields['lot_expiry_state'], quants)
    env.flush_all()
