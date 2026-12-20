/** @odoo-module **/

import { Component, onMounted, useRef, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

export class AIAssistantChat extends Component {
    static template = "ai_assistant.Chat";

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.messagesRef = useRef("messages");
        this.state = useState({
            providers: [],
            providerId: false,
            conversations: [],
            conversationId: false,
            messages: [],
            queue: [],
            draft: "",
            loading: true,
            sending: false,
        });
        onMounted(() => this.loadProviders());
    }

    async loadProviders() {
        try {
            const providers = await this.orm.searchRead(
                "ai.provider",
                [["active", "=", true]],
                ["name", "provider_type", "model_name", "is_default"],
                { order: "sequence, id" }
            );
            this.state.providers = providers;
            const savedProviderId = await this.orm.call("ai.assistant", "get_chat_provider", []);
            const preferred = providers.find((provider) => provider.id === savedProviderId)
                || providers.find((provider) => provider.is_default)
                || providers[0];
            this.state.providerId = preferred ? preferred.id : false;
            this.state.conversations = await this.orm.call("ai.assistant", "list_chat_history", []);
            if (this.state.conversations.length) {
                await this.openConversation(this.state.conversations[0].id);
            }
        } catch (error) {
            this.notification.add(error.message || "Could not load AI providers.", { type: "danger" });
        } finally {
            this.state.loading = false;
        }
    }

    get selectedProvider() {
        return this.state.providers.find((provider) => provider.id === this.state.providerId);
    }

    get canSend() {
        return !!this.state.providerId && !!this.state.draft.trim();
    }

    getErrorMessage(error) {
        const data = error?.data || {};
        const detail = data.arguments?.[0] || data.message;
        if (detail && detail !== "Odoo Server Error") {
            return detail;
        }
        return error?.message || "Unknown server error.";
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

    async openConversation(conversationId) {
        try {
            const chat = await this.orm.call("ai.assistant", "open_chat", [conversationId]);
            this.state.conversationId = chat.id;
            this.state.messages = chat.messages || [];
            if (chat.provider_id && this.state.providers.some((p) => p.id === chat.provider_id)) {
                this.state.providerId = chat.provider_id;
                await this.orm.call("ai.assistant", "set_chat_provider", [chat.provider_id]);
            }
            this.scrollToBottom();
        } catch (error) {
            this.notification.add(this.getErrorMessage(error), { type: "danger" });
        }
    }

    onInput(event) {
        this.state.draft = event.target.value;
    }

    onKeydown(event) {
        if (event.key === "Enter" && !event.shiftKey) {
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
        if (this.state.sending) {
            this.state.queue.push(prompt);
            return;
        }
        this.state.sending = true;
        await this.runPrompt(prompt);
    }

    async runPrompt(prompt) {
        this.state.messages.push({ role: "user", content: prompt });
        this.scrollToBottom();
        try {
            const answer = await this.orm.call("ai.assistant", "ask", [
                prompt,
                this.state.providerId,
                this.state.conversationId,
            ]);
            this.state.conversationId = answer.conversation_id;
            this.state.messages.push({ role: "assistant", content: answer.answer || "" });
            this.state.conversations = await this.orm.call("ai.assistant", "list_chat_history", []);
        } catch (error) {
            const detail = this.getErrorMessage(error);
            this.notification.add(detail, { type: "danger" });
            this.state.messages.push({
                role: "assistant",
                content: `Sorry, I couldn't complete that request. ${detail}`,
                error: true,
            });
        } finally {
            this.scrollToBottom();
        }
        const nextPrompt = this.state.queue.shift();
        if (nextPrompt) {
            await this.runPrompt(nextPrompt);
        } else {
            this.state.sending = false;
        }
    }

    clearChat() {
        this.state.messages = [];
        this.state.conversationId = false;
    }

    scrollToBottom() {
        requestAnimationFrame(() => {
            if (this.messagesRef.el) {
                this.messagesRef.el.scrollTop = this.messagesRef.el.scrollHeight;
            }
        });
    }
}

registry.category("actions").add("ai_assistant.chat", AIAssistantChat);
