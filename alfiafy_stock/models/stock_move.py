# -*- coding: utf-8 -*-
from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from odoo.addons.sale_and_purchase_approvals_steps.models.approvals import (
    APPROVAL_ACTIVITY_XMLID,
    APPROVAL_GROUP_XMLID,
    approver_names,
    check_approval_cancel_allowed,
    check_approver_allowed,
    close_approval_activities,
    current_approvers,
    notify_approvers,
    notify_requester,
    post_approval_cancellation,
    schedule_requester_activity,
    search_show_approve_button,
)


class StockMove(models.Model):
    _name = 'stock.move'
    _inherit = ['stock.move', 'mail.thread', 'mail.activity.mixin']

    state = fields.Selection(
        selection_add=[('to_approve', 'To Approve'), ('done',)],
        ondelete={'to_approve': 'set default'},
    )
    approval_status = fields.Selection([
        ('to_approve', 'Waiting for Approval'),
        ('approved', 'Approved'),
        ('cancelled', 'Rejected / Cancelled'),
    ], string='Approval Status', copy=False, readonly=True, tracking=True)
    approval_step_sequence = fields.Integer(
        string='Approval Step Sequence', default=0, copy=False,
    )
    show_approve_button = fields.Boolean(
        compute='_compute_show_approve_button',
        search='_search_show_approve_button',
    )
    can_submit_scrap_approval = fields.Boolean(
        string='Can Submit Scrap for Approval',
        compute='_compute_scrap_button_visibility',
    )
    can_confirm_scrap = fields.Boolean(
        string='Can Confirm Scrap',
        compute='_compute_scrap_button_visibility',
    )
    scrap_submitted_by_id = fields.Many2one(
        'res.users', string='Requested By', copy=False, readonly=True,
    )
    scrap_approved_by_id = fields.Many2one(
        'res.users', string='Approved By', copy=False, readonly=True,
    )
    scrap_approved_date = fields.Datetime(
        string='Approved On', copy=False, readonly=True,
    )
    scrap_value = fields.Float(
        string='Scrap Value',
        compute='_compute_scrap_value',
        digits='Product Price',
        groups='stock.group_stock_manager',
        help="Quantity x product standard cost.",
    )

    # Ministry of Environment Waste Disposal Permit tracking
    env_permit_no = fields.Char(
        string='Ministry Permit No.',
        copy=False,
        help="Ministry of Environment Hazardous Healthcare Waste Disposal Permit number (e.g. MW 0481/2026).",
    )
    disposal_agency = fields.Char(
        string='Disposal Agency',
        copy=False,
        help="Authorized waste treatment/disposal company named on the permit.",
    )
    disposal_weight_kg = fields.Float(
        string='Disposal Weight (kg)',
        copy=False,
        digits=(10, 3),
    )
    disposal_date = fields.Date(
        string='Disposal / Collection Date',
        copy=False,
    )

    def _track_subtype(self, init_values):
        self.ensure_one()
        if not self.is_scrap:
            return False
        return super()._track_subtype(init_values)

    @api.depends('quantity', 'product_uom_qty', 'product_id', 'company_id')
    def _compute_scrap_value(self):
        for move in self:
            if not move.is_scrap or not move.product_id:
                move.scrap_value = 0.0
                continue
            qty = move.quantity or move.product_uom_qty
            cost = move.sudo().product_id.with_company(move.company_id).standard_price
            move.scrap_value = abs(qty * cost)

    def _is_branch_to_branch(self):
        """Internal transfer from one branch to another branch.

        A branch is a warehouse other than the main warehouse of the company
        (the first warehouse, by sequence).
        """
        self.ensure_one()
        picking_type = self.picking_type_id or self.picking_id.picking_type_id
        if picking_type.code != 'internal':
            return False
        source_wh = self.location_id.warehouse_id
        dest_wh = self.location_dest_id.warehouse_id
        if not source_wh or not dest_wh or source_wh == dest_wh:
            return False
        main_wh = self.env['stock.warehouse'].sudo().search(
            [('company_id', '=', source_wh.company_id.id)], limit=1)
        return main_wh not in (source_wh, dest_wh)

    def _check_branch_transfer_limit(self):
        """Block a branch-to-branch transfer above the product's Max Branch
        Transfer Qty, unless the user is a Stock Manager (management)."""
        if self.env.user.has_group('stock.group_stock_manager'):
            return
        for move in self:
            product = move.product_id
            limit = product.max_transfer_qty
            if not limit or move.is_scrap or move.state == 'cancel' or not move._is_branch_to_branch():
                continue
            qty = max(move.product_uom_qty, move.quantity)
            if move.uom_id and move.uom_id != product.uom_id:
                qty = move.uom_id._compute_quantity(qty, product.uom_id)
            if product.uom_id.compare(qty, limit) > 0:
                raise UserError(self.env._(
                    "Branch-to-branch transfer limit exceeded for %(product)s: %(qty)s %(uom)s requested, "
                    "maximum %(limit)s %(uom)s per transfer (%(src)s to %(dst)s). "
                    "Only a Stock Manager can authorise a larger transfer.",
                    product=product.display_name, qty=qty, limit=limit, uom=product.uom_id.name,
                    src=move.location_id.warehouse_id.name, dst=move.location_dest_id.warehouse_id.name))

    @api.model_create_multi
    def create(self, vals_list):
        moves = super().create(vals_list)
        moves._check_branch_transfer_limit()
        return moves

    def write(self, vals):
        res = super().write(vals)
        if {'product_uom_qty', 'quantity', 'location_id', 'location_dest_id', 'product_id'} & set(vals):
            self._check_branch_transfer_limit()
        return res

    def _action_done(self, cancel_backorder=False):
        self._check_branch_transfer_limit()
        return super()._action_done(cancel_backorder=cancel_backorder)

    def _recompute_state(self):
        """Keep scrap moves in 'draft' until submitted/confirmed and protect 'to_approve'."""
        if self.env.context.get('preserve_state'):
            return
        scrap_reset = self.filtered(
            lambda m: m.is_scrap and m.state not in ('draft', 'to_approve', 'done', 'cancel')
        )
        if scrap_reset:
            scrap_reset.state = 'draft'
        other_moves = self.filtered(lambda m: not m.is_scrap and m.state != 'to_approve')
        if other_moves:
            return super(StockMove, other_moves)._recompute_state()

    # ------------------------------------------------------------------
    # Scrap Approval Workflow (BRD 1.5 #7 / Customization #20)
    # ------------------------------------------------------------------
    def _get_matching_scrap_steps(self):
        """Return, in sequence order, the configured 'scrap' approval steps
        that apply to this scrap move."""
        self.ensure_one()
        if not self.is_scrap:
            return self.env['approval.steps']
        all_steps = self.env['approval.steps'].sudo().search([
            ('company_id', '=', self.company_id.id),
            ('type', '=', 'scrap'),
        ], order='sequence asc')
        return all_steps.filtered(lambda step: step._matches_scrap_move(self))

    def _approval_matching_steps(self):
        return self._get_matching_scrap_steps()

    def _approval_requester(self):
        self.ensure_one()
        return self.scrap_submitted_by_id or self.create_uid

    def _default_scrap_managers(self):
        root_id = self.env.ref('base.user_root').id
        return self.env.ref('stock.group_stock_manager').sudo().all_user_ids.filtered(
            lambda u: u.active and not u.share and u.id != root_id
        )

    @api.depends('is_scrap', 'state', 'approval_step_sequence', 'location_id',
                 'quantity', 'product_id', 'company_id')
    @api.depends_context('uid')
    def _compute_show_approve_button(self):
        is_approval_admin = self.env.user.has_group(APPROVAL_GROUP_XMLID)
        is_stock_manager = self.env.user.has_group('stock.group_stock_manager')
        for move in self:
            if not move.is_scrap or move.state != 'to_approve':
                move.show_approve_button = False
                continue
            if is_approval_admin:
                move.show_approve_button = True
                continue
            steps = move._get_matching_scrap_steps()
            if steps:
                step_users = steps.filtered(
                    lambda s: s.sequence == move.approval_step_sequence
                ).mapped('user_id')
                move.show_approve_button = self.env.uid in step_users.ids
            else:
                move.show_approve_button = is_stock_manager

    def _search_show_approve_button(self, operator, value):
        return search_show_approve_button(self, operator, value)

    @api.depends('is_scrap', 'state', 'approval_status', 'location_id',
                 'quantity', 'product_id', 'company_id')
    @api.depends_context('uid')
    def _compute_scrap_button_visibility(self):
        is_stock_manager = self.env.user.has_group('stock.group_stock_manager')
        for move in self:
            if not move.is_scrap or move.state in ('done', 'cancel'):
                move.can_submit_scrap_approval = False
                move.can_confirm_scrap = False
                continue
            steps = move._get_matching_scrap_steps()
            if move.state == 'to_approve':
                move.can_submit_scrap_approval = False
                move.can_confirm_scrap = False
            elif move.approval_status == 'approved':
                move.can_submit_scrap_approval = False
                move.can_confirm_scrap = True
            elif move.approval_status == 'cancelled':
                move.can_submit_scrap_approval = False
                move.can_confirm_scrap = False
            elif steps:
                move.can_submit_scrap_approval = True
                move.can_confirm_scrap = False
            else:
                move.can_submit_scrap_approval = not is_stock_manager
                move.can_confirm_scrap = is_stock_manager

    def _validate_scrap_request(self):
        self.ensure_one()
        if not self.is_scrap:
            raise UserError(self.env._("Only scrap moves can be submitted for scrap approval."))
        if self.uom_id.is_zero(self.quantity):
            raise UserError(self.env._("You can only enter positive quantities."))
        if self.product_id.tracking in ('lot', 'serial') and not self.lot_ids:
            raise UserError(self.env._("You must select a lot/serial number."))
        if not self.scrap_reason_tag_ids:
            raise UserError(self.env._("Please select a Scrap Reason before submitting or confirming."))

    def action_submit_scrap_approval(self):
        """Submit a draft scrap move for management approval."""
        for move in self:
            move._validate_scrap_request()
            if move.state in ('done', 'cancel'):
                raise UserError(self.env._("%s is already done or cancelled.", move.display_name))
            if move.state == 'to_approve' or move.approval_status == 'to_approve':
                raise UserError(self.env._("%s is already waiting for approval.", move.display_name))
            if move.approval_status == 'approved':
                raise UserError(self.env._("%s is already approved.", move.display_name))

            steps = move._get_matching_scrap_steps()
            if steps:
                first_sequence = min(steps.mapped('sequence'))
                first_steps = steps.filtered(lambda s: s.sequence == first_sequence)
                approvers = first_steps.mapped('user_id')
                approver_label = approver_names(first_steps)
            else:
                first_sequence = 0
                approvers = move._default_scrap_managers()
                if not approvers:
                    raise UserError(self.env._(
                        "No Scrap approval step or Stock Manager is configured to approve this disposal."
                    ))
                approver_label = ', '.join(approvers.mapped('name'))

            move.sudo().write({
                'state': 'to_approve',
                'approval_status': 'to_approve',
                'approval_step_sequence': first_sequence,
                'scrap_submitted_by_id': self.env.uid,
            })
            notify_approvers(move.sudo(), approvers)
            move.sudo().message_post(body=Markup(self.env._(
                "Scrap disposal submitted for approval by %(user)s. Waiting for <b>%(approvers)s</b>."
            )) % {
                'user': self.env.user.display_name,
                'approvers': approver_label,
            })
        return True

    def _finish_scrap_approval(self, move):
        move.sudo().write({
            'state': 'draft',
            'approval_status': 'approved',
            'scrap_approved_by_id': self.env.uid,
            'scrap_approved_date': fields.Datetime.now(),
        })
        close_approval_activities(move.sudo())
        move.sudo().message_post(body=self.env._(
            "Scrap disposal approved by %s.", self.env.user.display_name
        ))
        schedule_requester_activity(
            move.sudo(),
            summary=self.env._("Approved - Confirm Scrap"),
            note=Markup(self.env._(
                "%(record)s is approved by %(approver)s.<br/>Click Confirm to post the scrap."
            )) % {
                'record': move.display_name,
                'approver': self.env.user.display_name,
            },
        )

    def button_approve_scrap(self):
        """Approve a scrap disposal request (steps or Stock Manager fallback)."""
        for move in self:
            if not move.is_scrap or move.state != 'to_approve':
                raise UserError(self.env._("%s is not waiting for scrap approval.", move.display_name))
            steps = move._get_matching_scrap_steps()
            if steps:
                is_admin = check_approver_allowed(move, steps)
                close_approval_activities(move.sudo(), user=self.env.user)
                if is_admin:
                    self._finish_scrap_approval(move)
                    continue
                remaining = steps.filtered(lambda s: s.sequence > move.approval_step_sequence)
                if remaining:
                    next_sequence = min(remaining.mapped('sequence'))
                    next_steps = remaining.filtered(lambda s: s.sequence == next_sequence)
                    for user in current_approvers(move) - self.env.user:
                        move.sudo().activity_unlink([APPROVAL_ACTIVITY_XMLID], user_id=user.id)
                    move.sudo().write({
                        'state': 'to_approve',
                        'approval_step_sequence': next_sequence,
                    })
                    notify_approvers(move.sudo(), next_steps.mapped('user_id'))
                    notify_requester(move.sudo(), Markup(self.env._(
                        "Approved by <b>%(approver)s</b>. Now awaiting approval from <b>%(next_approvers)s</b>."
                    )) % {
                        'approver': self.env.user.display_name,
                        'next_approvers': approver_names(next_steps),
                    })
                else:
                    self._finish_scrap_approval(move)
            else:
                if not (
                    self.env.user.has_group(APPROVAL_GROUP_XMLID)
                    or self.env.user.has_group('stock.group_stock_manager')
                ):
                    raise AccessError(self.env._("Only a Stock Manager can approve this scrap disposal."))
                close_approval_activities(move.sudo(), user=self.env.user)
                self._finish_scrap_approval(move)
        return True

    def _scrap_cancel_role(self):
        self.ensure_one()
        steps = self._get_matching_scrap_steps()
        if steps:
            return check_approval_cancel_allowed(self)
        if (
            self.env.user.has_group(APPROVAL_GROUP_XMLID)
            or self.env.user.has_group('stock.group_stock_manager')
        ):
            return 'approver'
        requester = self._approval_requester()
        if requester and self.env.uid == requester.id:
            return 'requester'
        raise AccessError(self.env._(
            "Only a Stock Manager or the requester can cancel %s while it is waiting for approval.",
            self.display_name,
        ))

    def _open_scrap_cancel_wizard(self, role):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Reject Request") if role == 'approver' else self.env._("Withdraw Request"),
            'res_model': 'approval.cancel.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_res_model': self._name,
                'default_res_id': self.id,
                'default_record_name': self.display_name,
                'default_is_approver': role == 'approver',
            },
        }

    def action_cancel_scrap_approval(self):
        reason = self.env.context.get('approval_cancel_reason')
        pending = self.filtered(lambda m: m.is_scrap and m.state == 'to_approve')
        if pending and not reason:
            if len(pending) == 1:
                role = pending._scrap_cancel_role()
                return pending._open_scrap_cancel_wizard(role)
            raise UserError(self.env._(
                "Reject or withdraw pending scrap requests one at a time so a reason can be recorded."
            ))

        plan = []
        for move in pending:
            role = move._scrap_cancel_role()
            steps = move._get_matching_scrap_steps()
            approvers = current_approvers(move) if steps else move._default_scrap_managers()
            plan.append((move, role, approvers))

        if pending:
            close_approval_activities(pending.sudo())
            pending.sudo().write({
                'state': 'cancel',
                'approval_status': 'cancelled',
                'approval_step_sequence': 0,
            })

        if reason:
            for move, role, approvers in plan:
                post_approval_cancellation(move.sudo(), role, approvers, reason)
        return True

    def _approval_cancel(self, reason):
        self.ensure_one()
        return self.with_context(approval_cancel_reason=reason).action_cancel_scrap_approval()

    def action_scrap(self):
        """Enforce mandatory reason and scrap approval before posting."""
        self.ensure_one()
        move = self
        if move.state == 'to_approve':
            raise UserError(self.env._(
                "%s is waiting for approval and cannot be confirmed yet.", move.display_name
            ))
        if move.approval_status == 'cancelled':
            raise UserError(self.env._(
                "%s was rejected/cancelled during approval and cannot be confirmed.", move.display_name
            ))
        if not move.scrap_reason_tag_ids:
            raise UserError(self.env._(
                "Please select a Scrap Reason before confirming %s.", move.display_name
            ))
        steps = move._get_matching_scrap_steps()
        if steps and move.approval_status != 'approved':
            if not self.env.user.has_group('stock.group_stock_manager'):
                raise AccessError(self.env._(
                    "Only approved scrap requests can be confirmed. Submit this scrap for approval first."
                ))
            raise UserError(self.env._(
                "Scrap approval steps apply to %s. Submit it for approval before confirming.",
                move.display_name,
            ))
        if not steps and move.approval_status != 'approved' and not self.env.user.has_group('stock.group_stock_manager'):
            raise AccessError(self.env._(
                "Only a Stock Manager or an approved scrap request can write off stock. "
                "Please submit this scrap for approval first."
            ))
        # Run with sudo() after authorization/approval checks so branch-visibility
        # quant rules do not hide actual stock in location_id during scrap posting.
        return super(StockMove, self.sudo()).action_scrap()
