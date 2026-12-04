# -*- coding: utf-8 -*-
"""Data of the Al Fiafy receipt, rendered on the server (receipt image sent by
WhatsApp / e-mail, raster for server printers).

The POS builds the same ``alf`` keys in JavaScript
(static/src/app/utils/generate_printer_data.js): keep both in sync.
"""
import io
import logging

from PIL import Image

from odoo import models
from odoo.tools.image import image_data_uri
from odoo.tools.misc import format_datetime

_logger = logging.getLogger(__name__)

# 27/11/2026 14:05:09, as on the paper receipt (same pattern for luxon in JS)
ALF_DATETIME_FORMAT = 'dd/MM/yyyy HH:mm:ss'
# Barcode image size; the receipt scales it to 83 % of the width (5:1 ratio, as in JS)
ALF_BARCODE_WIDTH = 600
ALF_BARCODE_HEIGHT = 120


def alf_number(value, digits=3):
    """2.0 -> '2', 1.5 -> '1.5', 0.3333 -> '0.333' (JS: alfNumber)."""
    text = f"{round(value or 0.0, digits) + 0.0:.{digits}f}".rstrip('0').rstrip('.')
    return '0' if text in ('', '-0') else text


class PosOrderReceipt(models.AbstractModel):
    _inherit = 'pos.order.receipt'

    def order_receipt_generate_data(self, basic_receipt=False):
        data = super().order_receipt_generate_data(basic_receipt)
        data['alf'] = self._alf_receipt_data(data) if self.config_id.alf_receipt_enabled else False
        return data

    # ------------------------------------------------------------------
    # Formatting
    # ------------------------------------------------------------------
    def _alf_amount(self, amount):
        """1234.5 -> '1,234.50' (column header and totals carry the currency)."""
        currency = self.currency_id
        amount = currency.round(amount or 0.0)
        if currency.is_zero(amount):
            amount = 0.0
        return f"{amount:,.{currency.decimal_places}f}"

    def _alf_money(self, amount):
        return f"{self._alf_amount(amount)} {self.currency_id.name}"

    # ------------------------------------------------------------------
    # Images
    # ------------------------------------------------------------------
    def _alf_logo(self, mono):
        # Odoo 20: binary field values are BinaryValue objects holding the raw
        # bytes (not base64), and image_data_uri() does the base64 encoding.
        logo = self.config_id.logo
        if not logo:
            return False
        if not mono:
            return image_data_uri(logo)
        # Same as the CSS `filter: brightness(0)` used by the POS (wkhtmltoimage
        # does not support CSS filters): every pixel black, transparency kept.
        try:
            image = Image.open(io.BytesIO(bytes(logo)))
            black = Image.new('RGBA', image.size, (0, 0, 0, 255))
            black.putalpha(image.convert('RGBA').getchannel('A'))
            buffer = io.BytesIO()
            black.save(buffer, format='PNG')
            return image_data_uri(buffer.getvalue())
        except Exception:  # noqa: BLE001 - e.g. SVG logo: print it as it is
            _logger.info("Al Fiafy receipt: logo of %s cannot be printed in black", self.config_id.name)
            return image_data_uri(logo)

    def _alf_barcode(self, value):
        """Code 128 of the receipt number (JS: code128DataUrl)."""
        if not value:
            return False
        try:
            png = self.env['ir.actions.report'].barcode(
                'Code128', value, width=ALF_BARCODE_WIDTH, height=ALF_BARCODE_HEIGHT, humanreadable=0)
        except Exception:  # noqa: BLE001 - never block a receipt for its barcode
            _logger.warning("Al Fiafy receipt: no barcode for %s", value, exc_info=True)
            return False
        return image_data_uri(png)  # raw PNG bytes

    def _alf_qr_value(self):
        config = self.config_id
        if config.alf_receipt_qr_mode == 'custom':
            return (config.alf_receipt_qr_url or '').strip() or False
        if config.alf_receipt_qr_mode == 'portal' and self.state != 'draft':
            return f"{self.env.company.get_base_url()}/pos/ticket?order_uuid={self.uuid}"
        return False

    # ------------------------------------------------------------------
    # Order info
    # ------------------------------------------------------------------
    def _alf_customer_address(self):
        partner = self.partner_id
        if not partner:
            return False
        parts = [partner.street, partner.street2, partner.city, partner.country_id.name]
        address = ", ".join(part.strip() for part in parts if part and part.strip())
        phone = (self.mobile or partner.phone or '').strip()
        return " · ".join(text for text in (address, phone) if text) or False

    def _alf_issued_by(self):
        # Full name: pos_hr prints only the first word ("Dr." for "Dr. Asmaa").
        employee = self.employee_id if 'employee_id' in self._fields else False
        return (employee and employee.name) or self.user_id.name or False

    def _alf_payments(self):
        payments = self.payment_ids.filtered(lambda payment: not payment.is_change)
        names = ", ".join(payments.payment_method_id.mapped('name')) or False
        change = self.amount_return
        show_lines = len(payments) > 1 or not self.currency_id.is_zero(change)
        return {
            'payment_names': names,
            'payment_lines': [{
                'name': payment.payment_method_id.name,
                'amount': self._alf_money(payment.amount),
            } for payment in payments] if show_lines else [],
            'change': self._alf_money(change) if not self.currency_id.is_zero(change) else False,
        }

    # ------------------------------------------------------------------
    # Lines and totals
    # ------------------------------------------------------------------
    def _alf_line_net(self, line, tax_included):
        """Line total after discount, as displayed by the POS (JS: line.displayPrice)."""
        lines = line.combo_line_ids or line
        return sum(lines.mapped('price_subtotal_incl' if tax_included else 'price_subtotal'))

    def _alf_lines(self, receipt_lines):
        """Add the ``alf_*`` keys to the line data; return the totals of the lines.

        Price / Total columns are before discount, so that the Total column adds
        up to the Sub Total and Sub Total - Discount = TOTAL. Global discount
        lines (pos_discount) are not listed: they are part of the discount.
        Non-combo product lines with identical product, UoM, name, unit price,
        discount and note are combined into one receipt row across lots.
        """
        config = self.config_id
        tax_included = config.iface_tax_included == 'total'
        show_lots = config.alf_receipt_show_lots
        discount_product = config.discount_product_id if 'discount_product_id' in config._fields else False
        number = 0
        subtotal = net_total = global_discount = 0.0
        groups = {}
        for data, line in zip(receipt_lines, self.lines):
            is_child = bool(line.combo_parent_id)
            is_combo_parent = bool(line.combo_line_ids)
            is_global_discount = bool(discount_product) and line.product_id == discount_product
            gross = 0.0 if is_child else line._get_price_no_discount(config)
            net = 0.0 if is_child else self._alf_line_net(line, tax_included)
            if is_global_discount:
                global_discount += net
            elif not is_child:
                subtotal += gross
                net_total += net

            uom = line.product_uom_id
            product_tmpl = line.product_id.product_tmpl_id
            alf_name = line.full_product_name or line.product_id.with_context(display_default_code=False).display_name
            alf_name_ar = (
                (product_tmpl.name_ar or '').strip() or False
                if 'name_ar' in product_tmpl._fields
                else False
            )
            lots = list(dict.fromkeys(data.get('lot_names') or []))

            if not is_child and not is_global_discount and not is_combo_parent:
                unit_price = round(gross / line.qty, 6) if line.qty else 0.0
                key = (
                    line.product_id.id or 0,
                    uom.id if uom else 0,
                    alf_name or '',
                    alf_name_ar or '',
                    unit_price,
                    round(line.discount or 0.0, 2),
                    (data.get('customer_note') or '').strip(),
                    1 if line.qty >= 0 else -1,
                )
                if key in groups:
                    group = groups[key]
                    group['qty'] += line.qty
                    group['gross'] += gross
                    for lot in lots:
                        if lot not in group['lots']:
                            group['lots'].append(lot)
                    group['data'].update({
                        'alf_qty': alf_number(group['qty']),
                        'alf_price': self._alf_amount(group['gross'] / group['qty']) if group['qty'] else '',
                        'alf_total': self._alf_amount(group['gross']),
                        'alf_lots': list(group['lots']) if show_lots else [],
                    })
                    data.update({
                        'alf_skip': True,
                        'alf_child': False,
                        'alf_no': '',
                        'alf_name': alf_name,
                        'alf_name_ar': False,
                        'alf_qty': '',
                        'alf_uom': False,
                        'alf_discount': False,
                        'alf_lots': [],
                        'alf_price': '',
                        'alf_total': '',
                    })
                    continue

                number += 1
                groups[key] = {
                    'data': data,
                    'qty': line.qty,
                    'gross': gross,
                    'lots': lots,
                }
            elif not is_child and not is_global_discount:
                number += 1

            data.update({
                'alf_skip': is_global_discount,
                'alf_child': is_child,
                'alf_no': number if not (is_child or is_global_discount) else '',
                'alf_name': alf_name,
                'alf_name_ar': alf_name_ar if not is_global_discount else False,
                'alf_qty': alf_number(line.qty),
                'alf_uom': uom.name if uom and uom != line.product_id.uom_id else False,
                'alf_discount': alf_number(line.discount, 2) if line.discount and not is_child else False,
                'alf_lots': lots if (show_lots and not is_global_discount) else [],
                'alf_price': self._alf_amount(gross / line.qty) if line.qty and not is_child else '',
                'alf_total': self._alf_amount(gross) if not is_child else '',
            })
        return {
            'subtotal': subtotal,
            # positive for a sale; global discount lines are negative
            'discount': (subtotal - net_total) - global_discount,
        }

    def _alf_receipt_data(self, receipt):
        config = self.config_id
        line_totals = self._alf_lines(receipt['lines'])

        # Same sources as the standard receipt (_order_receipt_generate_taxe_data)
        sign = -1 if self.is_refund_or_negative() else 1
        tax_totals = self._get_order_tax_totals()
        total = sign * tax_totals['total_amount_currency']
        tax = sign * tax_totals['tax_amount_currency']
        rounding = sign * tax_totals.get('cash_rounding_base_amount_currency', 0)
        is_zero = self.currency_id.is_zero
        show_tax = config.iface_tax_included != 'total' and not is_zero(tax)

        mono_logo = config.alf_receipt_mono_logo
        qr_value = self._alf_qr_value()
        receipt_no = self.pos_reference or self.name
        return {
            # header
            'logo': self._alf_logo(mono_logo),
            'mono_logo': mono_logo,
            'company_name': config.alf_receipt_company_name or self.company_id.name,
            'company_name_ar': config.alf_receipt_company_name_ar or False,
            'subtitle': config.alf_receipt_subtitle or False,
            'branch_name': config.alf_receipt_branch_name or False,
            'address': config.receipt_address or False,
            'phone': config.phone or False,
            'email': config.email or False,
            'header': config.receipt_header or False,
            'footer': config.receipt_footer or False,
            # order info
            'pos_name': config.name,
            'customer_name': self.partner_id.name or False,
            'customer_address': self._alf_customer_address(),
            'date': format_datetime(self.env, self.date_order, tz=self._order_receipt_tz(), dt_format=ALF_DATETIME_FORMAT),
            'receipt_no': receipt_no,
            'order_name': self.name if self.name and self.name != '/' else False,
            'issued_by': self._alf_issued_by(),
            **self._alf_payments(),
            # totals
            'currency_name': self.currency_id.name,
            'subtotal': self._alf_money(line_totals['subtotal']),
            'discount': self._alf_money(-line_totals['discount']) if not is_zero(line_totals['discount']) else False,
            'tax': self._alf_money(tax) if show_tax else False,
            'rounding': self._alf_money(rounding) if not is_zero(rounding) else False,
            'total': self._alf_money(total),
            # footer
            'terms': config.alf_receipt_terms or False,
            'terms_ar': config.alf_receipt_terms_ar or False,
            'barcode': self._alf_barcode(receipt_no),
            'qr_code': self._order_receipt_generate_qr_code(qr_value) if qr_value else False,
            'thanks': config.alf_receipt_thanks or False,
            'thanks_ar': config.alf_receipt_thanks_ar or False,
        }
