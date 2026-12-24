# Content files

## history_facts.json

The facts on the dashboard's "History Fun Fact" card: up to 60 light "on this day" events for each of the 366
calendar dates (Feb 29 included), keyed by `MM-DD`.

- **Source:** English Wikipedia, the Events section of each date article (for example
  https://en.wikipedia.org/wiki/December_23), which is also where Wikipedia's "On this day" feed takes its events
  from. Read through the MediaWiki API (`https://en.wikipedia.org/w/api.php`, action=query, prop=revisions).
- **License:** Creative Commons Attribution-ShareAlike 4.0 (CC BY-SA 4.0),
  https://creativecommons.org/licenses/by-sa/4.0/. Credit: "Wikipedia contributors". The card links to the date's
  Wikipedia article and to the license.
- **Changes we made:** entries about distressing topics (wars, deaths, disasters, attacks, crime and so on) are left
  out (a keyword blocklist in the build script, checked against each entry and the articles it links to, tuned
  by reading samples), wiki markup is turned into plain text, and entries longer than one sentence are cut to their
  first sentence. Entries whose markup can't be converted with certainty are left out, never guessed at. This
  file is therefore an adaptation and is shared under the same CC BY-SA 4.0 license.
- **Built by:** `scripts/build_history_facts.py`, run once by hand. The server only reads this file: no visitor data
  goes to Wikipedia. Rebuilding gives slightly different facts, as Wikipedia's lists change over time.
- **Size:** 7,163 facts. Most dates have fewer than 60 (median 19, fewest 5 on 07-02): a date article lists
  about 50 events, and over half are about wars, deaths or disasters.
