import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { SettingInfo } from "../components/ui";

describe("SettingInfo", () => {
  it("renders the label text", () => {
    render(
      <SettingInfo label="Reasoning mode">
        <p>Explains reasoning mode.</p>
      </SettingInfo>,
    );
    expect(screen.getByText("Reasoning mode")).toBeInTheDocument();
  });

  it("callout body is not visible by default", () => {
    render(
      <SettingInfo label="Reasoning mode">
        <p>Callout content here.</p>
      </SettingInfo>,
    );
    expect(screen.getByTestId("setting-info-callout")).not.toBeVisible();
  });

  it("reveals the callout when hovering the trigger", async () => {
    const user = userEvent.setup();
    render(
      <SettingInfo label="Reasoning mode">
        <p>Callout content here.</p>
      </SettingInfo>,
    );
    const trigger = screen.getByTestId("setting-info");
    await user.hover(trigger);
    expect(screen.getByTestId("setting-info-callout")).toBeVisible();
  });

  it("hides the callout again when pointer leaves", async () => {
    const user = userEvent.setup();
    render(
      <SettingInfo label="Reasoning mode">
        <p>Callout content here.</p>
      </SettingInfo>,
    );
    const trigger = screen.getByTestId("setting-info");
    await user.hover(trigger);
    await user.unhover(trigger);
    expect(screen.getByTestId("setting-info-callout")).not.toBeVisible();
  });

  it("reveals the callout when the trigger receives keyboard focus", async () => {
    const user = userEvent.setup();
    render(
      <SettingInfo label="Reasoning mode">
        <p>Callout content here.</p>
      </SettingInfo>,
    );
    const trigger = screen.getByTestId("setting-info");
    await user.tab();
    expect(trigger).toHaveFocus();
    expect(screen.getByTestId("setting-info-callout")).toBeVisible();
  });

  it("trigger has an accessible name derived from the label prop", () => {
    render(
      <SettingInfo label="Reasoning mode">
        <p>Callout content here.</p>
      </SettingInfo>,
    );
    expect(
      screen.getByRole("button", { name: "About Reasoning mode" }),
    ).toBeInTheDocument();
  });

  it("accepts a custom data-testid for the trigger", () => {
    render(
      <SettingInfo label="Model" data-testid="model-info">
        <p>Model info.</p>
      </SettingInfo>,
    );
    expect(screen.getByTestId("model-info")).toBeInTheDocument();
  });
});
