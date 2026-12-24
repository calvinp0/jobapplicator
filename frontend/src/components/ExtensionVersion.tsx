import { useEffect, useState } from "react";
import { compareVersions, extensionVersion } from "../lib/extensionBridge";
import latest from "../lib/extensionVersion.json";

/** The extension in this browser beside the one this app was built with. */
export function ExtensionVersion() {
  const [installed, setInstalled] = useState<string | null>(null);
  useEffect(() => {
    let mounted = true;
    void extensionVersion().then((version) => {
      if (mounted) setInstalled(version);
    });
    return () => {
      mounted = false;
    };
  }, []);

  if (!installed) return null;
  const order = compareVersions(installed, latest.version);
  return (
    <p className={order ? "discover-hint" : "muted discover-hint"}>
      Browser extension {installed}
      {order === 0
        ? ", up to date."
        : order < 0
          ? `. This app has ${latest.version}: install it again and restart the browser.`
          : `. This app is older and has ${latest.version}: restart the app.`}
    </p>
  );
}
