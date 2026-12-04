# -*- coding: utf-8 -*-
from . import models


def _post_init_hook(env):
    """Internal transfers done before the install are Received, and existing
    lots get their initial expiry_state computed."""
    env['stock.picking'].search([
        ('picking_type_code', '=', 'internal'), ('state', '=', 'done'),
    ]).write({'transfer_status': 'done'})
    env['stock.lot']._cron_refresh_expiry_states()
