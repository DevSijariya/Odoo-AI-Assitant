/** @odoo-module **/

import { Component, onWillStart } from "@odoo/owl";
import { router } from "@web/core/browser/router";
import { registry } from "@web/core/registry";
import { user } from "@web/core/user";
import { useService } from "@web/core/utils/hooks";

/** Top bar button: opens KIVI with the record currently on screen. */
export class KiviSystray extends Component {
    static template = "ai_assistant.Systray";
    static props = {};

    setup() {
        this.action = useService("action");
        this.orm = useService("orm");
        onWillStart(async () => {
            this.allowed = await user.hasGroup("ai_assistant.group_ai_user");
        });
    }

    async open() {
        const controller = this.action.currentController;
        const model = controller?.action?.res_model;
        const isForm = controller?.view?.type === "form";
        const id = isForm && (router.current.resId || controller.props.resId);
        let record = null;
        if (model && typeof id === "number") {
            const [data] = await this.orm.read(model, [id], ["display_name"]);
            record = { model, id, name: data.display_name };
        }
        await this.action.doAction({
            type: "ir.actions.client",
            tag: "ai_assistant.chat",
            params: { record },
        });
    }
}

registry.category("systray").add("ai_assistant.systray", { Component: KiviSystray }, { sequence: 30 });
