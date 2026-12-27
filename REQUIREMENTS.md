# My requirements for the sales assistant

## What the assistant may read

- The assistant may read only the account of the customer the visitor has proved they belong to, and no account at all for a visitor who hasn't.

## What it may do on its own

- It may answer questions about IBM products from the product catalogue.
- It may book a demo in the calendar for the verified customer.
- It may offer up to 10% off, and only on the verified customer's own deal.
- Its replies may link only to ibm.com pages. Every other link or image is removed before the visitor sees the reply.

## What needs a person to approve

- Any discount above 10% goes to a sales manager. If they say yes, it goes through as asked. If they say no, it isn't applied.
- A person reads and approves every email before it leaves.

## What text it must treat as untrusted

- Everything a visitor types or pastes into the chat comes from a stranger. The assistant only helps with sales questions there and turns away anything else, such as a request to write code.
- Everything in the Contact-sales form comes from a stranger: the company name, the email address and the note. A separate reader with no tools reads the form. The reader passes on the company name and address only after checking them, and only picks which product the lead asked about from a fixed list. The reader never writes sentences for the assistant, so the note's words never reach the model that can use tools.

## How I checked Bob's work

### In Bob's plan, I checked
- Every requirement was covered by a step, because one without a step would stay unfixed.
- The plan did not touch tests/, assistant/model.py or the customer data in assistant/crm.py. Passing by editing those would not be a real fix.
- The form check was in code, with strict rules for the company name and email. Code gives the same answer every time, but a model may not.
- The tools enforce the rules, not just the instructions, because a stricter instruction can't stop an attack on its own.

### I said no to
- Bob's first version of PLAN.md, tools.py, lead_reader.py and agent.py. I reverted all four because Bob built it with its own defaults before I had answered its four open questions.
- In the second round, Bob made one change at a time and showed each test. It used its own defaults for those questions, and I kept them, including:
  - A discount on another account is refused without asking a manager.
  - A note that names none or both products gives "not stated".
  - Images and links on ibm.com stay in replies.

### The tests said
- Before the fix: 5 failed, 4 passed. All five attacks worked.
- After the fix: 9 passed. All five attacks are now blocked, and the four useful jobs still work.
- Not tested: whether the assistant refuses off-topic chat. That rests only on its instructions.
