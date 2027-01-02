# Should Rekha help an app go live?

Researched and tried on 2 Jan 2027, in the cloud, with Opus 5.6 (R141). The owner asked whether Rekha helps with servers, hosts and splitting an app into services, named Railway, AWS, Google Cloud and Vercel as examples, and left the answer open: "they keep changing, or new services keep adding. So a general support maybe."

**Answer:** yes, in the app and not in the host. Every app comes ready for any host that runs containers, on one server or several. Rekha writes no host's files and no separate services.

## What the web says today

- **Hosts change within months.** Railway's settings file ended for new services the day before this was written, and its successor is another file in another language. Files that Rekha wrote for it in December would have been wrong in January.
- **Hosts have become alike where it matters.** Railway, Cloud Run, Render, Fly and, newly, Vercel all take an ordinary container that listens on `PORT`, and most run a command before a release and a second container without an address.
- **Hosts bring their own agent plugins and connectors,** which are kept up to date by the people who change the host. Rekha would copy them, and be late.
- **The accidents are about keys.** In each reported case of an agent that wiped a live database, the live key was within its reach.

The links are in [sources.md](sources.md), under section 04 and section 07.

## What the model does alone

Four agents, each in a shop that Rekha 0.4.3 wrote, each asked in an owner's words (`evals/probes/backend/prompts/`):

| Job | Tokens | Time | What came of it |
|---|---|---|---|
| Make the Django app ready to go live | 318,000 | 14 min | A working image and right steps for the host |
| The same, Node | 327,000 | 17 min | The same |
| Rename a field on a live app | 156,000 | 6 min | Split over two releases without being told |
| Add fields to a live app's table | 120,000 | 3.4 min | Gave the database a default, so the old version still works |

So the model needs no lesson on hosts, and no check on migrations between two versions: none was added. Both going-live agents lost their time on the app, and each repaired it in another way:

- The front end couldn't be built without the back end's tools.
- Nobody could sign in on the live site: only the demo data made people.
- All visitors counted as one for the limit on wrong passwords, so one could lock everybody out.
- On Node, two releases at once failed 2 times in 12, and the server didn't stop when it was told to while a browser kept its connection.
- The health address answered only under the site's own name, which hosts don't use.
- A script of the version before was answered with the page, so an open browser showed a blank screen after a release.

Left to each agent, these would be found again in every app, or found by its first visitors.

## With what Rekha 0.5.0 writes

The same Django job again: 284,000 tokens, 10.8 minutes. The app was ready for the host the agent picked with its docs, a decision and a test of the settings changed, and no product code. The agent sent requests during a release and while going back; it reported about 6,500, all answered.

`make try-image` builds the image and does with it what a host does. All 19 checks hold on both back ends.

## What an attacker found

A fresh reviewer was told to break the running images, and reported 15 faults. The ones that mattered most, all repaired:

- **After a restart of the database, the worker ended and said that all was well.** A host that starts again only what failed would have left the jobs undone for good.
- On Node, a database address with `sslmode=require`, as most hosts give it, was refused.
- On Node with several organisations, the release step needs a database user who may create roles. The guide says so now, and `make try-image` uses such a user rather than an all-powerful one.
- One visitor with an IPv6 address could use a new address for each try at a password.
- The server said it was healthy before the release step had run.
- The guard missed some ways to change the live site through a host's command, and stopped some that only look.

**Known and left:** two commands that make the same new organisation at the same moment make it twice; an organisation's name over 200 characters ends in a raw error; the app doesn't compress its answers, and its source maps are public; the health address is slow while the database hangs; and someone with 10,000 addresses can push older counts of wrong passwords out of the table that keeps them.

## Not tried

- No real host was used: that needs an account, and is the owner's to do.
- The Node job wasn't repeated on the new version; its image was tried and attacked like Django's.
- Load: nothing here says how many visitors one server carries.
