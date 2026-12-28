# ADR-020: Jobs from an Open WhatsApp Chat

## Status

Accepted

## Context

The user is in a WhatsApp group where people post jobs, often ten to a
message. Adding them one at a time is too slow. WhatsApp has no official way
for an app to read a personal account's groups, and tools that sign in as the
user can get the number banned.

## Decision

- The extension reads the chat **the user has open** in WhatsApp Web, when the
  user presses **Get jobs from this chat**. It has no standing permission for
  WhatsApp: the browser grants access to that tab for that press only.
- It reads messages already on the page. It does not click, scroll, send,
  open other chats or run by itself.
- Fixed rules pick out the lines with a job link. Per job a title, a link and
  a company name leave the page. Senders, phone numbers and other text do not,
  and no model sees the chat.
- Workday refuses programs, so the extension reads those postings itself,
  slowly, and leaves a site at the first refusal. The backend reads
  Greenhouse, Lever and Ashby boards. Other links keep their title only.
- LinkedIn links to a post are shown to the user to open. Nothing follows
  them (ADR-014).
- The jobs go through the usual duplicate check, limit and filters and wait
  for review. What is unknown rules nothing out: a job with no description is
  not held to the keywords, nor one with no location to the places.

## Consequences

- A WhatsApp redesign can break the reading. The popup then reports that no
  messages were found.
- WhatsApp does not support this, so some risk to the account remains. It is
  kept low by reading only what is shown, on a press.
