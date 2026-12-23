/** @odoo-module **/

import { Component, markup, onMounted, onWillUnmount, useExternalListener, useRef, useState } from "@odoo/owl";
import { user } from "@web/core/user";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

// Look of each tool operation (icon, colour tone, label)
const OPERATIONS = {
    search: { icon: "fa-search", tone: "green", label: "Search" },
    aggregate: { icon: "fa-bar-chart", tone: "blue", label: "Totals" },
    delete: { icon: "fa-trash", tone: "amber", label: "Delete" },
    action: { icon: "fa-play", tone: "violet", label: "Action" },
    activity: { icon: "fa-clock-o", tone: "green", label: "Activity" },
    create: { icon: "fa-bolt", tone: "violet", label: "Create" },
    update: { icon: "fa-pencil", tone: "amber", label: "Update" },
};

// Hand-written starters for common models; other models get a generic one.
const STARTERS = {
    "res.partner": {
        search: ["Find customers in India", "Find customers in India"],
        create: ["Create a contact", "Create a contact named "],
        update: ["Update a contact", "Update the contact "],
    },
    "sale.order": {
        search: ["Check the last sales order", "What is the number and status of the last sale order?"],
        create: ["Create a sales order", "Create a sales order for "],
        update: ["Update a sales order", "Update the sales order "],
    },
};
for (const model of ["product.template", "product.product"]) {
    STARTERS[model] = {
        search: ["Look up a product", "Find the product "],
        create: ["Create a product", "Create a product named "],
        update: ["Update a product", "Update the product "],
    };
}

const GENERAL_SUGGESTIONS = [
    { title: "What can you do?", text: "What can you help me with in Odoo?", icon: "fa-question-circle-o", tone: "blue" },
    { title: "Explain an Odoo feature", text: "Explain how a quotation becomes a sales order in Odoo", icon: "fa-lightbulb-o", tone: "blue" },
];

export class AIAssistantChat extends Component {
    static template = "ai_assistant.Chat";

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.action = useService("action");
        this.user = user;
        this.messagesRef = useRef("messages");
        this.composerRef = useRef("composer");
        useExternalListener(document, "pointerdown", (event) => {
            if (!event.target.closest?.(".o_kivi_recent_entry")) {
                this.state.chatMenuId = false;
            }
        });
        this.contextChips = [
            { key: "company", label: "Current Company" },
            { key: "user", label: "Current User" },
            { key: "database", label: "Active Database" },
        ];
        this.state = useState({
            view: "chat", // chat | history | prompts
            providers: [],
            providerId: false,
            conversations: [],
            chatMenuId: false,
            chatMenuDirection: "down",
            conversationId: false,
            messages: [],
            queue: [],
            draft: "",
            thinking: false,
            loading: true,
            sending: false,
            fullscreen: false,
            isManager: false,
            tools: [],
            showAllTools: false,
            context: { company: false, user: false, database: false },
            pending: [],
            confirming: false,
            // set when opened from a record through the top bar button
            record: this.props.action?.params?.record || null,
            prompts: [],
            newPromptName: "",
            newPromptText: "",
        });
        onMounted(() => {
            document.body.classList.add("o_kivi_active");
            this.init();
        });
        onWillUnmount(() => document.body.classList.remove("o_kivi_active"));
    }

    // ------------------------------------------------------------------
    // Loading
    // ------------------------------------------------------------------
    async init() {
        try {
            const providers = await this.orm.searchRead(
                "ai.provider",
                [["active", "=", true]],
                ["name", "provider_type", "model_name", "is_default"],
                { order: "sequence, id" }
            );
            this.state.providers = providers;
            const savedProviderId = await this.orm.call("ai.assistant", "get_chat_provider", []);
            const preferred =
                providers.find((p) => p.id === savedProviderId) ||
                providers.find((p) => p.is_default) ||
                providers[0];
            this.state.providerId = preferred ? preferred.id : false;
            const context = await this.orm.call("ai.assistant", "get_chat_context", []);
            this.state.isManager = context.is_manager;
            this.state.tools = context.tools || [];
            this.state.conversations = await this.orm.call("ai.assistant", "list_chat_history", []);
        } catch (error) {
            this.notification.add(this.getErrorMessage(error), { type: "danger" });
        } finally {
            this.state.loading = false;
        }
    }

    // ------------------------------------------------------------------
    // Derived values
    // ------------------------------------------------------------------
    get selectedProvider() {
        return this.state.providers.find((p) => p.id === this.state.providerId);
    }

    get canSend() {
        return !!this.state.providerId && !!this.state.draft.trim();
    }

    get userInitial() {
        return (this.user.name || "?").trim().charAt(0).toUpperCase();
    }

    get nowLabel() {
        return this.timeLabel(new Date());
    }

    get status() {
        if (this.state.loading) {
            return { tone: "idle", label: "Loading" };
        }
        if (!this.state.providerId) {
            return { tone: "idle", label: "No model" };
        }
        if (this.state.sending) {
            return { tone: "busy", label: "Working" };
        }
        return { tone: "ok", label: "Ready" };
    }

    get visibleTools() {
        return this.state.showAllTools ? this.state.tools : this.state.tools.slice(0, 5);
    }

    get suggestions() {
        const seen = new Set();
        const cards = [];
        for (const tool of this.state.tools) {
            const starter = this.starterFor(tool);
            if (seen.has(starter.title)) {
                continue;
            }
            seen.add(starter.title);
            const meta = this.opMeta(tool.operation);
            cards.push({ title: starter.title, text: starter.text, icon: meta.icon, tone: meta.tone });
        }
        return [...cards.slice(0, 4), ...GENERAL_SUGGESTIONS].slice(0, 6);
    }

    // ------------------------------------------------------------------
    // Small helpers (used by the template)
    // ------------------------------------------------------------------
    opMeta(operation) {
        return OPERATIONS[operation] || { icon: "fa-magic", tone: "blue", label: "Action" };
    }

    humanize(name) {
        return (name || "")
            .replace(/[_-]+/g, " ")
            .replace(/\b\w/g, (c) => c.toUpperCase());
    }

    starterFor(tool) {
        const curated = STARTERS[tool.model]?.[tool.operation];
        if (curated) {
            return { title: curated[0], text: curated[1] };
        }
        const label = tool.model_label || tool.model;
        const verbs = {
            search: "Look up", aggregate: "Totals for", create: "Create a new", update: "Update a",
            delete: "Delete a", action: "Run an action on", activity: "Schedule an activity on",
        };
        const title = `${verbs[tool.operation] || "Use"} ${label}`;
        return { title, text: tool.operation === "search" ? title : `${title} ` };
    }

    formatContent(text) {
        const escaped = String(text || "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;");
        return markup(escaped.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>"));
    }

    timeLabel(date) {
        return date.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
    }

    parseServerDate(value) {
        return value ? new Date(String(value).replace(" ", "T") + "Z") : null;
    }

    formatTime(value) {
        const date = this.parseServerDate(value);
        return date ? this.timeLabel(date) : "";
    }

    formatDate(value) {
        const date = this.parseServerDate(value);
        return date
            ? `${date.toLocaleDateString([], { day: "numeric", month: "short" })}, ${this.timeLabel(date)}`
            : "";
    }

    getErrorMessage(error) {
        const data = error?.data || {};
        const detail = data.arguments?.[0] || data.message;
        if (detail && detail !== "Odoo Server Error") {
            return detail;
        }
        return error?.message || "Unknown server error.";
    }

    // ------------------------------------------------------------------
    // Navigation
    // ------------------------------------------------------------------
    async setView(view) {
        this.state.view = view;
        try {
            if (view === "history") {
                this.state.conversations = await this.orm.call("ai.assistant", "list_chat_history", []);
            } else if (view === "prompts") {
                await this.loadPrompts();
            } else {
                this.scrollToBottom();
            }
        } catch (error) {
            this.notification.add(this.getErrorMessage(error), { type: "danger" });
        }
    }

    toggleFullscreen() {
        this.state.fullscreen = !this.state.fullscreen;
    }

    openSettings() {
        this.action.doAction("ai_assistant.action_ai_provider");
    }

    openTools() {
        this.action.doAction("ai_assistant.action_ai_tool");
    }

    goToApps() {
        window.location.assign("/web");
    }

    newChat() {
        if (this.state.sending) {
            return;
        }
        this.state.chatMenuId = false;
        this.state.messages = [];
        this.state.pending = [];
        this.state.conversationId = false;
        this.setView("chat");
    }

    async openFromHistory(conversationId) {
        this.state.chatMenuId = false;
        await this.openConversation(conversationId);
        this.state.view = "chat";
        this.scrollToBottom();
    }

    toggleChatMenu(conversationId, event) {
        if (this.state.chatMenuId === conversationId) {
            this.state.chatMenuId = false;
            return;
        }
        const row = event.currentTarget.closest(".o_kivi_recent_entry");
        const list = row?.closest(".o_kivi_recent_list");
        const spaceBelow = list && row ? list.getBoundingClientRect().bottom - row.getBoundingClientRect().bottom : 0;
        this.state.chatMenuDirection = spaceBelow >= 84 ? "down" : "up";
        this.state.chatMenuId = conversationId;
    }

    async toggleChatPin(conversationId) {
        try {
            await this.orm.call("ai.assistant", "toggle_chat_pin", [conversationId]);
            this.state.conversations = await this.orm.call("ai.assistant", "list_chat_history", []);
            this.state.chatMenuId = false;
        } catch (error) {
            this.notification.add(this.getErrorMessage(error), { type: "danger" });
        }
    }

    async deleteChat(conversationId) {
        try {
            await this.orm.call("ai.assistant", "delete_chat", [conversationId]);
            this.state.conversations = await this.orm.call("ai.assistant", "list_chat_history", []);
            if (this.state.conversationId === conversationId) {
                this.state.conversationId = false;
                this.state.messages = [];
                this.state.pending = [];
            }
            this.state.chatMenuId = false;
        } catch (error) {
            this.notification.add(this.getErrorMessage(error), { type: "danger" });
        }
    }

    async openConversation(conversationId) {
        try {
            const chat = await this.orm.call("ai.assistant", "open_chat", [conversationId]);
            this.state.conversationId = chat.id;
            this.state.messages = (chat.messages || []).map((m) => ({
                role: m.role,
                content: m.content,
                time: this.formatTime(m.create_date),
                records: m.records,
            }));
            this.state.pending = chat.pending || [];
            if (chat.provider_id && this.state.providers.some((p) => p.id === chat.provider_id)) {
                this.state.providerId = chat.provider_id;
                await this.orm.call("ai.assistant", "set_chat_provider", [chat.provider_id]);
            }
        } catch (error) {
            this.notification.add(this.getErrorMessage(error), { type: "danger" });
        }
    }

    async onProviderChange(event) {
        const providerId = Number(event.target.value) || false;
        this.state.providerId = providerId;
        if (providerId) {
            try {
                await this.orm.call("ai.assistant", "set_chat_provider", [providerId]);
            } catch (error) {
                this.notification.add(this.getErrorMessage(error), { type: "danger" });
            }
        }
    }

    toggleContext(key) {
        this.state.context[key] = !this.state.context[key];
    }

    // ------------------------------------------------------------------
    // Composer
    // ------------------------------------------------------------------
    resizeComposer() {
        const el = this.composerRef.el;
        if (el) {
            el.style.height = "auto";
            el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
        }
    }

    focusComposer() {
        requestAnimationFrame(() => {
            const el = this.composerRef.el;
            if (el) {
                this.resizeComposer();
                el.focus();
                el.setSelectionRange(el.value.length, el.value.length);
            }
        });
    }

    useText(text) {
        this.state.draft = text;
        this.focusComposer();
    }

    onInput(event) {
        this.state.draft = event.target.value;
        this.resizeComposer();
    }

    onKeydown(event) {
        if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
            event.preventDefault();
            this.send();
        }
    }

    async send() {
        if (!this.canSend) {
            return;
        }
        const prompt = this.state.draft.trim();
        this.state.draft = "";
        requestAnimationFrame(() => this.resizeComposer());
        if (this.state.sending) {
            this.state.queue.push(prompt);
            return;
        }
        this.state.sending = true;
        await this.runPrompt(prompt);
    }

    async runPrompt(prompt) {
        this.state.messages.push({ role: "user", content: prompt, time: this.timeLabel(new Date()) });
        const replyMessage = {
            role: "assistant",
            content: `Sending to ${this.selectedProvider?.name || "the model"}`,
            status: true,
        };
        this.state.messages.push(replyMessage);
        this.scrollToBottom();
        const statusTimer = setTimeout(() => {
            replyMessage.content = this.state.thinking
                ? "Waiting for the model's response (thinking enabled)"
                : "Waiting for the model's response";
            this.scrollToBottom();
        }, 1200);
        try {
            const contextFlags = Object.keys(this.state.context).filter((key) => this.state.context[key]);
            const answer = await this.orm.call("ai.assistant", "ask", [
                prompt,
                this.state.providerId,
                this.state.conversationId,
                null,
                5,
                this.state.thinking,
                contextFlags,
                this.state.record,
            ]);
            clearTimeout(statusTimer);
            this.state.conversationId = answer.conversation_id;
            replyMessage.timings = answer.timings || [];
            replyMessage.content = answer.answer;
            replyMessage.status = false;
            replyMessage.records = answer.records;
            this.state.pending = answer.pending;
            replyMessage.time = this.timeLabel(new Date());
            this.state.conversations = await this.orm.call("ai.assistant", "list_chat_history", []);
        } catch (error) {
            const detail = this.getErrorMessage(error);
            this.notification.add(detail, { type: "danger" });
            replyMessage.status = false;
            replyMessage.typing = false;
            replyMessage.content = `Sorry, I couldn't complete that request. ${detail}`;
            replyMessage.error = true;
        } finally {
            clearTimeout(statusTimer);
            this.scrollToBottom();
        }
        const nextPrompt = this.state.queue.shift();
        if (nextPrompt) {
            await this.runPrompt(nextPrompt);
        } else {
            this.state.sending = false;
        }
    }

    openRecord(record) {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: record.model,
            res_id: record.id,
            views: [[false, "form"]],
            target: "new",
        });
    }

    async resolveAction(actionId, method) {
        if (this.state.confirming || this.state.sending) {
            return;
        }
        this.state.confirming = true;
        const conversationId = this.state.conversationId;
        try {
            const result = await this.orm.call("ai.assistant", method, [actionId]);
            if (conversationId === this.state.conversationId) {
                this.state.pending = this.state.pending.filter((p) => p.id !== actionId);
                this.state.messages.push({
                    role: "assistant",
                    content: result.message,
                    records: result.records,
                    error: result.state === "failed",
                    time: this.timeLabel(new Date()),
                });
                this.scrollToBottom();
            }
        } catch (error) {
            this.notification.add(this.getErrorMessage(error), { type: "danger" });
        } finally {
            this.state.confirming = false;
        }
    }

    scrollToBottom() {
        requestAnimationFrame(() => {
            if (this.messagesRef.el) {
                this.messagesRef.el.scrollTop = this.messagesRef.el.scrollHeight;
            }
        });
    }

    // ------------------------------------------------------------------
    // Saved prompts
    // ------------------------------------------------------------------
    async loadPrompts() {
        this.state.prompts = await this.orm.searchRead(
            "ai.saved.prompt", [], ["name", "prompt"], { order: "id desc" }
        );
    }

    async createPrompt(name, text) {
        const prompt = text.trim();
        await this.orm.create("ai.saved.prompt", [
            { name: (name || "").trim() || prompt.slice(0, 48), prompt },
        ]);
        await this.loadPrompts();
    }

    async addPrompt() {
        try {
            await this.createPrompt(this.state.newPromptName, this.state.newPromptText);
            this.state.newPromptName = "";
            this.state.newPromptText = "";
        } catch (error) {
            this.notification.add(this.getErrorMessage(error), { type: "danger" });
        }
    }

    async saveDraft() {
        if (!this.state.draft.trim()) {
            return;
        }
        try {
            await this.createPrompt("", this.state.draft);
            this.notification.add("Prompt saved.", { type: "success" });
        } catch (error) {
            this.notification.add(this.getErrorMessage(error), { type: "danger" });
        }
    }

    async deletePrompt(promptId) {
        try {
            await this.orm.unlink("ai.saved.prompt", [promptId]);
            await this.loadPrompts();
        } catch (error) {
            this.notification.add(this.getErrorMessage(error), { type: "danger" });
        }
    }

    usePrompt(saved) {
        this.state.draft = saved.prompt;
        this.setView("chat");
        this.focusComposer();
    }
}

registry.category("actions").add("ai_assistant.chat", AIAssistantChat);
