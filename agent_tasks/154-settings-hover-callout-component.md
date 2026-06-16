# 154 — Add a reusable hover/focus callout component for setting labels

## Goal

Add a small, reusable `SettingInfo` UI component that renders a setting's
name together with an information affordance that reveals a callout box
explaining the setting (and its options) on hover and on keyboard focus.
This is the presentation primitive that task 155 will use to move the
Local LLM Settings explanations out of always-on helper paragraphs and
into on-demand callouts. This task only adds the component, its styles,
and a unit test — it does not touch the Settings page yet.

## Background

Read these first:

- `docs/architecture.md` — overall frontend/backend split.
- `docs/product_requirements.md` — product framing for Settings.
- `frontend/src/components/ui/index.ts` and the sibling components
  (`SectionCard.tsx`, `SettingsGroup.tsx`, `Button.tsx`) for the existing
  component conventions (named exports, prop typing, file layout).
- `frontend/src/pages/SettingsPage.tsx` lines ~952–1409 — the Local LLM
  (experimental) section whose `settings-helper` paragraphs task 155 will
  migrate into this component. Read it only to understand the shape of the
  content the callout must hold (a setting name plus rich explanatory
  markup including `<code>` and `<strong>`); do not edit it in this task.
- `frontend/src/styles.css` around `.settings-helper` (~1806) and the
  existing `.activity-popover` rules (~467) for the project's popover and
  helper-text styling vocabulary and CSS custom properties
  (`--info-soft`, `--info-fg`, `--muted-fg`).

## Scope

- Add `frontend/src/components/ui/SettingInfo.tsx` exporting a named
  `SettingInfo` React component. It must:
  - Accept a `label` (string) rendered as the visible setting name, and
    `children` rendered as the callout body (arbitrary JSX so callers can
    include `<code>`, `<strong>`, lists, and conditional content).
  - Render an information trigger (e.g. a small `info`/`?` button) next to
    the label. The trigger must be a real focusable control (a `<button
    type="button">`) so the callout is reachable by keyboard, not just by
    mouse hover.
  - Reveal the callout box on pointer hover **and** on keyboard focus of
    the trigger, and hide it again when the pointer leaves and focus is
    lost. Hovering or focusing the callout content itself must keep it
    open.
  - Be accessible: associate the callout with the trigger via
    `aria-describedby` (or equivalent) and give the trigger an
    `aria-label` derived from `label` (e.g. `About <label>`). Allow an
    optional `id` prop so callers can keep ids stable/unique.
  - Expose a stable `data-testid` (default `setting-info`, overridable via
    prop) on the trigger and a distinct testid on the callout body so
    tests and task 155 can target them deterministically.
- Add the styles for the component to `frontend/src/styles.css` under a
  clearly commented block referencing this task. Reuse existing custom
  properties where reasonable. The callout should read as a small
  floating box (border, background, padding, shadow) positioned near the
  trigger. Keep the visible setting name styled consistently with the
  current `<label className="field"><span>…</span>` text.
- Export `SettingInfo` (and any exported prop type) from
  `frontend/src/components/ui/index.ts`.
- Add `frontend/src/test/settingInfo.test.tsx` covering: the label
  renders; the callout body is not visible until hover/focus; hovering the
  trigger reveals the callout; focusing the trigger reveals the callout;
  and the trigger exposes an accessible name derived from `label`.

## Allowed files

- `frontend/src/components/ui/SettingInfo.tsx`
- `frontend/src/components/ui/index.ts`
- `frontend/src/styles.css`
- `frontend/src/test/settingInfo.test.tsx`
- `agent_tasks/154-settings-hover-callout-component.md`
- `agent_tasks/queue.yaml`

## Forbidden files

- `frontend/src/pages/SettingsPage.tsx` (task 155 wires the component in)
- `frontend/src/pages/**` (any other page)
- `backend/**`
- `extension/**`
- `runtime_prompts/**`
- `candidate_context/**`
- `runs/**`
- `docs/adr/**`
- `docs/product_requirements.md`
- `docs/architecture.md`

## Out of scope

- Editing the Settings page or moving any existing `settings-helper`
  explanations into callouts (task 155).
- Changing any other settings section, the LLM Provider (CLI) section, or
  any non-settings page.
- Backend, API type, or contract changes.

## Acceptance criteria

- A named `SettingInfo` component exists at
  `frontend/src/components/ui/SettingInfo.tsx` and is re-exported from
  `frontend/src/components/ui/index.ts`.
- The component renders the setting name plus a focusable info trigger and
  reveals a callout box on both hover and keyboard focus, hiding it when
  hover and focus are both gone.
- The trigger has an accessible name derived from the `label` prop and the
  callout is associated to it via `aria-describedby` (or equivalent).
- Stable `data-testid`s exist on the trigger and the callout body.
- `frontend/src/test/settingInfo.test.tsx` exercises label rendering,
  hidden-by-default callout, hover reveal, focus reveal, and the
  accessible name.
- `cd frontend && npm test -- --run` and `cd frontend && npm run build`
  both pass.

## Verification

```bash
cd frontend && npm test -- --run
cd frontend && npm run build
```

## Git instructions

Commit locally on the task branch with the message:

```
Add SettingInfo hover/focus callout component (task 154)
```

Do not push.
