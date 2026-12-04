import { patch } from "@web/core/utils/patch";
import { formatDateTime } from "@web/core/l10n/dates";
import { GeneratePrinterData } from "@point_of_sale/app/utils/printer/generate_printer_data";
import { code128DataUrl } from "@alfiafy_pos_receipt/app/utils/code128";

/**
 * Data of the Al Fiafy receipt rendered by the POS (printer, browser print,
 * reprints). JS copy of PosOrderReceipt._alf_receipt_data in
 * alfiafy_pos_receipt/receipt/pos_order_receipt.py: keep both in sync.
 */

// 27/11/2026 14:05:09 (Python: ALF_DATETIME_FORMAT)
const ALF_DATETIME_FORMAT = "dd/MM/yyyy HH:mm:ss";

/** 2 -> "2", 1.5 -> "1.5", 0.3333 -> "0.333" (Python: alf_number) */
export function alfNumber(value, digits = 3) {
    const factor = 10 ** digits;
    const text = (Math.round((value || 0) * factor) / factor)
        .toFixed(digits)
        .replace(/\.?0+$/, "");
    return text === "" || text === "-0" ? "0" : text;
}

patch(GeneratePrinterData.prototype, {
    generateReceiptData() {
        const data = super.generateReceiptData(...arguments);
        data.alf = this.config.alf_receipt_enabled ? this.alfReceiptData(data) : false;
        return data;
    },

    /** 1234.5 -> "1,234.50" (column header and totals carry the currency) */
    alfAmount(amount) {
        const currency = this.currency;
        const digits = currency.decimal_places ?? 2;
        let value = currency.round(amount || 0);
        if (currency.isZero(value)) {
            value = 0;
        }
        return value.toLocaleString("en-US", {
            minimumFractionDigits: digits,
            maximumFractionDigits: digits,
        });
    },

    alfMoney(amount) {
        return `${this.alfAmount(amount)} ${this.currency.name}`;
    },

    alfQrValue() {
        const config = this.config;
        if (config.alf_receipt_qr_mode === "custom") {
            return (config.alf_receipt_qr_url || "").trim() || false;
        }
        if (config.alf_receipt_qr_mode === "portal" && this.order.finalized) {
            return `${config._base_url}/pos/ticket?order_uuid=${this.order.uuid}`;
        }
        return false;
    },

    alfCustomerAddress() {
        const order = this.order;
        const partner = order.partner_id;
        if (!partner) {
            return false;
        }
        const address = [partner.street, partner.street2, partner.city, partner.country_id?.name]
            .map((part) => (part || "").trim())
            .filter(Boolean)
            .join(", ");
        const phone = (order.mobile || partner.phone || "").trim();
        return [address, phone].filter(Boolean).join(" · ") || false;
    },

    alfPayments() {
        const currency = this.currency;
        const payments = this.order.payment_ids.filter((payment) => !payment.is_change);
        const names = [
            ...new Set(payments.map((payment) => payment.payment_method_id?.name).filter(Boolean)),
        ];
        const change = this.order.amount_return || 0;
        const hasChange = !currency.isZero(change);
        return {
            payment_names: names.join(", ") || false,
            payment_lines:
                payments.length > 1 || hasChange
                    ? payments.map((payment) => ({
                          name: payment.payment_method_id?.name || "",
                          amount: this.alfMoney(payment.amount),
                      }))
                    : [],
            change: hasChange ? this.alfMoney(change) : false,
        };
    },

    /**
     * Add the `alf_*` keys to the line data; return the totals of the lines.
     * Price / Total columns are before discount, so that the Total column adds
     * up to the Sub Total and Sub Total - Discount = TOTAL. Global discount
     * lines (pos_discount) are not listed: they are part of the discount.
     * Non-combo product lines with identical product, UoM, name, unit price,
     * discount and note are combined into one receipt row across lots.
     */
    alfLines(receiptLines) {
        const discountProductId = this.config.discount_product_id?.id;
        const showLots = Boolean(this.config.alf_receipt_show_lots);
        let number = 0;
        let subtotal = 0;
        let netTotal = 0;
        let globalDiscount = 0;
        const groups = new Map();
        receiptLines.forEach((data, index) => {
            const line = this.order.lines[index];
            const isChild = Boolean(line.combo_parent_id);
            const isComboParent = Boolean(line.combo_line_ids?.length);
            const isGlobalDiscount =
                Boolean(discountProductId) && line.product_id?.id === discountProductId;
            const gross = isChild ? 0 : line.displayPriceNoDiscount;
            const net = isChild ? 0 : line.displayPrice;
            if (isGlobalDiscount) {
                globalDiscount += net;
            } else if (!isChild) {
                subtotal += gross;
                netTotal += net;
            }
            // Unit sold (pos_multi_uom_price) when it is not the unit of the product
            const productUom = line.product_id.uom_id;
            const uom = line.getUnit?.() || productUom;
            const alfName = line.getFullProductName();
            const alfNameAr = (line.product_id?.product_tmpl_id?.name_ar || "").trim() || false;
            const lots = [...new Set(data.lot_names || [])];

            if (!isChild && !isGlobalDiscount && !isComboParent) {
                const unitPrice = line.qty ? Math.round((gross / line.qty) * 1e6) / 1e6 : 0;
                const key = JSON.stringify([
                    line.product_id?.id || 0,
                    uom?.id || 0,
                    alfName || "",
                    alfNameAr || "",
                    unitPrice,
                    Math.round((line.discount || 0) * 100) / 100,
                    (data.customer_note || "").trim(),
                    line.qty >= 0 ? 1 : -1,
                ]);
                if (groups.has(key)) {
                    const group = groups.get(key);
                    group.qty += line.qty;
                    group.gross += gross;
                    for (const lot of lots) {
                        if (!group.lots.includes(lot)) {
                            group.lots.push(lot);
                        }
                    }
                    Object.assign(group.data, {
                        alf_qty: alfNumber(group.qty),
                        alf_price: group.qty ? this.alfAmount(group.gross / group.qty) : "",
                        alf_total: this.alfAmount(group.gross),
                        alf_lots: showLots ? [...group.lots] : [],
                    });
                    Object.assign(data, {
                        alf_skip: true,
                        alf_child: false,
                        alf_no: "",
                        alf_name: alfName,
                        alf_name_ar: false,
                        alf_qty: "",
                        alf_uom: false,
                        alf_discount: false,
                        alf_lots: [],
                        alf_price: "",
                        alf_total: "",
                    });
                    return;
                }
                number += 1;
                groups.set(key, {
                    data,
                    qty: line.qty,
                    gross,
                    lots,
                });
            } else if (!isChild && !isGlobalDiscount) {
                number += 1;
            }

            Object.assign(data, {
                alf_skip: isGlobalDiscount,
                alf_child: isChild,
                alf_no: isChild || isGlobalDiscount ? "" : number,
                alf_name: alfName,
                alf_name_ar: isGlobalDiscount ? false : alfNameAr,
                alf_qty: alfNumber(line.qty),
                alf_uom: uom && productUom && uom.id !== productUom.id ? uom.name : false,
                alf_discount: line.discount && !isChild ? alfNumber(line.discount, 2) : false,
                alf_lots: showLots && !isGlobalDiscount ? lots : [],
                alf_price: line.qty && !isChild ? this.alfAmount(gross / line.qty) : "",
                alf_total: isChild ? "" : this.alfAmount(gross),
            });
        });
        return {
            subtotal,
            // positive for a sale; global discount lines are negative
            discount: subtotal - netTotal - globalDiscount,
        };
    },

    alfReceiptData(receipt) {
        const config = this.config;
        const order = this.order;
        const currency = this.currency;
        const lineTotals = this.alfLines(receipt.lines);

        // Same sources as the standard receipt (generateTaxData)
        const taxDetails = order._constructPriceData().taxDetails;
        const total = taxDetails.total_amount;
        const tax = taxDetails.tax_amount;
        const rounding = order.appliedRounding || 0;
        const showTax = config.iface_tax_included !== "total" && !currency.isZero(tax);

        const qrValue = this.alfQrValue();
        const receiptNo = order.pos_reference || order.name;
        return {
            // header
            logo: config.receiptLogoUrl,
            mono_logo: Boolean(config.alf_receipt_mono_logo),
            company_name: config.alf_receipt_company_name || this.company.name,
            company_name_ar: config.alf_receipt_company_name_ar || false,
            subtitle: config.alf_receipt_subtitle || false,
            branch_name: config.alf_receipt_branch_name || false,
            address: config.receipt_address || false,
            phone: config.phone || false,
            email: config.email || false,
            header: config.receipt_header || false,
            footer: config.receipt_footer || false,
            // order info
            pos_name: config.name,
            customer_name: order.partner_id?.name || false,
            customer_address: this.alfCustomerAddress(),
            date: formatDateTime(order.date_order, { format: ALF_DATETIME_FORMAT }),
            receipt_no: receiptNo,
            order_name: order.name && order.name !== "/" ? order.name : false,
            // Full name: pos_hr prints only the first word ("Dr." for "Dr. Asmaa").
            issued_by: order.employee_id?.name || order.user_id?.name || false,
            ...this.alfPayments(),
            // totals
            currency_name: currency.name,
            subtotal: this.alfMoney(lineTotals.subtotal),
            discount: currency.isZero(lineTotals.discount)
                ? false
                : this.alfMoney(-lineTotals.discount),
            tax: showTax ? this.alfMoney(tax) : false,
            rounding: currency.isZero(rounding) ? false : this.alfMoney(rounding),
            total: this.alfMoney(total),
            // footer
            terms: config.alf_receipt_terms || false,
            terms_ar: config.alf_receipt_terms_ar || false,
            barcode: code128DataUrl(receiptNo),
            qr_code: qrValue ? this.generateQrCode(qrValue) : false,
            thanks: config.alf_receipt_thanks || false,
            thanks_ar: config.alf_receipt_thanks_ar || false,
        };
    },
});
