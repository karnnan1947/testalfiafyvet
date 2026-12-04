# -*- coding: utf-8 -*-
"""Server side of the Al Fiafy receipt (data and HTML sent by WhatsApp / e-mail).
The POS builds the same data in JS (generate_printer_data.js)."""
import base64
import io

from PIL import Image

from odoo.tests import tagged

from odoo.addons.point_of_sale.tests.common import TestPoSCommon


@tagged('post_install', '-at_install', 'alfiafy', 'alfiafy_pos_receipt')
class TestAlfiafyPosReceipt(TestPoSCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cost_group = cls.env.ref('restricted_cost_access.group_manager_cost', raise_if_not_found=False)
        if cost_group:
            cls.env.user.group_ids |= cost_group
        categ = cls.env['product.category'].create({'name': 'Vet medicines (receipt test)'})
        cls.ivermectin = cls.create_product('Ivermectin 1% (receipt test)', categ, 45.0)
        cls.oxy = cls.create_product('Oxytetracycline LA (receipt test)', categ, 55.0)
        cls.customer = cls.env['res.partner'].create({
            'name': 'Al Khor Stables (receipt test)',
            'phone': '+974 5555 0001',
            'street': 'Building 12, Street 340',
            'city': 'Al Khor',
            'country_id': cls.env.ref('base.qa').id,
        })

    def setUp(self):
        super().setUp()
        self.config = self.basic_config

    def _order(self, lines=None, **kwargs):
        self.open_new_session()
        result = self.env['pos.order'].sync_from_ui([self.create_ui_order_data(lines or [
            {'product': self.ivermectin, 'quantity': 2, 'discount': 10.0},
            {'product': self.oxy, 'quantity': 1},
        ], customer=self.customer, **kwargs)])
        return self.env['pos.order'].browse(result['pos.order'][0]['id'])

    def _money(self, order, text):
        return f"{text} {order.currency_id.name}"

    def _png(self, data_uri):
        """The image of a data URI, which must be a real (single-encoded) PNG."""
        prefix = 'data:image/png;base64,'
        self.assertTrue(data_uri and data_uri.startswith(prefix), data_uri and data_uri[:40])
        image = Image.open(io.BytesIO(base64.b64decode(data_uri[len(prefix):])))
        self.assertEqual(image.format, 'PNG')
        return image

    def test_01_defaults_and_pos_template(self):
        self.assertTrue(self.config.alf_receipt_enabled)
        self.assertEqual(self.config.alf_receipt_company_name, "AL FIAFY FOR VETERINARY CARE")
        self.assertEqual(self.config.alf_receipt_company_name_ar, "الفيافي للرعاية البيطرية")
        self.assertIn("Refrigerated items cannot be returned", self.config.alf_receipt_terms)
        self.assertIn("المبرّدة", self.config.alf_receipt_terms_ar)
        self.assertEqual(self.config.alf_receipt_qr_mode, 'custom')
        # the POS renders the receipt itself: the t-called template must be sent to it
        self.assertIn('alfiafy_pos_receipt.alf_order_receipt', self.env['ir.ui.view']._get_xml_ids_to_load())
        templates = {
            record['key']: record.get('_template')
            for record in self.env['ir.ui.view']._load_pos_data_read(self.env['ir.ui.view'], self.config)
        }
        self.assertIn('alfiafy_pos_receipt.alf_order_receipt', templates['point_of_sale.pos_order_receipt'])
        self.assertIn('TERMS &amp; CONDITIONS', templates['alfiafy_pos_receipt.alf_order_receipt'])

    def test_02_receipt_data(self):
        self.config.alf_receipt_branch_name = 'Al Khor Branch'
        order = self._order()
        if 'employee_id' in order._fields:
            order.employee_id = self.env['hr.employee'].sudo().create({'name': 'Dr. Asmaa Al Kuwari'})
        else:
            order.user_id.name = 'Dr. Asmaa Al Kuwari'

        data = order.order_receipt_generate_data()
        alf = data['alf']
        # header / order info
        self.assertEqual(alf['branch_name'], 'Al Khor Branch')
        self.assertEqual(alf['pos_name'], self.config.name)
        self.assertEqual(alf['customer_name'], self.customer.name)
        self.assertIn('Building 12, Street 340, Al Khor, Qatar', alf['customer_address'])
        self.assertIn('5555', alf['customer_address'])
        self.assertRegex(alf['date'], r'^\d{2}/\d{2}/\d{4} \d{2}:\d{2}:\d{2}$')
        self.assertEqual(alf['receipt_no'], order.pos_reference)
        self.assertEqual(alf['payment_names'], order.payment_ids.payment_method_id.name)
        self.assertEqual(alf['issued_by'], 'Dr. Asmaa Al Kuwari', "full name, not only 'Dr.'")
        # lines: price / total before discount, numbered
        ivermectin, oxy = data['lines']
        self.assertEqual([ivermectin['alf_no'], oxy['alf_no']], [1, 2])
        self.assertEqual(ivermectin['alf_qty'], '2')
        self.assertEqual(ivermectin['alf_price'], '45.00')
        self.assertEqual(ivermectin['alf_total'], '90.00')
        self.assertEqual(ivermectin['alf_discount'], '10')
        self.assertFalse(oxy['alf_discount'])
        self.assertFalse(ivermectin['alf_uom'])
        # totals: 145 - 9 = 136
        self.assertEqual(alf['subtotal'], self._money(order, '145.00'))
        self.assertEqual(alf['discount'], self._money(order, '-9.00'))
        self.assertEqual(alf['total'], self._money(order, '136.00'))
        self.assertFalse(alf['tax'])
        self.assertFalse(alf['change'])
        self.assertFalse(alf['payment_lines'], "a single payment without change is shown in the info only")
        # barcode of the receipt number; no QR code without link
        barcode = self._png(alf['barcode'])
        self.assertEqual(barcode.size, (600, 120))
        self.assertFalse(alf['qr_code'])

    def test_03_qr_code(self):
        order = self._order()
        self.config.alf_receipt_qr_url = 'https://www.alfiafyvet.com'
        self._png(order.order_receipt_generate_data()['alf']['qr_code'])
        self.config.alf_receipt_qr_mode = 'portal'
        self.assertEqual(order._alf_qr_value(), f"{order.get_base_url()}/pos/ticket?order_uuid={order.uuid}")
        self.config.alf_receipt_qr_mode = 'none'
        self.assertFalse(order.order_receipt_generate_data()['alf']['qr_code'])

    def test_04_html(self):
        self.config.alf_receipt_branch_name = 'Al Khor Branch'
        order = self._order()
        html = str(order.order_receipt_generate_html())
        for text in ("AL FIAFY FOR VETERINARY CARE", "الفيافي للرعاية البيطرية", "Al Khor Branch",
                     "Customer / ", "Issued By /", "Ivermectin 1% (receipt test)", "Sub Total / ",
                     "TOTAL / ", "الشروط والأحكام", "THANK YOU FOR YOUR BUSINESS", order.pos_reference):
            self.assertIn(text, html)
        self.assertNotIn("Powered by", html, "the standard receipt is hidden")

        gift = str(order.order_receipt_generate_html(basic_receipt=True))
        self.assertIn("Ivermectin 1% (receipt test)", gift)
        self.assertNotIn("Sub Total / ", gift, "no prices on a gift receipt")

        self.config.alf_receipt_enabled = False
        self.assertFalse(order.order_receipt_generate_data()['alf'])
        html = str(order.order_receipt_generate_html())
        self.assertIn("Powered by", html, "standard receipt when the register does not use the Al Fiafy one")
        self.assertNotIn("alf-r", html)

    def test_05_change_and_split_payment(self):
        cash, bank = self.cash_pm1, self.bank_pm1
        order = self._order([{'product': self.oxy, 'quantity': 1}], payments=[(bank, 20.0), (cash, 35.0)])
        alf = order.order_receipt_generate_data()['alf']
        self.assertEqual(alf['payment_names'], f"{bank.name}, {cash.name}")
        self.assertEqual([line['amount'] for line in alf['payment_lines']],
                         [self._money(order, '20.00'), self._money(order, '35.00')])

    def test_06_logo_in_black(self):
        buffer = io.BytesIO()
        Image.new('RGBA', (4, 2), (0, 128, 0, 255)).save(buffer, format='PNG')
        self.config.write({
            'use_custom_receipt_info': True,
            # binary fields take base64 strings (or BinaryValue), not bytes
            'custom_logo': base64.b64encode(buffer.getvalue()).decode('ascii'),
        })
        order = self._order()
        colour = self._png(order.order_receipt_generate_data()['alf']['logo'])
        self.assertEqual(colour.convert('RGBA').getpixel((1, 1)), (0, 128, 0, 255))
        self.config.alf_receipt_mono_logo = True
        black = self._png(order.order_receipt_generate_data()['alf']['logo'])
        self.assertEqual(black.convert('RGBA').getpixel((1, 1)), (0, 0, 0, 255))

    def test_07_unit_sold(self):
        if self.env['pos.order.line']._fields['product_uom_id'].related:
            self.skipTest("the unit sold is the unit of the product without pos_multi_uom_price")
        unit = self.env.ref('uom.product_uom_unit')
        box = self.env['uom.uom'].create({'name': 'Box of 10 (receipt test)', 'relative_factor': 10, 'relative_uom_id': unit.id})
        order = self._order([{'product': self.oxy, 'quantity': 1, 'product_uom_id': box.id}])
        self.assertEqual(order.order_receipt_generate_data()['lines'][0]['alf_uom'], 'Box of 10 (receipt test)')

    def test_08_combine_same_product_lines_across_lots(self):
        tracked_product = self.create_product(
            'Kepromec Inj 100ml (lot test)', self.ivermectin.categ_id, 45.0
        )
        tracked_product.tracking = 'lot'
        order = self._order([
            {'product': tracked_product, 'quantity': 1, 'pack_lot_ids': [(0, 0, {'lot_name': '373171'})]},
            {'product': tracked_product, 'quantity': 1, 'pack_lot_ids': [(0, 0, {'lot_name': '373171'})]},
            {'product': tracked_product, 'quantity': 1, 'pack_lot_ids': [(0, 0, {'lot_name': '999999'})]},
            {'product': tracked_product, 'quantity': 1, 'discount': 10.0, 'pack_lot_ids': [(0, 0, {'lot_name': '373171'})]},
            {'product': self.oxy, 'quantity': 2},
        ])
        data = order.order_receipt_generate_data()
        visible = [line for line in data['lines'] if not line['alf_skip']]
        skipped = [line for line in data['lines'] if line['alf_skip']]
        self.assertEqual(len(visible), 3)
        self.assertEqual(len(skipped), 2)
        self.assertEqual([line['alf_no'] for line in visible], [1, 2, 3])

        combined_iver, disc_iver, oxy = visible
        self.assertEqual(combined_iver['alf_qty'], '3')
        self.assertEqual(combined_iver['alf_price'], '45.00')
        self.assertEqual(combined_iver['alf_total'], '135.00')
        self.assertEqual(combined_iver['alf_lots'], ['Lot 373171', 'Lot 999999'])
        self.assertEqual(disc_iver['alf_qty'], '1')
        self.assertEqual(disc_iver['alf_discount'], '10')
        self.assertEqual(oxy['alf_qty'], '2')

        # 135 + 45 + 110 = 290 subtotal; 4.50 discount -> 285.50 total
        self.assertEqual(data['alf']['subtotal'], self._money(order, '290.00'))
        self.assertEqual(data['alf']['discount'], self._money(order, '-4.50'))
        self.assertEqual(data['alf']['total'], self._money(order, '285.50'))

        # Hiding lots removes them from the receipt output while keeping lines combined
        self.config.alf_receipt_show_lots = False
        hidden_data = order.order_receipt_generate_data()
        hidden_visible = [line for line in hidden_data['lines'] if not line['alf_skip']]
        self.assertEqual(len(hidden_visible), 3)
        self.assertEqual(hidden_visible[0]['alf_lots'], [])
        html = str(order.order_receipt_generate_html())
        self.assertNotIn('Lot 373171', html)
        self.assertNotIn('Lot 999999', html)

    def test_09_product_arabic_name_on_receipt(self):
        self.assertIn(
            'name_ar',
            self.env['product.template']._load_pos_data_fields(self.config),
        )
        self.ivermectin.product_tmpl_id.name_ar = 'إيفرمكتين 1%'
        self.oxy.product_tmpl_id.name_ar = '   '

        order = self._order()
        data = order.order_receipt_generate_data()
        iver_line, oxy_line = data['lines']
        self.assertEqual(iver_line['alf_name_ar'], 'إيفرمكتين 1%')
        self.assertFalse(oxy_line['alf_name_ar'])

        html = str(order.order_receipt_generate_html())
        self.assertIn('إيفرمكتين 1%', html)
        self.assertEqual(html.count('class="alf-item-ar"'), 1)
