# -*- coding: utf-8 -*-
"""DES00138 alfiafy_stock - verification checklist of the implementation plan."""
from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged

from odoo.addons.alfiafy_stock.models.stock_picking import DELAY_ACTIVITY_SUMMARY
from odoo.addons.alfiafy_stock.models.stock_quant import APPROVAL_ACTIVITY_SUMMARY


@tagged('post_install', '-at_install', 'alfiafy')
class TestAlfiafyStock(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        Warehouse = cls.env['stock.warehouse']
        cls.main_wh = Warehouse.search([('company_id', '=', cls.company.id)], limit=1)
        cls.branch1 = Warehouse.create({'name': 'Test Branch One', 'code': 'TB1'})
        cls.branch2 = Warehouse.create({'name': 'Test Branch Two', 'code': 'TB2'})

        stock_user = cls.env.ref('stock.group_stock_user')
        stock_manager = cls.env.ref('stock.group_stock_manager')

        def user(login, name, group, warehouse):
            return cls.env['res.users'].with_context(no_reset_password=True).create({
                'name': name, 'login': login, 'email': '%s@example.com' % login,
                'group_ids': [Command.set([cls.env.ref('base.group_user').id, group.id])],
                'property_warehouse_id': warehouse.id,
            })
        cls.storekeeper = user('t_storekeeper', 'Storekeeper (test)', stock_user, cls.main_wh)
        cls.branch1_user = user('t_branch1', 'Branch One User (test)', stock_user, cls.branch1)
        cls.branch2_user = user('t_branch2', 'Branch Two User (test)', stock_user, cls.branch2)
        cls.manager = user('t_stock_manager', 'Stock Manager (test)', stock_manager, cls.main_wh)

        cls.product = cls.env['product.product'].create({
            'name': 'Ivermectin 1% (branch test)', 'is_storable': True,
            'standard_price': 100.0, 'max_transfer_qty': 10.0,
        })
        Quant = cls.env['stock.quant']
        Quant._update_available_quantity(cls.product, cls.main_wh.lot_stock_id, 100)
        Quant._update_available_quantity(cls.product, cls.branch1.lot_stock_id, 30)
        # tests 1-8: direct storekeeper approval (no Internal Transfer approval step)
        cls.env['approval.steps'].search([('type', '=', 'internal_transfer')]).unlink()

    def _transfer(self, user, source_wh, dest_wh, qty, product=None):
        product = product or self.product
        return self.env['stock.picking'].with_user(user).create({
            'picking_type_id': source_wh.int_type_id.id,
            'location_id': source_wh.lot_stock_id.id,
            'location_dest_id': dest_wh.lot_stock_id.id,
            'move_ids': [Command.create({
                'product_id': product.id, 'product_uom_qty': qty,
                'location_id': source_wh.lot_stock_id.id, 'location_dest_id': dest_wh.lot_stock_id.id,
            })],
        })

    def _qty(self, warehouse, product=None):
        return (product or self.product).with_context(warehouse_id=warehouse.id).qty_available

    # 1. transfer limit
    def test_01_branch_transfer_limit(self):
        with self.assertRaisesRegex(UserError, 'transfer limit exceeded'):
            self._transfer(self.branch1_user, self.branch1, self.branch2, 15)
        ok = self._transfer(self.branch1_user, self.branch1, self.branch2, 10)
        self.assertEqual(ok.move_ids.product_uom_qty, 10)
        with self.assertRaisesRegex(UserError, 'transfer limit exceeded'):
            ok.move_ids.with_user(self.branch1_user).product_uom_qty = 12
        # management may authorise more; main warehouse resupply is not limited
        self.assertTrue(self._transfer(self.manager, self.branch1, self.branch2, 15))
        self.assertTrue(self._transfer(self.storekeeper, self.main_wh, self.branch1, 50))

    # 2. status lifecycle
    def test_02_transfer_status_lifecycle(self):
        picking = self._transfer(self.branch1_user, self.main_wh, self.branch1, 20)
        self.assertEqual(picking.transfer_status, 'draft')
        # requester from another branch cannot approve, dispatch, or validate directly
        self.assertFalse(picking.with_user(self.branch1_user).can_dispatch_transfer)
        with self.assertRaises(AccessError):
            picking.with_user(self.branch1_user).action_approve_transfer()
        with self.assertRaisesRegex(UserError, 'cannot be validated directly'):
            picking.with_user(self.branch1_user).button_validate()
        with self.assertRaisesRegex(UserError, 'cannot be validated directly'):
            picking.with_user(self.storekeeper).button_validate()
        # storekeeper of the dispatching warehouse reviews, approves, and dispatches
        self.assertTrue(picking.with_user(self.storekeeper).can_dispatch_transfer)
        picking.with_user(self.storekeeper).action_approve_transfer()
        self.assertEqual(picking.transfer_status, 'approved')
        with self.assertRaises(AccessError):
            picking.with_user(self.branch1_user).action_dispatch_goods()
        with self.assertRaisesRegex(UserError, 'cannot be validated directly'):
            picking.with_user(self.storekeeper).button_validate()
        picking.with_user(self.storekeeper).action_dispatch_goods()
        self.assertEqual((picking.transfer_status, picking.state), ('transit', 'assigned'))
        self.assertTrue(picking.dispatch_date)
        self.assertFalse(picking.is_delayed)
        with self.assertRaisesRegex(UserError, 'not been dispatched'):
            self._transfer(self.storekeeper, self.main_wh, self.branch1, 1).action_confirm_receipt()
        picking.with_user(self.branch1_user).action_confirm_receipt()
        self.assertEqual((picking.transfer_status, picking.state), ('done', 'done'))
        self.assertEqual(self._qty(self.branch1), 50)
        self.assertEqual(self._qty(self.main_wh), 80)

    # 3. delayed transit alert
    def test_03_delayed_transit_alert(self):
        picking = self._transfer(self.storekeeper, self.main_wh, self.branch1, 5)
        picking.action_approve_transfer()
        picking.action_dispatch_goods()
        picking.dispatch_date = fields.Datetime.now() - timedelta(hours=49)
        self.assertTrue(picking.is_delayed)
        self.env['stock.picking']._cron_check_delayed_transfers()
        activities = picking.activity_ids.filtered(lambda a: a.summary == DELAY_ACTIVITY_SUMMARY)
        # users of the dispatching warehouse (storekeeper, manager) and of the receiving branch,
        # plus any user of the database whose default warehouse is one of the two
        expected = self.env['res.users'].search([
            ('property_warehouse_id', 'in', (self.main_wh | self.branch1).ids), ('share', '=', False)])
        self.assertEqual(activities.user_id, expected)
        self.assertLessEqual(self.storekeeper | self.manager | self.branch1_user, activities.user_id)
        self.assertNotIn(self.branch2_user, activities.user_id)
        self.env['stock.picking']._cron_check_delayed_transfers()
        self.assertEqual(picking.activity_ids.filtered(lambda a: a.summary == DELAY_ACTIVITY_SUMMARY), activities)
        # less than 48 hours: no alert
        recent = self._transfer(self.storekeeper, self.main_wh, self.branch1, 5)
        recent.action_approve_transfer()
        recent.action_dispatch_goods()
        self.env['stock.picking']._cron_check_delayed_transfers()
        self.assertFalse(recent.activity_ids)

    # 4 + 5. variance approval
    def test_04_variance_approval(self):
        quant = self.env['stock.quant'].search([
            ('product_id', '=', self.product.id), ('location_id', '=', self.branch1.lot_stock_id.id)])
        counted = quant.with_user(self.branch1_user).with_context(inventory_mode=True)
        counted.inventory_quantity = 24          # -6 x 100 = -600, above 500
        self.assertTrue(quant.variance_exceeded)
        res = counted.action_apply_inventory()
        self.assertEqual(res['params']['type'], 'warning')
        self.assertEqual(quant.quantity, 30)     # not applied
        self.assertEqual(quant.approval_state, 'to_approve')
        activities = self.product.product_tmpl_id.activity_ids.filtered(
            lambda a: a.summary == APPROVAL_ACTIVITY_SUMMARY)
        self.assertIn(self.manager, activities.user_id)
        self.assertEqual(self.env['stock.quant'].search_count(
            [('approval_state', '=', 'to_approve'), ('id', '=', quant.id)]), 1)
        # the Stock Manager approves by applying it
        quant.with_user(self.manager).with_context(inventory_mode=True).action_apply_inventory()
        self.assertEqual(quant.quantity, 24)
        self.assertEqual(quant.approval_state, 'approved')

    def test_05_small_variance_applied_directly(self):
        quant = self.env['stock.quant'].search([
            ('product_id', '=', self.product.id), ('location_id', '=', self.branch1.lot_stock_id.id)])
        counted = quant.with_user(self.branch1_user).with_context(inventory_mode=True)
        counted.inventory_quantity = 28          # -2 x 100 = -200
        self.assertFalse(quant.variance_exceeded)
        counted.action_apply_inventory()
        self.assertEqual(quant.quantity, 28)
        self.assertEqual(quant.approval_state, 'draft')

    # 6. branch-specific expiry alert
    def test_06_branch_near_expiry_digest(self):
        product = self.env['product.product'].create({
            'name': 'Oxytetracycline LA (expiry test)', 'is_storable': True,
            'tracking': 'lot', 'use_expiration_date': True, 'expiry_alert_days': 180,
        })
        now = fields.Datetime.now()
        Lot = self.env['stock.lot']
        Quant = self.env['stock.quant']
        for name, days, warehouse in (('EXP-TEST', -5, self.branch1), ('NEAR-TEST', 90, self.branch1),
                                      ('FAR-TEST', 400, self.branch1), ('NEAR2-TEST', 60, self.branch2)):
            lot = Lot.create({'name': name, 'product_id': product.id, 'expiration_date': now + timedelta(days=days)})
            Quant._update_available_quantity(product, warehouse.lot_stock_id, 5, lot_id=lot)
        mails = self.env['stock.lot']._cron_branch_near_expiry_alerts()
        mail1 = mails.filtered(lambda m: self.branch1.name in m.subject)
        mail2 = mails.filtered(lambda m: self.branch2.name in m.subject)
        self.assertEqual(len(mail1), 1)
        self.assertIn(self.branch1_user.partner_id, mail1.recipient_ids)
        self.assertIn(self.manager.partner_id, mail1.recipient_ids)
        self.assertNotIn(self.branch2_user.partner_id, mail1.recipient_ids)
        self.assertNotIn(self.storekeeper.partner_id, mail1.recipient_ids)
        self.assertIn('EXP-TEST', mail1.body_html)
        self.assertIn('NEAR-TEST', mail1.body_html)
        self.assertNotIn('FAR-TEST', mail1.body_html)
        self.assertIn('#f8d7da', mail1.body_html)       # expired highlighted in red
        self.assertIn('1 expired', mail1.subject)
        self.assertIn(self.branch2_user.partner_id, mail2.recipient_ids)
        self.assertNotIn(self.branch1_user.partner_id, mail2.recipient_ids)

    # 7. scrap restricted to management / approved requests, with mandatory reason
    def test_07_scrap_manager_only(self):
        Tag = self.env['stock.scrap.reason.tag']
        reason = Tag.search([('name', '=', 'Expired')], limit=1) or Tag.create({'name': 'Expired'})

        def scrap(user, with_reason=True):
            vals = {
                'product_id': self.product.id, 'product_uom_qty': 1, 'quantity': 1,
                'location_id': self.branch1.lot_stock_id.id,
                'location_dest_id': self.company.scrap_location_id.id or self.env.ref('stock.stock_location_scrapped').id,
                'is_scrap': True,
            }
            if with_reason:
                vals['scrap_reason_tag_ids'] = [Command.set([reason.id])]
            return self.env['stock.move'].with_user(user).create(vals)

        with self.assertRaises(AccessError):
            scrap(self.branch1_user).action_scrap()
        # Even a Stock Manager cannot scrap without a reason
        with self.assertRaisesRegex(UserError, 'Scrap Reason'):
            scrap(self.manager, with_reason=False).action_scrap()
        move = scrap(self.manager)
        move.action_scrap()
        self.assertEqual(move.state, 'done')
        stock_user_group = self.env.ref('stock.group_stock_user')
        for xmlid in ('stock.stock_scrapped_moves_action', 'stock.action_scrap_picking',
                      'stock.action_scrap_lot', 'stock.menu_stock_scrap'):
            self.assertEqual(self.env.ref(xmlid).group_ids, stock_user_group, xmlid)

    # 8. branch-wise stock visibility control (BRD 1.5 #5)
    def test_08_branch_visibility(self):
        # Put 12 units in branch2 so branch2_user has own-branch stock to verify
        self.env['stock.quant']._update_available_quantity(
            self.product, self.branch2.lot_stock_id, 12
        )
        Quant = self.env['stock.quant'].with_user(self.branch2_user)
        prod_b2 = self.product.with_user(self.branch2_user)

        # Default: branch2_user sees ONLY branch2 stock (main_wh and branch1 hidden)
        self.assertTrue(Quant.search([('location_id', '=', self.branch2.lot_stock_id.id)]))
        self.assertFalse(Quant.search([('location_id', '=', self.branch1.lot_stock_id.id)]))
        self.assertFalse(Quant.search([('location_id', '=', self.main_wh.lot_stock_id.id)]))
        self.assertEqual(prod_b2.qty_available, 12)
        with self.assertRaises(AccessError):
            self.env['product.value'].with_user(self.branch2_user).search([], limit=1)

        # Granular grant: add main_wh to Additional Visible Stock Warehouses
        self.branch2_user.visible_stock_warehouse_ids = [Command.set([self.main_wh.id])]
        self.env.invalidate_all()
        self.assertTrue(Quant.search([('location_id', '=', self.main_wh.lot_stock_id.id)]))
        self.assertFalse(Quant.search([('location_id', '=', self.branch1.lot_stock_id.id)]))
        self.assertEqual(prod_b2.qty_available, 112)

        # All-branches group grant: sees main_wh, branch1, and branch2 (valuation still blocked)
        all_branches_grp = self.env.ref('alfiafy_stock.group_stock_all_branches')
        stock_user_grp = self.env.ref('stock.group_stock_user')
        self.assertNotIn(stock_user_grp, all_branches_grp.implied_ids)
        self.branch2_user.group_ids = [Command.link(all_branches_grp.id)]
        self.env.invalidate_all()
        self.assertTrue(Quant.search([('location_id', '=', self.branch1.lot_stock_id.id)]))
        self.assertTrue(Quant.search([('location_id', '=', self.main_wh.lot_stock_id.id)]))
        self.assertEqual(prod_b2.qty_available, 142)
        with self.assertRaises(AccessError):
            self.env['product.value'].with_user(self.branch2_user).search([], limit=1)

        # Stock Manager does NOT get forced into group_stock_all_branches:
        # disabling View All Branches Stock stays disabled even on Stock Managers / admin.
        QuantMgr = self.env['stock.quant'].with_user(self.manager)
        self.assertFalse(self.manager.can_view_all_branches_stock)
        self.assertFalse(QuantMgr.search([('location_id', '=', self.branch1.lot_stock_id.id)]))
        self.manager.group_ids = [Command.link(all_branches_grp.id)]
        self.env.invalidate_all()
        self.assertTrue(self.manager.can_view_all_branches_stock)
        self.assertTrue(QuantMgr.search([('location_id', '=', self.branch1.lot_stock_id.id)]))
        self.manager.group_ids = [Command.unlink(all_branches_grp.id)]
        self.env.invalidate_all()
        self.assertFalse(self.manager.can_view_all_branches_stock)
        self.assertFalse(QuantMgr.search([('location_id', '=', self.branch1.lot_stock_id.id)]))

        admin = self.env.ref('base.user_admin')
        # Replicate UI onchange (notification_type depends on all_group_ids and triggers an
        # empty-recordset write() on group_ids); group_stock_all_branches must NOT snap back.
        admin.group_ids = [Command.link(all_branches_grp.id)]
        new_gids = [gid for gid in admin.group_ids.ids if gid != all_branches_grp.id]
        onchange_res = admin.onchange(
            {'group_ids': [Command.set(new_gids)]},
            ['group_ids'],
            {'group_ids': {'fields': {}}, 'notification_type': {}},
        )
        self.assertNotIn('group_ids', onchange_res.get('value', {}))

        admin.group_ids = [Command.unlink(all_branches_grp.id)]
        self.env.invalidate_all()
        self.assertNotIn(all_branches_grp, admin.all_group_ids)
        self.assertFalse(admin.can_view_all_branches_stock)

    # 9-13. Internal Transfer approval steps (sale_and_purchase_approvals_steps)
    def _internal_steps(self, *rows):
        return self.env['approval.steps'].create([
            {'type': 'internal_transfer', 'sequence': seq, 'user_id': user.id,
             'warehouse_id': warehouse.id if warehouse else False}
            for seq, user, warehouse in rows])

    def _ops_manager(self):
        """An approver who is neither a Stock Manager nor a user of the dispatching warehouse."""
        return self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Operations Manager (test)', 'login': 't_ops_manager', 'email': 't_ops_manager@example.com',
            'group_ids': [Command.set([self.env.ref('base.group_user').id,
                                      self.env.ref('stock.group_stock_user').id])],
            'property_warehouse_id': self.branch2.id,
        })

    def _approval_required(self, picking):
        return picking.activity_ids.filtered(lambda a: a.summary == 'Approval Required')

    def test_09_approval_steps_sequence_chain(self):
        ops = self._ops_manager()
        self._internal_steps((10, self.storekeeper, None), (20, ops, None))
        picking = self._transfer(self.branch1_user, self.main_wh, self.branch1, 20).with_env(self.env)
        self.assertTrue(picking.internal_approval_required)
        self.assertTrue(picking.with_user(self.branch1_user).can_submit_internal_approval)
        with self.assertRaisesRegex(UserError, 'Approve'):
            picking.with_user(self.storekeeper).action_dispatch_goods()
        with self.assertRaisesRegex(UserError, 'cannot be validated directly'):
            picking.with_user(self.storekeeper).button_validate()

        picking.with_user(self.branch1_user).action_submit_internal_transfer_approval()
        self.assertEqual((picking.state, picking.transfer_status, picking.approval_step_sequence),
                         ('to_approve', 'to_approve', 10))
        self.assertEqual(self._approval_required(picking).user_id, self.storekeeper)
        for user in (self.branch1_user, ops):
            with self.assertRaises(AccessError):
                picking.with_user(user).button_approve_delivery()
        with self.assertRaises(UserError):
            picking.with_user(self.storekeeper).button_validate()
        with self.assertRaises(UserError):
            picking.with_user(self.storekeeper).action_dispatch_goods()

        picking.with_user(self.storekeeper).button_approve_delivery()
        self.assertEqual((picking.transfer_status, picking.approval_step_sequence), ('to_approve', 20))
        self.assertEqual(self._approval_required(picking).user_id, ops)
        self.assertIn(picking, self.env['stock.picking'].with_user(ops).search([('show_approve_button', '=', True)]))

        picking.with_user(ops).button_approve_delivery()
        self.assertEqual((picking.approval_status, picking.transfer_status), ('approved', 'approved'))
        self.assertNotEqual(picking.state, 'to_approve')
        self.assertFalse(self._approval_required(picking))
        follow_up = picking.activity_ids.filtered(lambda a: a.summary == 'Approved - Dispatch Goods')
        self.assertEqual(follow_up.user_id, ops)
        # the approver may dispatch; the requesting branch may not
        self.assertTrue(picking.with_user(ops).can_dispatch_transfer)
        self.assertFalse(picking.with_user(self.branch1_user).can_dispatch_transfer)

        picking.with_user(self.storekeeper).action_dispatch_goods()
        self.assertEqual(picking.transfer_status, 'transit')
        self.assertTrue(picking.dispatch_date)
        picking.with_user(self.branch1_user).action_confirm_receipt()
        self.assertEqual((picking.transfer_status, picking.state), ('done', 'done'))
        self.assertEqual(self._qty(self.branch1), 50)
        self.assertEqual(self._qty(self.main_wh), 80)

    def test_10_parallel_approvers(self):
        ops = self._ops_manager()
        self._internal_steps((10, self.storekeeper, None), (10, ops, None))
        picking = self._transfer(self.branch1_user, self.main_wh, self.branch1, 5).with_env(self.env)
        picking.with_user(self.branch1_user).action_submit_internal_transfer_approval()
        self.assertEqual(self._approval_required(picking).user_id, self.storekeeper | ops)
        # either of them approves; the other one's pending approval goes away
        picking.with_user(ops).button_approve_delivery()
        self.assertEqual((picking.approval_status, picking.transfer_status), ('approved', 'approved'))
        self.assertFalse(self._approval_required(picking))

    def test_11_rejection_reason(self):
        self._internal_steps((10, self.storekeeper, None))
        picking = self._transfer(self.branch1_user, self.main_wh, self.branch1, 5).with_env(self.env)
        picking.with_user(self.branch1_user).action_submit_internal_transfer_approval()
        action = picking.with_user(self.storekeeper).action_cancel()
        self.assertEqual(action['res_model'], 'approval.cancel.wizard')
        wizard = self.env['approval.cancel.wizard'].with_user(self.storekeeper).with_context(
            action['context']).create({'reason': 'Not enough stock for the main store'})
        wizard.action_confirm_cancel()
        self.assertEqual((picking.state, picking.approval_status, picking.transfer_status),
                         ('cancel', 'cancelled', 'draft'))
        self.assertTrue(any('Not enough stock for the main store' in (m.body or '') for m in picking.message_ids))

    def test_12_source_warehouse_filter(self):
        self._internal_steps((10, self.manager, self.branch1))
        # resupply from the main warehouse: not matched, direct storekeeper approval
        resupply = self._transfer(self.storekeeper, self.main_wh, self.branch1, 5).with_env(self.env)
        self.assertFalse(resupply.internal_approval_required)
        self.assertFalse(resupply.can_submit_internal_approval)
        resupply.with_user(self.storekeeper).action_approve_transfer()
        self.assertEqual(resupply.transfer_status, 'approved')
        # leaving Branch One: matched, so the direct Approve submits it for approval
        branch = self._transfer(self.branch1_user, self.branch1, self.branch2, 5).with_env(self.env)
        self.assertTrue(branch.internal_approval_required)
        branch.with_user(self.branch1_user).action_approve_transfer()
        self.assertEqual((branch.state, branch.transfer_status), ('to_approve', 'to_approve'))
        self.assertEqual(self._approval_required(branch).user_id, self.manager)

    def test_13_transfers_approved_before_steps(self):
        in_transit = self._transfer(self.storekeeper, self.main_wh, self.branch1, 5).with_env(self.env)
        in_transit.with_user(self.storekeeper).action_approve_transfer()
        in_transit.with_user(self.storekeeper).action_dispatch_goods()
        approved = self._transfer(self.storekeeper, self.main_wh, self.branch1, 5).with_env(self.env)
        approved.with_user(self.storekeeper).action_approve_transfer()
        self._internal_steps((10, self.manager, None))
        # already dispatched: received as usual, not sent back for approval
        in_transit.with_user(self.branch1_user).action_confirm_receipt()
        self.assertEqual(in_transit.transfer_status, 'done')
        # approved directly but not dispatched: must now clear the approval steps
        with self.assertRaisesRegex(UserError, 'approval steps'):
            approved.with_user(self.storekeeper).action_dispatch_goods()
        self.assertTrue(approved.can_submit_internal_approval)
        approved.with_user(self.storekeeper).action_submit_internal_transfer_approval()
        approved.with_user(self.manager).button_approve_delivery()
        approved.with_user(self.storekeeper).action_dispatch_goods()
        self.assertEqual(approved.transfer_status, 'transit')

    # 14-16. Scrap / Disposal Approval & Ministry of Environment tracking
    def _create_scrap_move(self, user, qty=2, warehouse=None, reason=None):
        warehouse = warehouse or self.branch1
        vals = {
            'product_id': self.product.id,
            'product_uom_qty': qty,
            'quantity': qty,
            'location_id': warehouse.lot_stock_id.id,
            'location_dest_id': (self.company.scrap_location_id.id
                                 or self.env.ref('stock.stock_location_scrapped').id),
            'is_scrap': True,
        }
        if reason:
            vals['scrap_reason_tag_ids'] = [Command.set([reason.id])]
        return self.env['stock.move'].with_user(user).create(vals)

    def test_14_scrap_approval_steps_flow(self):
        reason = self.env['stock.scrap.reason.tag'].create({'name': 'Damaged'})
        ops = self._ops_manager()
        self.env['approval.steps'].create([
            {'type': 'scrap', 'sequence': 10, 'user_id': self.storekeeper.id, 'warehouse_id': self.branch1.id},
            {'type': 'scrap', 'sequence': 20, 'user_id': ops.id, 'warehouse_id': self.branch1.id},
        ])
        move = self._create_scrap_move(self.branch1_user, qty=2, warehouse=self.branch1, reason=reason)
        move_admin = move.with_env(self.env)

        # Direct confirm blocked for both branch user and manager while approval steps apply
        with self.assertRaises(AccessError):
            move.action_scrap()
        with self.assertRaisesRegex(UserError, 'Submit it for approval'):
            move.with_user(self.manager).action_scrap()

        # Submit for approval
        move.action_submit_scrap_approval()
        self.assertEqual((move_admin.state, move_admin.approval_status, move_admin.approval_step_sequence),
                         ('to_approve', 'to_approve', 10))
        self.assertEqual(self._approval_required(move_admin).user_id, self.storekeeper)
        self.assertIn(move_admin, self.env['stock.move'].with_user(self.storekeeper).search([
            ('is_scrap', '=', True), ('show_approve_button', '=', True)]))

        # Non-approver cannot approve; step 10 approves -> advances to step 20
        with self.assertRaises(AccessError):
            move.with_user(ops).button_approve_scrap()
        move.with_user(self.storekeeper).button_approve_scrap()
        self.assertEqual((move_admin.state, move_admin.approval_step_sequence), ('to_approve', 20))
        self.assertEqual(self._approval_required(move_admin).user_id, ops)

        # Step 20 approves -> ready to confirm
        move.with_user(ops).button_approve_scrap()
        self.assertEqual((move_admin.state, move_admin.approval_status), ('draft', 'approved'))
        self.assertEqual(move_admin.scrap_approved_by_id, ops)
        self.assertTrue(move_admin.scrap_approved_date)

        # Branch user confirms approved scrap
        qty_before = self._qty(self.branch1)
        move.action_scrap()
        self.assertEqual(move_admin.state, 'done')
        self.assertEqual(self._qty(self.branch1), qty_before - 2)

    def test_15_scrap_rejection_with_reason(self):
        reason = self.env['stock.scrap.reason.tag'].create({'name': 'Near Expiry'})
        # Fallback mode (no scrap steps configured): routes to Stock Manager
        self.env['approval.steps'].search([('type', '=', 'scrap')]).unlink()
        move = self._create_scrap_move(self.branch1_user, qty=1, warehouse=self.branch1, reason=reason)
        move_admin = move.with_env(self.env)
        move.action_submit_scrap_approval()
        self.assertEqual(move_admin.state, 'to_approve')
        self.assertIn(self.manager, self._approval_required(move_admin).user_id)

        action = move.with_user(self.manager).action_cancel_scrap_approval()
        self.assertEqual(action['res_model'], 'approval.cancel.wizard')
        wizard = self.env['approval.cancel.wizard'].with_user(self.manager).with_context(
            action['context']).create({'reason': 'Obtain Ministry permit first'})
        wizard.action_confirm_cancel()

        self.assertEqual((move_admin.state, move_admin.approval_status), ('cancel', 'cancelled'))
        self.assertTrue(any('Obtain Ministry permit first' in (m.body or '') for m in move_admin.message_ids))
        with self.assertRaisesRegex(UserError, 'rejected/cancelled'):
            move.with_user(self.manager).action_scrap()

    def test_16_scrap_mandatory_reason_and_env_fields(self):
        move = self._create_scrap_move(self.branch1_user, qty=1, warehouse=self.branch1, reason=None)
        with self.assertRaisesRegex(UserError, 'Scrap Reason'):
            move.action_submit_scrap_approval()

        Tag = self.env['stock.scrap.reason.tag']
        reason = Tag.search([('name', '=', 'Expired')], limit=1) or Tag.create({'name': 'Expired'})
        move.write({
            'scrap_reason_tag_ids': [Command.set([reason.id])],
            'env_permit_no': 'MW 0481/2026',
            'disposal_agency': 'United for Waste Treatment',
            'disposal_weight_kg': 5.0,
            'disposal_date': fields.Date.today(),
        })
        self.assertEqual(move.env_permit_no, 'MW 0481/2026')
        self.assertEqual(move.disposal_weight_kg, 5.0)
        self.assertEqual(move.with_user(self.manager).scrap_value, 100.0)

        # Lot-tracked scrap stays in 'draft' (New), never jumping to 'assigned' (Available)
        lot_product = self.env['product.product'].create({
            'name': 'Lot Vaccine (test)',
            'type': 'consu',
            'is_storable': True,
            'tracking': 'lot',
        })
        lot = self.env['stock.lot'].create({
            'name': 'LOT-SCRAP-01',
            'product_id': lot_product.id,
        })
        self.env['stock.quant']._update_available_quantity(lot_product, self.branch1.lot_stock_id, 5.0, lot_id=lot)
        lot_scrap = self.env['stock.move'].with_user(self.branch1_user).create({
            'product_id': lot_product.id,
            'quantity': 1.0,
            'lot_ids': [Command.set([lot.id])],
            'scrap_reason_tag_ids': [Command.set([reason.id])],
            'location_id': self.branch1.lot_stock_id.id,
            'location_dest_id': (self.company.scrap_location_id.id
                                 or self.env.ref('stock.stock_location_scrapped').id),
            'is_scrap': True,
        })
        self.assertEqual(lot_scrap.state, 'draft')
        lot_scrap.action_submit_scrap_approval()
        self.assertEqual(lot_scrap.state, 'to_approve')
        lot_scrap.with_user(self.manager).button_approve_scrap()
        self.assertEqual((lot_scrap.state, lot_scrap.approval_status), ('draft', 'approved'))
        lot_scrap.action_scrap()
        self.assertEqual(lot_scrap.state, 'done')

    def test_17_lot_expiry_status_and_manual_expire(self):
        product = self.env['product.product'].create({
            'name': 'Enrofloxacin 10% (status test)',
            'is_storable': True,
            'tracking': 'lot',
            'use_expiration_date': True,
            'expiry_alert_days': 30,
        })
        now = fields.Datetime.now()
        Lot = self.env['stock.lot']

        lot_active = Lot.create({
            'name': 'ST-ACTIVE', 'product_id': product.id,
            'expiration_date': now + timedelta(days=90),
        })
        lot_near = Lot.create({
            'name': 'ST-NEAR', 'product_id': product.id,
            'expiration_date': now + timedelta(days=15),
        })
        product_no_exp = self.env['product.product'].create({
            'name': 'Bandage Roll (no expiry date test)',
            'is_storable': True,
            'tracking': 'lot',
            'use_expiration_date': False,
        })
        lot_exp = Lot.create({
            'name': 'ST-EXP', 'product_id': product.id,
            'expiration_date': now - timedelta(days=2),
        })
        lot_no_date = Lot.create({'name': 'ST-NODATE', 'product_id': product_no_exp.id})

        self.assertEqual(lot_active.expiry_state, 'active')
        self.assertEqual(lot_near.expiry_state, 'near_expiry')
        self.assertEqual(lot_exp.expiry_state, 'expired')
        self.assertEqual(lot_no_date.expiry_state, 'active')

        # Quant mirrors lot_expiry_state
        quant = self.env['stock.quant']._update_available_quantity(
            product, self.branch1.lot_stock_id, 5, lot_id=lot_active)
        quant = self.env['stock.quant'].search([
            ('product_id', '=', product.id),
            ('location_id', '=', self.branch1.lot_stock_id.id),
            ('lot_id', '=', lot_active.id),
        ])
        self.assertEqual(quant.lot_expiry_state, 'active')

        # Non-manager cannot manually expire
        with self.assertRaises(AccessError):
            lot_active.with_user(self.branch1_user).action_mark_expired()

        # Stock manager manually expires an active lot with reason
        lot_active.with_user(self.manager).write({'manual_expiry_reason': 'Cold-chain breach'})
        lot_active.with_user(self.manager).action_mark_expired()
        self.assertTrue(lot_active.is_manually_expired)
        self.assertEqual(lot_active.expiry_state, 'expired')
        self.assertEqual(quant.lot_expiry_state, 'expired')

        # Manually expired lot without expiration_date does not crash daily digest
        self.env['stock.quant']._update_available_quantity(
            product_no_exp, self.branch1.lot_stock_id, 2, lot_id=lot_no_date)
        lot_no_date.with_user(self.manager).action_mark_expired()
        self.assertEqual(lot_no_date.expiry_state, 'expired')
        mails = Lot._cron_branch_near_expiry_alerts()
        mail = mails.filtered(lambda m: self.branch1.name in m.subject)
        self.assertIn('ST-NODATE', mail.body_html)

        # Reactivate restores date-based status
        lot_active.with_user(self.manager).action_reactivate_lot()
        self.assertFalse(lot_active.is_manually_expired)
        self.assertEqual(lot_active.expiry_state, 'active')

    def test_18_lot_expiry_status_cron_refresh(self):
        product = self.env['product.product'].create({
            'name': 'Tylosin 20% (cron status test)',
            'is_storable': True,
            'tracking': 'lot',
            'use_expiration_date': True,
            'expiry_alert_days': 60,
        })
        now = fields.Datetime.now()
        lot = self.env['stock.lot'].create({
            'name': 'CRON-LOT-01',
            'product_id': product.id,
            'expiration_date': now + timedelta(days=120),
        })
        self.assertEqual(lot.expiry_state, 'active')

        # Simulate passage of time without triggering ORM @api.depends
        self.env.cr.execute(
            "UPDATE stock_lot SET expiration_date = %s WHERE id = %s",
            (now + timedelta(days=20), lot.id),
        )
        lot.invalidate_recordset(['expiration_date', 'expiry_state'])
        self.assertEqual(lot.expiry_state, 'active')

        self.env['stock.lot']._cron_refresh_expiry_states()
        self.assertEqual(lot.expiry_state, 'near_expiry')

        self.env.cr.execute(
            "UPDATE stock_lot SET expiration_date = %s WHERE id = %s",
            (now - timedelta(days=1), lot.id),
        )
        lot.invalidate_recordset(['expiration_date', 'expiry_state'])
        self.env['stock.lot']._cron_refresh_expiry_states()
        self.assertEqual(lot.expiry_state, 'expired')
