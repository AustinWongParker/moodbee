"""Build app/content/history_facts.json: light "on this day" facts for every calendar date, Feb 29 included.

Source: the Events section of each English Wikipedia date article (e.g. https://en.wikipedia.org/wiki/December_23),
which is also where Wikipedia's "On this day" feed takes its events from. The articles are read through the
MediaWiki API, 50 at a time (https://en.wikipedia.org/w/api.php, action=query, prop=revisions): 8 requests in all.
The text is CC BY-SA 4.0 (https://creativecommons.org/licenses/by-sa/4.0/). We turn the wiki markup into plain
text and shorten some entries to their first sentence, which is an adaptation, so the data file is CC BY-SA 4.0
as well. See app/content/README.md.

This runs once, by hand, not on the server: visitors never cause a call to Wikipedia.

    .venv\\Scripts\\python scripts\\build_history_facts.py --cache <folder outside the repo>

What is kept (see `facts_for`):
- Distressing topics are dropped by the BLOCKLIST below (wars, deaths, disasters, attacks, crime and so on),
  checked against the whole entry and against the names of the articles it links to.
- Entries whose markup can't be turned into plain text with certainty (unknown templates, tables) are dropped,
  never guessed at.
- Each fact is one sentence: if Wikipedia's entry has more, only the first is kept. Facts that are still very
  long are dropped rather than cut, so nothing is reworded.
- Light topics (firsts, inventions, science, space, culture, sport, openings) sort first; at most MAX_PER_DAY.
"""
import argparse
import calendar
import html
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "app" / "content" / "history_facts.json"
API = "https://en.wikipedia.org/w/api.php"
USER_AGENT = "history-facts-builder/1.0 (one-off build script; python urllib)"
MAX_PER_DAY = 60
MAX_CHARS = 220
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")

# Whole words, or word starts where the pattern ends in \w*. Case-insensitive.
BLOCKLIST = r"""
    kill\w* die|died|dies|dying death\w* dead|deadl\w* fatal\w* lives casualt\w* victim\w* injur\w* wound\w*
    massacre\w* genocide\w* holocaust pogrom\w* ethnic\s+cleansing atrocit\w*
    war|wars|warfare|warship\w* wartime battle\w* bomb\w* airstrike\w* missile\w* weapon\w* nuclear\s+test\w*
    attack\w* terror\w* militant\w* insurgen\w* guerrilla\w* gunman|gunmen shoot\w* shot|shots gunfire
    execut\w* hang|hanged|hanging beheaded guillotin\w* assassinat\w* murder\w* lynch\w* suicide\w* homicide\w*
    disaster\w* catastroph\w* tragedy crash\w* collision\w* collided derail\w* sank|sink|sinks|sinking|sunk
    shipwreck\w* capsiz\w* explosion\w* explod\w* blast fire|fires blaze\w* burn\w* arson
    earthquake\w* tsunami\w* flood\w* hurricane\w* typhoon\w* cyclone\w* tornado\w* erupt\w* avalanche\w*
    landslide\w* famine\w* drought\w* plague\w* epidemic\w* pandemic\w* outbreak\w* cholera smallpox
    invade\w* invasion\w* siege\w* besieg\w* troops army|armies military soldier\w* navy|naval rebel\w*
    revolt\w* uprising\w* riot\w* coup\w* insurrection\w* mutin\w* overthr\w* depos\w* surrender\w*
    defeat\w* captur\w* conquer\w* conquest\w* occup\w* annex\w* raid\w* sack|sacked looted|looting
    hostage\w* hijack\w* kidnap\w* abduct\w* slave\w* enslav\w* nazi\w* fascis\w* persecut\w* torture\w*
    arrest\w* prison\w* imprison\w* jail\w* sentenced convict\w* guilty trial|trials crime\w* criminal\w*
    violence violent clash\w* protest\w* massacr\w* martial\s+law dictator\w* junta regime\w* purge\w*
    expel\w* deport\w* exile\w* refugee\w* evacuat\w* collapse\w* scandal\w* bankrupt\w* crisis
    poison\w* overdose\w* abuse\w* crusade\w* martyr\w* inquisition heretic\w* behead\w* stab\w*
    concentration\s+camp\w* internment gulag apartheid segregat\w* racis\w* lynching
    radiation\s+leak meltdown chernobyl hiroshima nagasaki auschwitz titanic sniper\w* grenade\w*
    shell|shelled|shelling armistice ceasefire treaty\w* allied|allies axis wehrmacht luftwaffe u-boat\w*
    slay\w* slain usurp\w* outlaw\w* impeach\w* nuclear arsenal\w* funeral\w* strike|strikes|striking
    condemn\w* forbid\w* ban|bans|banned|banning unseat\w* banish\w* partition\w* panic forced|forcing
    secret\s+police the\s+troubles gunpoint accident\w* trapped heat\s+wave\w* stolen theft\w* robber\w*
    by\s+force through\s+force forces cultural\s+revolution hitler stalin mussolini
    bloody blood\w* grave|graves mourn\w* tomb\w* corpse\w* buried burial\w* cemeter\w* widow\w* orphan\w*
    klan klux confederate\w* islamic\s+state isis isil caliphate jihad\w* propaganda militia\w* supremac\w*
    extremis\w* neo-nazi\w* excommunicat\w* desegregat\w*
"""
BLOCK_RE = re.compile(r"\b(?:" + "|".join(BLOCKLIST.split()) + r")\b", re.IGNORECASE)

# Light topics sort first when a date has more than MAX_PER_DAY facts.
LIGHT = re.compile(r"\b(?:first\w*|invent\w*|discover\w*|patent\w*|launch\w*|open\w*|premiere\w*|debut\w*|"
                   r"record\w*|publish\w*|found\w*|release\w*|wins?|won|champion\w*|olympic\w*|cup|museum\w*|"
                   r"film\w*|album\w*|song\w*|book\w*|novel\w*|opera\w*|theat\w*|music\w*|art|zoo\w*|park\w*|"
                   r"bridge\w*|spacecraft|satellite\w*|orbit\w*|moon|planet\w*|comet\w*|telescope\w*|"
                   r"scien\w*|radio|television|broadcast\w*|computer\w*|internet|flight|aircraft|rocket\w*)\b",
                   re.IGNORECASE)

# Split after a word of 2+ lowercase letters or a digit, so "U.S.", "St." and "Dr." don't end a sentence.
# Also after a regnal number ("Catherine II. It is ..."), but not after initials such as "J. M.".
SENTENCE_END = re.compile(r"(?<=[a-z]{2}[.!?])\s+(?=[A-Z\"'])|(?<=[0-9][.!?])\s+(?=[A-Z])"
                          r"|(?:(?<= [IVX]{2}\.)|(?<= [IVX]{3}\.)|(?<= [IVX]{4}\.)|(?<= I\.)|(?<= V\.))\s+(?=[A-Z])")

# Templates that only add a footnote or a dash, and the ones whose text is simply their last part.
SILENT_TEMPLATES = {"efn", "efn-ua", "efn-lr", "sfn", "sfnp", "refn", "r", "rp", "citation needed", "cn", "fact",
                    "clarify", "dubious", "when", "by whom", "according to whom", "who", "which", "update after",
                    "as of?", "verify source", "better source needed", "failed verification", "vague",
                    "anchor", "nbsp", "sic", "date missing", "page needed", "ill-formed", "circular reference"}
DASH_TEMPLATES = {"snd": " \u2013 ", "ndash": "\u2013", "spaced ndash": " \u2013 ", "mdash": "\u2014", "'": "'"}
TEXT_TEMPLATES = {"lang", "nowrap", "nobr", "transl", "noitalic", "small", "linktext", "lang-fr", "lang-de", "em"}


def fetch_articles(cache: Path) -> dict:
    """{"December 23": wikitext, ...} for all 366 date articles, cached in `cache`."""
    path = cache / "date-articles.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    titles = [f"{MONTHS[int(mm) - 1]} {int(dd)}" for mm, dd in all_dates()]
    out = {}
    for i in range(0, len(titles), 50):
        params = {"action": "query", "prop": "revisions", "rvprop": "content", "rvslots": "main",
                  "format": "json", "formatversion": "2", "titles": "|".join(titles[i:i + 50])}
        req = urllib.request.Request(f"{API}?{urllib.parse.urlencode(params)}", headers={"User-Agent": USER_AGENT})
        for attempt in range(6):
            try:
                with urllib.request.urlopen(req, timeout=120) as resp:
                    pages = json.load(resp)["query"]["pages"]
                break
            except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as err:
                if attempt == 5:
                    raise
                print(f"  {err}, waiting {20 * (attempt + 1)}s", flush=True)
                time.sleep(20 * (attempt + 1))
        for page in pages:
            out[page["title"]] = page["revisions"][0]["slots"]["main"]["content"]
        time.sleep(2)
    missing = set(titles) - set(out)
    if missing:
        raise SystemExit(f"missing articles: {sorted(missing)}")
    path.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


def _templates(text: str):
    """Replace innermost {{...}} templates until none are left. Returns None if one isn't known."""
    pattern = re.compile(r"\{\{([^{}]*)\}\}")
    while True:
        m = pattern.search(text)
        if not m:
            return text
        parts = [p.strip() for p in m.group(1).split("|")]
        name = parts[0].lower().replace("_", " ")
        if name in SILENT_TEMPLATES or name.startswith(("cite ", "citation")):
            rep = ""
        elif name in DASH_TEMPLATES:
            rep = DASH_TEMPLATES[name]
        elif name in TEXT_TEMPLATES and len(parts) >= 2 and "=" not in parts[-1]:
            rep = parts[-1]
        else:
            return None
        text = text[:m.start()] + rep + text[m.end():]


def plain(wikitext: str):
    """Wiki markup to plain text, or None when we can't be sure of the result."""
    t = re.sub(r"<!--.*?-->", "", wikitext, flags=re.S)
    t = re.sub(r"<ref[^>]*/>", "", t, flags=re.I)
    t = re.sub(r"<ref[^>]*>.*?</ref>", "", t, flags=re.I | re.S)
    t = _templates(t)
    if t is None or "<ref" in t.lower() or "{|" in t:
        return None
    if re.search(r"\[\[(?:file|image|category):", t, re.I):
        return None
    t = re.sub(r"\[\[[^\]|]*\|([^\]]*)\]\]", r"\1", t)      # [[target|text]] -> text
    t = re.sub(r"\[\[([^\]]*)\]\]", r"\1", t)                # [[target]] -> target
    t = re.sub(r"\[https?://\S+\s+([^\]]+)\]", r"\1", t)        # [url text] -> text
    if re.search(r"\[https?://|\[\[|\]\]|\{\{|\}\}", t):
        return None
    t = re.sub(r"(?<=\w)'''(?=s\b)", "''\x00", t)  # ''Garfield'''s: the italics end, then the 's
    t = re.sub(r"'{2,}", "", t).replace("\x00", "'")          # bold and italics
    t = re.sub(r"</?(?:small|sup|sub|span|abbr|i|b|em|nowiki)[^>]*>", "", t, flags=re.I)
    if "<" in t and re.search(r"<\w", t):
        return None
    t = html.unescape(t).replace("\u00a0", " ")
    t = " ".join(t.split())
    t = re.sub(r"\s+([,.;:!?])", r"\1", t)
    return t or None


YEAR_RE = re.compile(r"^(?:c\.\s*)?(\d{1,4})(?:\s*(BC|BCE|AD|CE))?$", re.I)
DASH_RE = re.compile(r"\s*(?:&ndash;|&#8211;|\u2013|\{\{snd\}\}|\{\{ndash\}\}|&mdash;|\u2014| - )\s*")


def parse_year(raw: str):
    text = plain(raw)
    if not text:
        return None
    text = text.replace("AD ", "").strip()
    m = YEAR_RE.match(text)
    if not m:
        return None
    year = int(m.group(1))
    return -year if (m.group(2) or "").upper() in ("BC", "BCE") else year


def events_of(wikitext: str):
    """(year, raw entry, linked article names) for each line of the Events section."""
    m = re.search(r"^==\s*Events\s*==\s*$(.*?)^==[^=]", wikitext, re.M | re.S)
    if not m:
        return
    last_year = None
    for line in m.group(1).splitlines():
        if not line.startswith("*"):
            continue
        depth = len(line) - len(line.lstrip("*"))
        body = line.lstrip("*").strip()
        parts = DASH_RE.split(body, maxsplit=1)
        year = parse_year(parts[0]) if len(parts) == 2 else None
        if year is not None:
            raw = parts[1]
            if depth == 1:
                last_year = year
        else:
            only_year = parse_year(body)
            if only_year is not None and depth == 1:  # "* [[1916]]" with its events on "**" lines below
                last_year = only_year
                continue
            if depth < 2 or last_year is None:
                continue
            year, raw = last_year, body
        links = re.findall(r"\[\[([^\]|#]+)", raw)
        yield year, raw, links


def one_sentence(text: str) -> str:
    return SENTENCE_END.split(text, maxsplit=1)[0]


def facts_for(wikitext: str) -> list[dict]:
    seen, out = set(), []
    for year, raw, links in events_of(wikitext):
        text = plain(raw)
        if not text or BLOCK_RE.search(text) or any(BLOCK_RE.search(link) for link in links):
            continue  # the whole entry and its links: a war's name can hide in a link
        text = one_sentence(text)
        if len(text) > MAX_CHARS or len(text) < 15 or text.lower() in seen:
            continue
        seen.add(text.lower())
        out.append({"year": year, "text": text})
    out.sort(key=lambda f: (not LIGHT.search(f["text"]), f["year"]))
    out = out[:MAX_PER_DAY]
    out.sort(key=lambda f: f["year"])
    return out


def all_dates():
    for month in range(1, 13):
        for day in range(1, calendar.monthrange(2024, month)[1] + 1):  # 2024 is a leap year: Feb 29 too
            yield f"{month:02d}", f"{day:02d}"


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--cache", required=True, type=Path, help="folder for the raw API answers (not the repo)")
    args = parser.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)
    articles = fetch_articles(args.cache)

    data, short = {}, []
    for mm, dd in all_dates():
        facts = facts_for(articles[f"{MONTHS[int(mm) - 1]} {int(dd)}"])
        data[f"{mm}-{dd}"] = facts
        if len(facts) < MAX_PER_DAY:
            short.append((f"{mm}-{dd}", len(facts)))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    doc = {
        "source": "Wikipedia date articles, Events sections (such as https://en.wikipedia.org/wiki/December_23)",
        "license": "CC BY-SA 4.0, https://creativecommons.org/licenses/by-sa/4.0/",
        "credit": "Wikipedia contributors",
        "changes": "Wiki markup turned into plain text; distressing topics left out; some entries shortened to "
                   "their first sentence.",
        "facts": data,
    }
    text = json.dumps(doc, ensure_ascii=False, indent=1)
    OUT.write_text(text + "\n", encoding="utf-8", newline="\n")  # same bytes on every computer
    total = sum(len(v) for v in data.values())
    print(f"{total} facts for {len(data)} dates -> {OUT.relative_to(ROOT)}")
    counts = sorted(len(v) for v in data.values())
    print(f"fewest {counts[0]}, median {counts[len(counts) // 2]}, most {counts[-1]}; "
          f"dates under {MAX_PER_DAY}: {len(short)}")
    under3 = [d for d, n in short if n < 3]
    if under3:
        print("UNDER 3:", under3)
        sys.exit(1)


if __name__ == "__main__":
    main()
