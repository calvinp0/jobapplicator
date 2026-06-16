import { useId, useState } from "react";
import type { ReactNode } from "react";

export interface SettingInfoProps {
  label: string;
  children: ReactNode;
  id?: string;
  "data-testid"?: string;
}

export function SettingInfo({
  label,
  children,
  id: idProp,
  "data-testid": testId = "setting-info",
}: SettingInfoProps) {
  const generated = useId();
  const calloutId = `${idProp ?? generated}-callout`;

  const [isHovered, setIsHovered] = useState(false);
  const [isFocused, setIsFocused] = useState(false);
  const open = isHovered || isFocused;

  return (
    <span
      className="setting-info"
      onMouseEnter={() => setIsHovered(true)}
      onMouseLeave={() => setIsHovered(false)}
      onFocus={() => setIsFocused(true)}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node)) {
          setIsFocused(false);
        }
      }}
    >
      <span className="setting-info-label">{label}</span>
      <button
        type="button"
        className="setting-info-trigger"
        aria-label={`About ${label}`}
        aria-describedby={calloutId}
        data-testid={testId}
      >
        ⓘ
      </button>
      <div
        className="setting-info-callout"
        id={calloutId}
        data-testid="setting-info-callout"
        role="tooltip"
        hidden={!open}
      >
        {children}
      </div>
    </span>
  );
}
