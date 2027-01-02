# A new app from zero, then an attack

2 January 2027, Rekha 0.4.3, Opus 5.6, in the cloud. The question: what still goes wrong when a whole product is built with Rekha, and what of it could Rekha have stopped?

**The app.** Follow-up after boiler service, for several companies: customers and question plans from a spreadsheet, daily messages sent by hand, consent and STOP, replies and alerts, an AI that reads replies, and then a large change half way (several jobs for a customer, another word for them, a page removed). Made up, and nobody uses it. Five fresh agents built one part each from the owner's words alone. At the end 1,490 back end, 438 front end and 120 browser tests passed.

**What the builders met.** Each reported what had slowed it. What more than one met, or what cost a wrong result, is fixed in 0.4.4 (R140):

| Met | Now |
|---|---|
| All five ran the browser tests twice, because the second run of one command emptied the first one's screenshots | Both are kept |
| An AI job that isn't live gave its callers a `Fallback` in tests too, so one agent built a stand-in of its own to test them | `ai.scripted` answers for it |
| Two modules had a schema of the same name; `make api` kept one of them without a word, and the front end's types were wrong | A test names them |
| A phone number right after a line break inside JSON went to the AI unmasked | Masked |
| The test of the demo logins deleted one, which failed once demo data belonged to it; the test of each screen's states judged what the frame around it asks for | Both allow for it |
| `make context` said "0 current" where a module's decisions were filed under its features; the way to write a rule's entry points stood only in a tool's code | Both say it |

**The attack.** A fresh agent attacked the running app for one sitting. Keeping companies apart (36 tries with another company's ids), roles, two people at once (12 rounds), midnight, the AI's spending limit and the migration of existing data all held. It found 12 faults. Ten were the app's own logic, and five of those had one cause: the cases in the tables of the owner's nevers came from the agent that wrote the code. "Thirty" was tested, "thirty-five" was read as harmless; "Stopped", said of the boiler, ended the follow-up; plain ways of saying stop in Hindi weren't heard. So the one fresh reviewer now makes up inputs of its own (section 09). Tried afterwards on the same app's commit for replies and alerts, a reviewer with that line ran about 115 inputs, and "Stopped", "No… now I do", "-3.5" and "Yes it was" were among those that the app read as fine.

Two were for Rekha: half an emoji in a request gave a 500 instead of a refusal, and rows copied into a new table missed what the version before still wrote during the release (the `add-migration` skill now says what to do).

**Left.** Browser tests have no stand-in for an AI answer and no worker. One product has one time zone. Nothing notices code that still reads a table that was replaced.
