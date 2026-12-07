import { PosAccessRightPlugin } from "@point_of_sale/app/plugins/access_right_plugin";
import "@pos_hr/app/plugins/access_right_plugin";
import { patch } from "@web/core/utils/patch";

patch(PosAccessRightPlugin.prototype, {
    /**
     * Discounts are percentage only (BRD 1.1 #3): typing a lower price with the
     * keypad Price key would be a fixed-amount discount that bypasses the
     * cashier limit. While `restrict_price_control` or
     * `require_manager_discount_pin` is enabled, disable (`true`) the Price key
     * for non-manager cashiers.
     */
    get disablePriceButton() {
        return (
            super.disablePriceButton ||
            Boolean(
                (this.config.restrict_price_control || this.config.require_manager_discount_pin) &&
                    this.loggedCashier?._role !== "manager"
            )
        );
    },
});
