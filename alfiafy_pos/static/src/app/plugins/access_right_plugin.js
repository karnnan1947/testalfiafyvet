import { PosAccessRightPlugin } from "@point_of_sale/app/plugins/access_right_plugin";
import "@pos_hr/app/plugins/access_right_plugin";
import { patch } from "@web/core/utils/patch";

patch(PosAccessRightPlugin.prototype, {
    /**
     * Discounts are percentage only (BRD 1.1 #3): typing a lower price with the
     * keypad Price key would be a fixed-amount discount that bypasses the
     * cashier limit. Core `pos_hr` overrides `disablePriceButton` without
     * calling `super` or checking `restrict_price_control`, so we import
     * `@pos_hr/app/plugins/access_right_plugin` first to ensure this patch runs
     * after `pos_hr` and enforces both `restrict_price_control` and
     * `require_manager_discount_pin` for non-manager cashiers.
     *
     * (Core naming: a truthy value means the Price key is ENABLED.)
     */
    get disablePriceButton() {
        const enabled = super.disablePriceButton;
        if (
            enabled &&
            (this.config.restrict_price_control || this.config.require_manager_discount_pin) &&
            this.loggedCashier?._role !== "manager"
        ) {
            return false;
        }
        return enabled;
    },
});
