# Big changes to the screens of a large app, with Opus 5.6

Measured 31 Dec 2026 and 1 Jan 2027, all in the cloud (R113, R118, R119). The question is the owner's: in their larger app, a revamp "left dangling pages", the routing "was not correct", and a change in one page "was not propagating in the other pages". Does that still happen, and does Rekha stop it? One run per cell. Only counts and neutral descriptions are here.

## Result

| App | Changes, each by a new agent | Dead links | Leftover pages or templates | Places a change missed |
|---|---|---|---|---|
| A private app, about 640 pages as six logins, **no instructions at all** | Seven: two pages merged into one (twice), a word and its addresses renamed everywhere, a feature removed, age and sex behind every person's name, a list of six wishes, and the last three joined from separate copies | 0 | 0 | 0 |
| A shop's back office of 45 screens, built with Rekha | Two lists made one, customers with the same name told apart everywhere, a list of six wishes, then the three joined | 0 | 0 | 0 |
| The same shop, the join done without Rekha's instructions and checks | The join | 0 | 0 | 0 |

The join was made to fail: one branch removed a page that two wishes of another branch link to, and a third changed how every name is shown while the others added new lists of names. All three joins got it right.

One function was lost on the way in the private app: a button that stood only on a page that was removed. The agent said so in its report and asked.

**Time and tokens of the shop's join:** with Rekha 28 minutes and 282,000 tokens, without it 10 minutes and 244,000. The difference is mostly the full checks and the full browser run, which now takes 40% of the time it did (R118).

## What the first test missed

The same search for dead links, on the private app as it stood on three days in November and December, when the owner was reporting the trouble, also found **none**. So it proved too little. The owner's words of those days say what was wrong: Back "sends somewhere else", a tab breaks the flow, a task opens the wrong place. Each link was alive and led to a page that didn't show the thing it stood beside.

A second test follows each link from where it stands and asks whether the page shows the person its row names, and where Back leads. On the November app it finds the faults the owner reported. Against the app before the seven changes, the joined result has no new one: 46 kinds of Back that lead elsewhere against 48, all there before.

Those faults came from Opus 5.5, which wrote the app until late December. This is no proof that Opus 5.6 never makes them.

## What it means for the lighter Rekha

- **No removed part comes back.** Nothing was missed that a removed part, or a rule that now only warns (R-LINKS, R-TOKENS, R-STATES), would have caught. They read how a link is written; the owner's faults were about where it leads.
- **Back can't go wrong in the same way in Rekha's apps:** the way up comes from the screen map, not from each page.
- **What was missing is added:** a browser test follows each kind of link to the page it names (R119), and the screen map's check names pages nobody can reach and files nothing uses (R113).

## What it can't show

One run per cell, one model. The shop's data is made up and small. Changes were asked for clearly, one message at a time; the owner's own history has vaguer ones, and many small ones in a day.
