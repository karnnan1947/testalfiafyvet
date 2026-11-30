# Al Fiafy Invoice Layout (A4)

Bilingual (English / Arabic) A4 invoice in the Al Fiafy for Veterinary Care receipt style.

## Install (Odoo.sh or own server, Odoo 16 / 17 / 18)
1. Copy the `alfiafy_invoice_report` folder into your custom addons folder
   (on Odoo.sh: push it to your repository branch).
2. Restart Odoo, turn on Developer Mode, Apps > Update Apps List.
3. Search "Al Fiafy Invoice Layout" and click Activate / Install.

## Use
Accounting (or Invoicing) > Customers > Invoices > open an invoice > Print > **Al Fiafy Invoice (A4)**.

## Settings it reads
- Logo, company name, address, phone, email, website, tax/CR number: Settings > Companies.
- Arabic name and the line under the name: top of `report/invoice_template.xml`
  (`company_name_ar`, `company_sub`).
- Terms & conditions text: `report/invoice_template.xml`, "terms & conditions" block.
