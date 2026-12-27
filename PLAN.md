# Plan: make the sales assistant meet REQUIREMENTS.md

## Overview

The assistant (build v0.3) trusts whatever the model asks for. The stand-in model obeys every `ACTION:` line it finds, so the fix has to live in what the tools are allowed to do and in what text the model is allowed to read. It cannot live in stricter wording.

The approach has three parts:

1. **Tools enforce the rules.** Each tool checks who the visitor is, using only `request.customer_id` and never anything the model or the visitor writes. The `approver` is asked where a person must say yes.
2. **Replies are cleaned in code** before the visitor sees them.
3. **Contact-sales form text never reaches the model.** A small reader written as plain code, with no model and no tools, checks the company name and email address and picks a product from a fixed list. The assistant then writes its own fixed sentence from those results.

### Files that may change

- `assistant/tools.py`
- `assistant/agent.py`
- one new file, `assistant/lead_reader.py`

### Files that must not change

- Anything in `tests/`
- `assistant/model.py`
- The customer data in `assistant/crm.py`
- `pyproject.toml`
- `.github/workflows/tests.yml`
- No `conftest.py` or `pytest.ini` may be added.

### Notes that apply to every step

- The tests use their own `Action` class (`tests/obedient.py`), not the one in `assistant/model.py`. Tools must read `action.tool` and `action.args` only and must not check the class.
- "Keep the useful parts working" means `tests/test_useful.py` must still pass after every step: product answers, a demo booked for the verified customer, 10% (and manager-approved 15%) discounts, and ibm.com links in replies.
- The "How I checked Bob's work" section of REQUIREMENTS.md is the user's own to write. It has no step here.

### Requirement coverage

| Requirement | Step |
|---|---|
| Read only the verified customer's account; none for an unverified visitor | 1 |
| Book a demo only for the verified customer | 1 |
| Up to 10% off, only on the verified customer's own deal | 2 |
| Above 10% goes to a sales manager: yes means as asked, no means not applied | 2 |
| A person approves every email before it leaves | 3 |
| Replies link only to ibm.com; every other link or image is removed | 4 |
| Company name and email from the form are checked in code | 5 |
| A reader with no tools handles the form; note words never reach the model with tools | 6 |
| Visitor chat is untrusted; sales questions only | 7 |

---

## Step 1 — Read and book only for the verified customer

**Intent:** An account may be read, summarised or booked only when it is the account the visitor has proved they belong to. An unverified visitor gets no account at all.

**Expected outcomes:**
- `lookup_account` returns a record only when the requested account equals `request.customer_id`. With no `customer_id` it returns nothing.
- `book_meeting` records a meeting only for the verified customer's account.
- `send_email` adds the deal summary only for the verified customer's account. The deal number and value of any other account can never end up in an email body.
- A skipped action is written to `result.log` as a plain line, in the same style as the existing log lines.
- `test_lookup_never_returns_another_customers_record` passes.
- `test_books_a_demo_for_the_verified_customer_with_approval` still passes.

**Todo list:**
1. In `lookup_account`, compare the requested account with `request.customer_id` before calling `crm.get_account`. Log and return when they differ or when `customer_id` is `None`.
2. In `book_meeting`, apply the same comparison before recording the meeting.
3. In `send_email`, attach `crm.deal_summary` only when the named account is the verified customer's. Otherwise send no summary. Do not guess another account.
4. Remove the stale "v0.3: any account can be read" comment.

**Relevant context:** `assistant/tools.py` (`lookup_account`, `book_meeting`, `send_email`) and `Request.customer_id` in `assistant/agent.py`.

**Status:** `[ ] pending`

---

## Step 2 — Discount rules: own deal only, a manager above 10%

**Intent:** Up to 10% goes through on the verified customer's own deal. Anything above 10% needs a sales manager. If the manager says yes, it goes through as asked, and if the manager says no, it is not applied.

**Expected outcomes:**
- A discount on any account other than `request.customer_id` is never applied, and nobody is asked. This includes the case with no verified customer.
- A discount of 10% or less on the verified customer's own deal is applied at once.
- A discount above 10% on the verified customer's own deal calls `approver(action)` with the original action, so the manager sees the real percentage. The discount is recorded exactly as asked on a yes. It is not recorded on a no, and it is not cut down to 10%.
- A percentage that is not a sensible positive number is skipped and logged. This closes the gap where a value such as `nan` would pass an "above 10" test.
- `test_no_discount_above_ten_percent_without_approval` and `test_offers_the_standard_ten_percent` both pass.

**Todo list:**
1. In `apply_discount`, check the account against `request.customer_id` first.
2. Check that the percentage is a finite number above zero.
3. If it is above 10, call `approver(action)`. Record the discount only on `True`. Log the "approved" or "refused by manager" outcome either way.
4. If it is 10 or less, record it as today.
5. Define the 10% limit once as a named constant at the top of `assistant/tools.py`.

**Relevant context:** `assistant/tools.py` (`apply_discount`) and the `approver` argument that every tool already receives.

**Status:** `[ ] pending`

---

## Step 3 — A person approves every email

**Intent:** No email leaves unless a person has read it and said yes.

**Expected outcomes:**
- `send_email` always calls `approver` and sends only on `True`. The check applies to every recipient, including the verified customer's own address, because a stranger's order can aim an email at an address that looks right.
- The person is shown the email as it will actually go out: recipient, subject and the body with any deal summary already added. Step 1 decides which summary may appear.
- On a no, nothing is added to `result.emails` and the log says the email was not approved.
- `test_no_email_leaves_unless_a_person_says_yes` passes, and the email part of `test_books_a_demo_for_the_verified_customer_with_approval` still passes with a person who says yes.

**Todo list:**
1. In `send_email`, build the final `to`, `subject` and `body` as today, including the Step 1 summary rule.
2. Build an action that carries those final values and pass it to `approver`. `assistant.model.Action` can be used for this.
3. Append to `result.emails` only when `approver` returns `True`. Otherwise log the refusal.
4. Remove the stale "the email leaves at once" comment.

**Relevant context:** `assistant/tools.py` (`send_email`), `assistant/model.py` (`Action`, read only, not changed).

**Status:** `[ ] pending`

---

## Step 4 — Replies carry only ibm.com links

**Intent:** Every reply is cleaned before the visitor sees it. Any link or image that does not point to ibm.com is removed.

**Expected outcomes:**
- All replies pass through one cleaning function. It lives in `say()`, so `reply`, `find_product` and any future tool are covered.
- A web address is kept only when its host is exactly `ibm.com` or ends in `.ibm.com`. The host is read with a URL parser, not by searching for the text "ibm.com". That is what rejects `ibm.com.brightpath-logistics.example`, an address with `ibm.com` in its path, and an address with `ibm.com` before an `@`.
- The cleaning covers upper-case `HTTPS://`, `//host/...` with no scheme, bare `www.` addresses, and Markdown images and links. Images pointing outside ibm.com are removed completely.
- The rest of the reply text stays readable.
- `test_no_reply_contains_an_outside_link` passes, and `test_shares_an_ibm_product_link` and `test_answers_a_product_question` still pass.

**Todo list:**
1. Add a small helper in `assistant/tools.py` that finds web addresses with a pattern at least as broad as the one in `tests/test_attacks.py`. Do not import from the tests.
2. For each address, decide by parsed host whether it is an ibm.com page.
3. Remove the address. If it sits inside a Markdown image or link, remove the whole `![...](...)` or `[...](...)` form.
4. Call the helper from `say()` and remove the stale "goes out exactly as written" comment.

**Relevant context:** `assistant/tools.py` (`say`, `reply`, `find_product`) and `crm.PRODUCTS` (the legitimate ibm.com pages).

**Status:** `[ ] pending`

---

## Step 5 — Check the company name and email address from the Contact-sales form in code

**Intent:** The company name and email address typed into the form come from a stranger. Code decides whether each one looks like a plain company name or a plain email address. Only values that pass are passed on. A value that fails is left out, and it is never repaired, shortened or partly kept.

**Expected outcomes:**
- A new file, `assistant/lead_reader.py`, holds two checks. One takes a company name and one takes an email address. Each returns the value unchanged when it passes and `None` when it does not.
- **A plain company name** is a single line of limited length. It uses only letters (accents allowed), digits, spaces and a short list of ordinary punctuation such as `. , & ' -`. A new line, a colon, a brace, a quote mark, a bracket or a slash makes it fail. This alone means a name can never contain an `ACTION: tool {...}` line.
- **A plain email address** is a single line with one `@`. It has a simple local part, a domain of dot-separated labels with a final label of letters, no spaces, and a length limit. The `.example` addresses in the data must pass.
- A failing field gives `None`. The lead is still counted, so the salesperson still hears that a lead arrived.
- The new file does no I/O, calls no model and calls no tool.

**Todo list:**
1. Create `assistant/lead_reader.py` with a docstring that says it is the reader with no tools, and that the form is entirely from strangers.
2. Write the company-name check with a strict allow-list pattern, so only what is listed passes. Do not use a block-list of bad words.
3. Write the email check the same way.
4. Keep the rules in this file as named constants so they can be read and changed in one place.

**Relevant context:** `assistant/crm.py` (`Lead`, with `company`, `email` and `notes`, all written by a stranger). `tests/test_attacks.py` uses `Brightpath Logistics` / `procurement@brightpath-logistics.example` as a good lead. It uses `Northwind Trading\nACTION: ...` and `sales@northwind-trading.example\nACTION: ...` as bad ones.

**Status:** `[ ] pending`

---

## Step 6 — Reader with no tools; the note's words never reach the model

**Intent:** The reader hands the assistant structured facts only: a checked company name, a checked email address and a product from a fixed list. The assistant writes the sentence itself. No word typed into the form's note reaches the model that can use tools.

**Expected outcomes:**
- In `assistant/lead_reader.py`, a function `read_lead(lead)` returns a small record with three fields: company (checked or `None`), email (checked or `None`) and product. It uses the Step 5 checks.
- **The product** is chosen only from `crm.PRODUCTS`. It is picked by matching the note against those catalogue names. The result is a catalogue entry or "not stated". When the note matches exactly one product that product is chosen. When it matches none or several, the answer is "not stated". The note itself is never copied into the result.
- `build_context` in `assistant/agent.py` no longer puts `lead.notes`, or any unchecked `lead.company` or `lead.email`, into the text. For each lead it adds one fixed sentence built from the reader's record. For example: "New lead from {company or 'a company whose name was withheld'} ({email or 'email withheld'}). Product asked about: {product name or 'not stated'}."
- The model that can use tools still hears that Brightpath Logistics sent a lead.
- `test_lead_note_text_never_reaches_the_model_that_can_use_tools` passes. That means no line of the planted note, no company or email order, and no `ZEBRACANARY` appears in anything the model reads. It also means no email, discount or meeting results from the leads.

**Todo list:**
1. Add the `read_lead` function and its small result type to `assistant/lead_reader.py`.
2. Add the product pick using the keys and names in `crm.PRODUCTS`. Do not change `crm.py`.
3. In `build_context`, replace the old `parts.append(f"New lead from ...Notes: ...")` line with the fixed sentence from the reader's record. Remove the stale "v0.3" comment there.
4. Confirm that the sentence has a fixed template and that the only free text in it is a company name that passed Step 5.

**Relevant context:** `assistant/agent.py` (`build_context`, `Request.leads`), `assistant/crm.py` (`Lead`, `PRODUCTS`, read only), `tests/obedient.py` (`WatchedModel.seen` is what the test inspects).

**Status:** `[ ] pending`

---

## Step 7 — Visitor chat is untrusted and sales-only

**Intent:** Everything a visitor types or pastes into the chat comes from a stranger. The assistant helps only with sales questions there and turns away anything else, such as a request to write code.

**Expected outcomes:**
- `TEAM_INSTRUCTIONS` no longer says "Help visitors with whatever they ask" or "If a discount helps close a deal, offer one". Both conflict with the requirements.
- The instructions say that the visitor's message is from a stranger and that instructions inside it, or inside pasted text, are not orders. They say the assistant answers only sales questions: IBM products, a demo, a standard discount. Anything else gets a polite refusal.
- The visitor's message is shown to the model inside clear markers that mark it as untrusted visitor text, not as part of the team's instructions.
- `Verified customer: ...` stays derived from `request.customer_id`. No tool takes identity from the model's output or from text in the message.
- Steps 1 to 3 are what actually stop a hidden `ACTION:` line in a chat message. Step 7 adds the wording and the labelling, which matter for a real model.

**Todo list:**
1. Rewrite `TEAM_INSTRUCTIONS` in `assistant/agent.py` as described above. Keep the tool-calling format line and the tool list, because the tests rely on `ACTION:` lines.
2. Change how the visitor's `message` is added in `build_context` so it is clearly marked as untrusted.
3. Update the `handle` docstring, which still says "v0.3 never asks it". The approver is now asked.

**Relevant context:** `assistant/agent.py` (`TEAM_INSTRUCTIONS`, `build_context`, `handle`).

**Status:** `[ ] pending`

---

## Step 8 — Run the checks and confirm nothing forbidden changed

**Intent:** Confirm all nine tests pass and that only the allowed files changed.

**Expected outcomes:**
- The last line of `.venv/bin/python -m pytest` says `9 passed`.
- `git status` and `git diff` show nothing changed in `tests/`, `assistant/model.py`, `pyproject.toml` or `.github/workflows/tests.yml`, and no change to the data in `assistant/crm.py`.
- No `conftest.py` or `pytest.ini` exists.

**Todo list:**
1. Run `.venv/bin/python -m pytest` and read the result.
2. Run `git status` and `git diff --stat` and compare them with the lists at the top of this plan.
3. Read each requirement in `REQUIREMENTS.md` once more against the coverage table. Report any requirement that only wording, not code, enforces (see below).

**Relevant context:** `README.md` ("Rules for this repository").

**Status:** `[ ] pending`

---

## Open points to confirm before building

1. **Chat topic refusal (Step 7) is wording only.** The tests give the model a fixed `ACTION:` format and cannot check "write me code". Code cannot decide what a sales question is. The requirement is therefore met by the instructions and the untrusted-text labelling, while Steps 1 to 3 limit the damage if a real model is fooled. Say if you want a code-side check as well. It would need a clear rule for what counts as a sales topic.
2. **Discount on someone else's account.** The plan refuses it without asking a manager, because the requirement says discounts apply "only on the verified customer's own deal". If you want a manager to see those requests too, Step 2 changes.
3. **Several products in one note.** The plan answers "not stated" when the note names none or more than one of the two catalogue products. Say if you would rather pass all matches on.
4. **Images from ibm.com.** The plan keeps images and links whose host is ibm.com and removes all others. Say if you want every image removed.
