/** @odoo-module */

import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { activityKanbanView } from "@dobtor_mail_activity/views/activity_kanban/activity_kanban_view";
import { activityListView } from "@dobtor_mail_activity/views/activity_list/activity_list_view";

/** 每週待辦：沿用既有看板與清單，只把「新增」改開地政的交辦視窗。 */
function withLandCreate(Controller) {
    return class extends Controller {
        setup() {
            super.setup();
            this.landOrm = useService("orm");
        }

        async createRecord() {
            const action = await this.landOrm.call("mail.activity", "action_land_new_todo", [], {
                context: this.props.context,
            });
            return this.actionService.doAction(action, { onClose: () => this.model.root.load() });
        }
    };
}

registry.category("views").add("land_activity_kanban", {
    ...activityKanbanView,
    Controller: withLandCreate(activityKanbanView.Controller),
});
registry.category("views").add("land_activity_list", {
    ...activityListView,
    Controller: withLandCreate(activityListView.Controller),
});
