# -*- coding: utf-8 -*-
from odoo import Command, models


class PosSession(models.Model):
    _inherit = 'pos.session'

    def _branch_analytic_distribution(self):
        self.ensure_one()
        analytic_account = self.config_id.analytic_account_id
        return {str(analytic_account.id): 100.0} if analytic_account else {}

    def _tag_expense_commands(self, commands, distribution):
        account_ids = {
            cmd[2]['account_id']
            for cmd in commands
            if isinstance(cmd, (list, tuple)) and len(cmd) == 3 and cmd[0] == Command.CREATE
            and cmd[2].get('account_id')
        }
        if not account_ids:
            return
        expense_ids = set(
            self.env['account.account'].sudo().browse(list(account_ids))
            .filtered(lambda acc: acc.internal_group == 'expense')
            .ids
        )
        for cmd in commands:
            if isinstance(cmd, (list, tuple)) and len(cmd) == 3 and cmd[0] == Command.CREATE:
                vals = cmd[2]
                if vals.get('account_id') in expense_ids:
                    # Keep COGS lines out of `display_type='product'` so
                    # account.move.line._compute_analytic_distribution() does not wipe it.
                    vals.setdefault('display_type', 'cogs')
                    vals['analytic_distribution'] = {
                        **(vals.get('analytic_distribution') or {}),
                        **distribution,
                    }

    def _create_session_account_move(self, orders):
        """Session closing entry (Odoo 20 replacement of _create_account_move):
        tag its sales revenue and COGS expense lines with the branch analytic
        account of the register."""
        distribution = self._branch_analytic_distribution()
        if distribution and orders:
            self = self.with_context(alfiafy_branch_analytic_distribution=distribution)
            orders = orders.with_context(alfiafy_branch_analytic_distribution=distribution)
        return super()._create_session_account_move(orders)

    def _prepare_session_closing_extra_line_commands(self, orders, refund, payments=[]):
        lines = super()._prepare_session_closing_extra_line_commands(orders, refund, payments=payments)
        distribution = self._branch_analytic_distribution()
        if distribution and lines:
            self._tag_expense_commands(lines, distribution)
        return lines

    def _create_partial_reversal_move_from_session_closing(self, order):
        move = super()._create_partial_reversal_move_from_session_closing(order)
        distribution = self._branch_analytic_distribution()
        if distribution and move:
            target_lines = move.line_ids.filtered(
                lambda line: line.account_id.internal_group in ('income', 'expense')
            )
            for line in target_lines:
                line.analytic_distribution = {
                    **(line.analytic_distribution or {}),
                    **distribution,
                }
        return move
