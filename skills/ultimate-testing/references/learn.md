# Learn from this run

People who let an agent write the code often learn nothing from it. The Learn page on the dashboard teaches from their own bugs. It is short, asks before it tells, and shows only what this run proved. In standard and deep mode, make it after the bugs are proven, and again after a fix. Skip it when no bug is worth teaching, and say so.

1. `ut learn` lists at most three bugs worth a card, and the form to fill.
2. Write the cards. `ut learn --add --by NAME <<'JSON' ... JSON`. At most 130 words each. The script adds the rest from the records: the path from the page to the database, the wrong line, how often the replay saw it, and the change that fixed it.
3. Another agent opens the code and the link, then says `ut learn --check ID yes|no --by OTHER --why "..."`. Only checked cards are shown.

## Write a good card

- `how`: how this part works, for someone who has never read it. No bug yet.
- `question`: a real situation, from the user's side. The reader should be able to guess. "Two people press Pay for the last seat at the same moment. What happens?"
- `why`: why a careful person makes this mistake. Never blame.
- `usual`: what most teams do about it, with `source`, the official page you opened. Without a page, leave `source` out. The card then says that it is our own view.
- `ours`: what fits this code, and why. Say it when a simpler way is enough here.
- `quiz`: the same idea in another place, so that the reader has to think. Wrong options are mistakes people really make.

Use short sentences and common words. Explain each technical word at its first use.

The checker says no when a sentence goes beyond what the code or the page shows, when the question gives the answer away, or when the quiz can be answered without the lesson.
