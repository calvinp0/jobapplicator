// Content script on the app's own address (see app_bridge_core.js).
import { browserApi } from "./browser_api.js";
import { handleAppMessage } from "./app_bridge_core.js";
import { APP_ORIGIN } from "./connection.js";

window.addEventListener("message", (event) => {
  handleAppMessage(event, {
    appOrigin: APP_ORIGIN,
    window,
    version: browserApi.runtime.getManifest().version,
    send: (message) => browserApi.runtime.sendMessage(message),
    post: (body) => window.postMessage(body, window.location.origin),
  });
});
