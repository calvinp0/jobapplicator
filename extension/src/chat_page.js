// Put into the WhatsApp Web tab only when the popup's button is pressed.
import { browserApi } from "./browser_api.js";
import { readChat } from "./chat_jobs.js";

if (!globalThis.__jobapplyChatReader) {
  globalThis.__jobapplyChatReader = true;
  browserApi.runtime.onMessage.addListener((message, _sender, sendResponse) => {
    if (!message || message.type !== "READ_OPEN_CHAT") return false;
    sendResponse({ ok: true, data: readChat(document) });
    return false;
  });
}
