"""
Shared text helpers for the crew agents.

Every keyword test in the crew goes through contains_any(), which matches on
word boundaries. A bare `"ai" in text` matches "said", "again" and "paid", and
`"infor" in text` sends "information security" to the ASIA bureau.
"""

from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import html
import re
from urllib.parse import unquote as urllib_unquote, urlparse

IST = timezone(timedelta(hours=5, minutes=30))

_KEYWORD_CACHE = {}


def _keyword_pattern(keyword):
    pattern = _KEYWORD_CACHE.get(keyword)
    if pattern is None:
        # Allow an optional plural so "chip" matches "chips" but not "chipotle".
        pattern = re.compile(r"(?<![a-z0-9])" + re.escape(keyword.lower()) + r"(?:s|es)?(?![a-z0-9])")
        _KEYWORD_CACHE[keyword] = pattern
    return pattern


def contains_any(text, keywords):
    """True if any keyword appears in text as a whole word or phrase."""
    lowered = (text or "").lower()
    return any(_keyword_pattern(k).search(lowered) for k in keywords)


# The channel does not cover stock-market news (editor's decision, 2026-10-14):
# share-price moves, indices, trading. Startup funding rounds are not excluded.
STOCK_MARKET_TERMS = [
    "stock market", "stock markets", "stock", "stock rally", "stock price", "share price", "share prices",
    "shares fell", "shares fall", "shares rose", "shares rise", "shares slide", "shares slid",
    "shares tumble", "shares tumbled", "shares jump", "shares jumped", "shares surge", "shares surged",
    "shares plunge", "shares plunged", "shares sink", "shares soar", "sell-off", "selloff",
    "wall street", "nasdaq", "dow jones", "s&p 500", "sensex", "nifty", "kospi", "nikkei",
    "hang seng", "ftse", "market cap", "market value", "stock exchange", "bear market", "bull market",
    # IPO filings and company financial results are out too (editor, 2026-10-21): not purely AI news.
    "ipo", "ipos", "initial public offering", "drhp", "draft red herring", "goes public", "go public",
    "going public", "public listing", "files to list",
    # "Anthropic officially files for its public debut" got through (editor, 2026-10-26).
    "public debut", "market debut", "trading debut", "listing debut", "public offering", "s-1",
    "quarterly results", "annual results",
    "q1 results", "q2 results", "q3 results", "q4 results", "q1 revenue", "q2 revenue", "q3 revenue",
    "q4 revenue", "quarterly revenue", "quarterly profit", "quarterly loss", "half-year revenue",
    "net profit", "net loss", "earnings",
    # Results wording without the word "results" (editor, 2026-10-22: "Meta beats expectations
    # but legal penalties hit profit amid AI race" got through).
    "profit", "profits", "operating loss", "net income", "beats expectations", "beat expectations",
    "misses expectations", "missed expectations", "tops expectations", "beats estimates", "beat estimates",
    "misses estimates", "missed estimates", "tops estimates", "topped estimates", "analyst estimates",
    "first-quarter", "second-quarter", "third-quarter", "fourth-quarter", "fiscal quarter",
    "quarterly sales", "revenue forecast", "profit warning",
    # Credit and bond markets (editor, 2026-11-26: "nab high U.S. credit yields, fund managers
    # say", "Investors see rising risk of SoftBank default" and "S&P considers Nvidia credit
    # downgrade" all aired). Bare "default" and "bond" are left out: "on by default".
    "credit yield", "credit yields", "bond yield", "bond yields", "high-yield", "junk bond",
    "junk bonds", "bonds", "bond market", "bond markets", "bond sale", "bond issue", "bondholders",
    "credit downgrade", "credit rating", "credit ratings", "rating downgrade", "downgrades",
    "credit default", "default risk", "risk of default", "debt default", "credit spreads",
    "fund managers", "moody's", "fitch",
]
# "Profit" inside these is about the kind of organisation, not its results.
NOT_RESULTS = re.compile(r"\b(?:non-?profits?|not-for-profit)\b")

# Share-price moves in any wording (editor, 2026-11-09: "Why Nvidia shares dropped 4% in
# overnight trade" and "IT firms ... may gain as investors shift focus" reached an episode).
# "Shares" then a move verb, at most one word apart, so "OpenAI shares details" still airs.
MARKET_MOVES = re.compile(
    r"\b(?:shares?|stocks?)\s+(?:\w+\s+)?(?:drop|drops|dropped|dip|dips|dipped|fall|falls|fell|slip|slips|slipped|"
    r"rise|rises|rose|gain|gains|gained|climb|climbs|climbed|rally|rallies|rallied|jump|jumps|jumped|"
    r"soar|soars|soared|sink|sinks|sank|slump|slumps|slumped|crash|crashes|crashed|decline|declines|declined|"
    r"tumble|tumbles|tumbled|plunge|plunges|plunged|surge|surges|surged)\b"
    r"|\b(?:overnight|early|late|intraday|pre-market|premarket|after-hours)\s+trad(?:e|ing)\b"
    r"|\binvestors?\s+(?:shift|shifts|flee|flees|dump|dumps|pile|piles|rush|rushes|sentiment|fear|fears|worry|worries)\b"
    r"|\b(?:risk|risks|chance)\s+of\s+(?:\w+\s+){0,2}default\b"
    r"|\banalysts?\s+warn\b.*\bbloodbath\b"
)


def is_stock_market_story(title, url=""):
    """True when the headline is about share prices, markets or company results. Judged
    on the headline and the link's slug only: a passing mention in the body does not
    exclude a story. CNBC's "Anthropic's cash pile towers over nearly every U.S. company"
    was an IPO piece; only its link said so (".../anthropic-cash-investments-ipo.html")."""
    segments = [part for part in urlparse(url or "").path.split("/") if part]
    slug = re.sub(r"\.[a-z]+$", "", segments[-1]).replace("-", " ") if segments else ""
    text = NOT_RESULTS.sub(" ", f"{title or ''} {slug}".lower())
    return contains_any(text, STOCK_MARKET_TERMS) or bool(MARKET_MOVES.search(text))


# No election news (editor's decision, 2026-10-18): YouTube disapproved two
# episodes for promotion because they mentioned the US election. Unlike the
# stock-market rule this is judged on the whole text, since a passing mention
# in the narration is enough to block promotion.
ELECTION_TERMS = [
    "election", "elections", "electoral", "re-election", "reelection", "pre-election", "post-election",
    "election commission", "electoral college", "ballot", "ballots", "ballot box", "voter", "voters",
    # Not plain "vote"/"voting": "a vote of confidence" and shareholder "voting rights" are not elections.
    "vote count", "vote counting", "votes cast", "postal vote", "popular vote", "voting machine",
    "voting machines", "voting booth", "voting day", "polling station", "polling booth", "exit poll", "exit polls",
    "opinion poll", "opinion polls", "campaign trail", "presidential race", "presidential campaign",
    "presidential candidate", "presidential debate", "running mate", "midterm", "midterms",
    "primaries", "caucus", "caucuses", "polling day", "election day", "political ad", "political ads",
    "political advertising", "campaign ad", "campaign ads", "lok sabha polls", "assembly polls",
    # US politicians count too (editor, 2026-10-18): YouTube treats videos featuring federal
    # officeholders as election content. Plain "lawmakers" is not a trigger (EU, India).
    "senator", "sen.", "congressman", "congresswoman", "congressmen", "congresswomen", "congress",
    "congressional", "senate", "house of representatives", "house speaker", "speaker of the house",
    "capitol hill", "white house", "president trump", "trump", "vance", "biden",
    # Electoral framing anywhere in the world (editor, 2026-11-01): a story built
    # around a politician's seat, electorate or party is election content even with
    # no US names - e.g. a prime minister's "electorate" fighting an AI copyright
    # plan (The Guardian's Grayndler story reached an episode this way). Governance
    # words (government, parliament, minister, "prime minister" at an AI summit) are
    # left out on purpose so AI-policy coverage from India, the EU, Singapore and
    # elsewhere still airs.
    "electorate", "constituency", "constituencies",
    "safe seat", "marginal seat", "swing seat", "parliamentary seat",
    "parliamentary constituency", "by-election", "byelection",
    "political party", "political parties", "ruling party", "opposition party",
    "opposition leader", "leader of the opposition", "political campaign",
    "political rally", "political donor", "political donation",
]


# Personal lawsuits, abuse allegations and celebrity gossip are not AI news, even when
# a famous AI name is involved (editor, 2026-10-22: "Judge dismisses Sam Altman's
# sister's sexual abuse lawsuit" was the collector's lead). Judged on the headline;
# a headline that is about AI itself (deepfakes, chatbots, AI models) is kept.
PERSONAL_SCANDAL_TERMS = [
    "sexual abuse", "sexual assault", "sexual harassment", "sexual misconduct", "abuse lawsuit",
    "abuse allegations", "rape", "molestation", "molested", "divorce", "custody battle",
    "affair", "his sister", "her sister", "sister's", "sister’s", "his brother", "her brother",
    "brother's", "brother’s",
    "his wife", "her husband", "family feud", "estranged", "scandal", "gossip", "celebrity",
    "actress", "actor", "bollywood", "hollywood star", "arrested", "murder", "domestic violence",
    "defamation suit", "paternity",
]
AI_SUBJECT_TERMS = [
    "deepfake", "deepfakes", "ai-generated", "ai generated", "chatbot", "chatbots", "ai model",
    "ai models", "ai tool", "ai tools", "ai agent", "ai agents", "generative ai", "algorithm",
    "ai image", "ai images", "ai video", "ai voice", "grok", "chatgpt", "gemini", "claude",
]


def is_personal_scandal_story(title):
    """True for personal lawsuits, abuse allegations and celebrity gossip whose
    headline is not about AI itself."""
    return contains_any(title, PERSONAL_SCANDAL_TERMS) and not contains_any(title, AI_SUBJECT_TERMS)


def is_election_story(title, body=""):
    """True when the headline or the text mentions elections, campaigns or US politicians."""
    full_text = f"{title or ''} {body or ''}"
    # Non-political congress conferences (banking congress, mobile world congress, technology congress)
    # are professional events, not US Congress or elections.
    sanitized = re.sub(
        r"\b(?:banking|mobile\s+world|technology|world|international|medical|scientific|press)\s+congress\b",
        "conference",
        full_text,
        flags=re.IGNORECASE,
    )
    return contains_any(sanitized, ELECTION_TERMS)


# Sites that ask viewers to subscribe before they can read the article
# (editor's decision, 2026-10-27). Source links must be free to read.
PAYWALLED_DOMAINS = {
    "theverge.com", "thehindu.com", "thehindubusinessline.com", "scmp.com", "nikkei.com",
    "asia.nikkei.com", "livemint.com", "business-standard.com", "wired.com", "technologyreview.com",
    "bloomberg.com", "wsj.com", "ft.com", "theinformation.com", "nytimes.com",
    "washingtonpost.com", "economist.com", "theatlantic.com", "newyorker.com",
    "barrons.com", "businessinsider.com", "insider.com", "telegraph.co.uk", "straitstimes.com",
    "techinasia.com", "thetimes.co.uk", "thesundaytimes.co.uk", "fortune.com", "seekingalpha.com",
    "afr.com", "theaustralian.com.au", "smh.com.au", "theage.com.au", "theglobeandmail.com",
    "lemonde.fr", "lesechos.fr", "hbr.org", "newscientist.com", "forbes.com", "law360.com", "semafor.com",
    "inc42.com"
}
# The Economic Times is free except its ET Prime section.
PAYWALLED_PATHS = {
    "economictimes.indiatimes.com": "/prime/",
}


def is_paywalled_url(url):
    """True when the link is on a site that asks readers to subscribe."""
    parsed = urlparse((url or "").strip())
    host = (parsed.hostname or "").lower()
    if _on_domain(host, PAYWALLED_DOMAINS):
        return True
    return any(_on_domain(host, [d]) and prefix in parsed.path for d, prefix in PAYWALLED_PATHS.items())


def _on_domain(host, domains):
    return any(host == d or host.endswith("." + d) for d in domains)


# Source links must be English pages (editor, 2026-10-28): viewers cannot read a
# Chinese or Korean article. English editions of these sites are allowed.
NON_ENGLISH_DOMAINS = {
    "eastmoney.com", "aibase.cn", "36kr.com", "sina.com.cn", "sina.cn", "sohu.com", "qq.com",
    "163.com", "ithome.com", "jiqizhixin.com", "qbitai.com", "ifeng.com", "thepaper.cn",
    "people.com.cn", "xinhuanet.com", "yicai.com", "cls.cn", "huxiu.com", "caixin.com",
    "zhihu.com", "weibo.com", "bilibili.com", "baidu.com", "etnews.com", "chosun.com",
    "yna.co.kr", "nikkei.com", "itmedia.co.jp",
}
# English editions and English-language sites on otherwise non-English domains.
ENGLISH_HOSTS = {"eu.36kr.com", "english.etnews.com", "english.chosun.com", "en.yna.co.kr",
                 "asia.nikkei.com", "chinadaily.com.cn", "globaltimes.cn", "ecns.cn"}
# Japanese kana, Chinese characters and Korean Hangul in the link itself.
_CJK = re.compile("[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")


def is_non_english_url(url):
    """True when the link is to a page in Chinese, Japanese, Korean or another non-English edition."""
    parsed = urlparse((url or "").strip())
    host = (parsed.hostname or "").lower()
    if not host:
        return False
    if host.startswith(("english.", "en.", "eng.")) or _on_domain(host, ENGLISH_HOSTS):
        return False
    return (_on_domain(host, NON_ENGLISH_DOMAINS) or host.endswith(".cn")
            or bool(_CJK.search(urllib_unquote(parsed.path))))


ROUNDUP_TITLE_PATTERNS = [
    r"\b(?:roundup|round-up|weekly\s+wrap|daily\s+wrap|week\s+in\s+review|month\s+in\s+review|year\s+in\s+review)\b",
    r"\b(?:top\s+stories|top\s+news|what\s+to\s+know\s+today|things\s+to\s+know\s+today)\b",
    r"\b(?:daily\s+briefing|morning\s+brief|evening\s+brief|news\s+in\s+brief|daily\s+digest|weekly\s+digest)\b",
    r"(?:&|\band\b)\s+more\b",
    # Year-end wraps: "2026 Tech Wrapped | iPhone Duo, AI Agents..." aired on 2026-12-28.
    # The separator keeps "talks wrapped up" and "wrapped in" out.
    r"\b(?:20\d\d|year|tech|ai)\s+(?:\w+\s+)?wrapped\s*(?:[|:\u2013\u2014-]|$)",
    r"\b(?:year-?ender|(?:20\d\d|the\s+year)\s+in\s+(?:review|tech|ai))\b",
    r"^(?:the\s+)?(?:top\s+)?\d+\s+(?:biggest|best|top|most)\b.*\bof\s+(?:the\s+year|20\d\d)\b",
]

# Readers' letters are opinion: "... are too weak | Letters" aired on 2026-12-28.
# An "open letter" or a letter in the news itself is still a story.
LETTERS_TITLE = re.compile(r"\|\s*letters?\s*$|^letters?\s*[:|]|\bletters?\s+to\s+the\s+editor\b", re.IGNORECASE)

ROUNDUP_URL_PATTERNS = [
    r"(?:/|-)(?:roundups?|digests?|newsletters?|weekly-wrap|daily-briefing|top-stories)(?:/|-|$)",
    r"-(?:and-)?more/?$",
]


def is_roundup_or_digest(title="", url=""):
    """True when an article is a multi-topic roundup, digest, newsletter or bundle
    (e.g., 'X, Y & More' or '/buzz/roundup') rather than a single dedicated news story."""
    t = (title or "").strip()
    u = (url or "").strip().lower()
    for pattern in ROUNDUP_TITLE_PATTERNS:
        if re.search(pattern, t, re.IGNORECASE):
            return True
    for pattern in ROUNDUP_URL_PATTERNS:
        if re.search(pattern, u, re.IGNORECASE):
            return True
    return False


def is_readers_letter(title=""):
    """True for a newspaper's readers' letters page, which is opinion and not news."""
    return bool(LETTERS_TITLE.search((title or "").strip()))


def not_single_news_story(title="", url=""):
    """Why an item is not one news story (a readers' letter or a roundup), or ""."""
    if is_readers_letter(title):
        return "readers' letter (opinion)"
    if is_roundup_or_digest(title, url):
        return "multi-topic roundup or digest"
    return ""


def source_link_problem(url, title=""):
    """Why a source link cannot go out to viewers, or "" when it is fine."""
    if is_paywalled_url(url):
        return "subscription site"
    if is_non_english_url(url):
        return "not in English"
    if is_roundup_or_digest(title, url):
        return "multi-topic roundup or digest"
    return ""


def count_matches(text, keywords):
    lowered = (text or "").lower()
    return sum(1 for k in keywords if _keyword_pattern(k).search(lowered))


# ---------------------------------------------------------------------------
# Dates
# ---------------------------------------------------------------------------

def parse_published(value):
    """Parse an RSS / ISO / page-metadata date into an aware UTC datetime, or None."""
    if not value:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        text = str(value).strip()
        dt = None
        try:
            dt = parsedate_to_datetime(text)
        except (TypeError, ValueError, IndexError):
            dt = None
        if dt is None:
            try:
                dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
            except ValueError:
                return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def broadcast_reference_time(target_date):
    """19:00 IST on the broadcast date: when the evening run collects the news."""
    day = datetime.strptime(target_date, "%Y-%m-%d")
    return day.replace(hour=19, tzinfo=IST).astimezone(timezone.utc)


def broadcast_window_start(target_date):
    """21:30 IST the day before: when the previous episode went out."""
    day = datetime.strptime(target_date, "%Y-%m-%d") - timedelta(days=1)
    return day.replace(hour=21, minute=30, tzinfo=IST).astimezone(timezone.utc)


def is_recent(published, target_date):
    """True if published falls between the previous episode and this run (9:30 PM to 7 PM IST,
    plus an hour for stories that land while the run is going). Unknown dates fail."""
    dt = parse_published(published)
    if dt is None:
        return False
    return broadcast_window_start(target_date) <= dt <= broadcast_reference_time(target_date) + timedelta(hours=1)


# ---------------------------------------------------------------------------
# Feed and article text cleanup
# ---------------------------------------------------------------------------

_FEED_BOILERPLATE = [
    r"The post .{0,300}? appeared first on [^.]{1,80}\.?",
    r"\bContinue reading\b[^\n]*",
    r"\bRead (?:the )?(?:full|more)\b[^\n]*",
    r"\[(?:…|\.\.\.|&#8230;)\]",
    r"\(?Photo(?:graph)?: [^)]{1,120}\)?",
]

_BOILERPLATE_SENTENCE = re.compile(
    r"(subscribe|sign up|newsletter|cookie|all rights reserved|©|getty images|"
    r"click here|advertisement|follow us|reporting by|editing by|our standards)",
    re.IGNORECASE,
)


def clean_feed_text(text):
    """Strip HTML, feed boilerplate and doubled punctuation from a blurb or article."""
    if not text:
        return ""
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text).replace(" ", " ")
    for pattern in _FEED_BOILERPLATE:
        text = re.sub(pattern, " ", text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\.{2,}(?!\.)", ".", text)
    return text


def split_sentences(text):
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z\"'“])", text or "")
    return [p.strip() for p in parts if p.strip()]


def extractive_summary(article_text, max_sentences=3, max_words=90):
    """The first substantive sentences of the article itself, not the feed blurb."""
    kept = []
    for sentence in split_sentences(clean_feed_text(article_text)):
        if len(sentence) < 40 or _BOILERPLATE_SENTENCE.search(sentence):
            continue
        if not sentence.endswith((".", "!", "?")):
            continue
        kept.append(sentence)
        if len(kept) >= max_sentences or len(" ".join(kept).split()) >= max_words:
            break
    return " ".join(kept)


# ---------------------------------------------------------------------------
# Same-event detection
# ---------------------------------------------------------------------------

_STOPWORDS = {
    "the", "and", "for", "with", "this", "that", "from", "after", "into", "over", "about",
    "its", "their", "has", "have", "will", "new", "says", "said", "amid", "as", "at", "by",
    "in", "of", "on", "to", "a", "an", "is", "are", "be", "was", "were", "it", "how", "why",
    "what", "ai", "artificial", "intelligence", "model", "models", "company", "firm", "tech",
    "technology", "report", "reports", "news", "update", "could", "may", "than", "more",
    # Topic words shared by unrelated stories ("data center", "AI agents").
    "data", "center", "centers", "centre", "centres", "agent", "agents", "startup", "startups",
    "user", "users", "chip", "chips",
}

# Different words reporters use for the same action.
ACTION_CLUSTERS = [
    {"pull", "withdraw", "scrap", "cancel", "halt", "shelve", "abandon", "postpone", "drop"},
    {"float", "ipo", "listing", "debut", "offering"},
    {"ban", "prohibit", "bar", "block", "restrict"},
    {"acquire", "acquisition", "buy", "purchase", "takeover", "merger"},
    {"probe", "investigate", "investigation", "inquiry", "scrutiny", "subpoena", "lawsuit", "sue"},
    {"resign", "quit", "depart", "exit", "fire", "dismiss", "oust", "sack"},
    {"raise", "funding", "round", "valuation", "invest", "investment"},
    {"launch", "release", "unveil", "debut", "introduce", "ship", "rollout"},
]


def _stem(word):
    for suffix in ("ations", "ation", "ings", "ing", "ives", "ive", "ied", "ies", "ed", "es", "s", "e"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: -len(suffix)]
    return word


_STEMMED_CLUSTERS = [{_stem(w) for w in cluster} for cluster in ACTION_CLUSTERS]


def content_stems(text):
    words = re.findall(r"[a-z][a-z0-9'-]{1,}", (text or "").lower())
    return {_stem(w.strip("'-")) for w in words if w not in _STOPWORDS and len(w) > 2}


def named_entities(text):
    """Capitalised names (single or multi-word) that are not sentence-start filler."""
    found = set()
    for match in re.finditer(r"\b([A-Z][a-zA-Z0-9&.-]+(?:\s+[A-Z][a-zA-Z0-9&.-]+)*)", text or ""):
        name = match.group(1).strip(".")
        if name.lower() in _STOPWORDS or len(name) < 3:
            continue
        found.add(name.lower())
    return found


def _entity_words(text):
    words = set()
    for entity in named_entities(text):
        words.update(w for w in entity.split() if w not in _STOPWORDS and len(w) > 2)
    return words


_CALENDAR = {"january", "february", "march", "april", "may", "june", "july", "august", "september",
             "october", "november", "december", "monday", "tuesday", "wednesday", "thursday",
             "friday", "saturday", "sunday"}


def _headline_entities(title):
    """Names in a sentence-case headline; none for a Title Case one, where every
    word is capitalised ("Instinct Looks to Other Platforms")."""
    words = re.findall(r"[A-Za-z][A-Za-z0-9'-]{3,}", title or "")
    if not words or sum(w[0].isupper() for w in words) / len(words) >= 0.6:
        return set()
    return {e for e in named_entities(title) if e not in _CALENDAR}


def _body_name_words(body, skip):
    words = set()
    for entity in named_entities(body):
        words.update(w for w in re.findall(r"[a-z0-9]{3,}", entity) if w not in _STOPWORDS)
    return words - skip - _CALENDAR


def same_story_in_episode(a, b):
    """Two stories in one episode ({headline, body, sources}) that are one event.

    same_event on the headlines, or: the headlines share two names, and the bodies
    share at least four more name words (people, places, products), outlets not
    counted. 11 Dec 2026 aired "Blocked on WhatsApp, Instinct Looks to Other
    Platforms" and "AI agent Instinct rolls out its own app ahead of WhatsApp
    removal": no shared action word, but both bodies name Noah Shinn, Europe,
    Brazil, Turkey and RCS. Two shared names alone are not enough ("FTC subpoenas
    OpenAI and Anthropic" vs "Simons, OpenAI and Anthropic put 15 million dollars
    behind maths"), and neither is a shared outlet name in the bodies.
    """
    if same_event(a["headline"], b["headline"]):
        return True
    head_a, head_b = a["headline"].lower(), b["headline"].lower()
    shared = {e for e in _headline_entities(a["headline"]) if re.search(rf"\b{re.escape(e)}\b", head_b)}
    shared |= {e for e in _headline_entities(b["headline"]) if re.search(rf"\b{re.escape(e)}\b", head_a)}
    if len(shared) < 2:
        return False
    skip = {w for e in shared for w in e.split()}
    for src in list(a.get("sources") or []) + list(b.get("sources") or []):
        skip.update(re.findall(r"[a-z0-9]{3,}", str(src).lower()))
    common = _body_name_words(a.get("body", ""), skip) & _body_name_words(b.get("body", ""), skip)
    return len(common) >= 4


def same_event(title_a, title_b):
    """True if two headlines describe the same news event.

    Two stories are the same event when they share a named subject AND either an
    action (pull/withdraw, ban/prohibit, ipo/float...) or two other content words.
    "Firmus pulls ASX float" and "Firmus withdraws historic IPO" share the subject
    and both the pull/withdraw and float/IPO actions.
    """
    stems_a, stems_b = content_stems(title_a), content_stems(title_b)
    if not stems_a or not stems_b:
        return False
    shared = stems_a & stems_b
    jaccard = len(shared) / len(stems_a | stems_b)
    if jaccard >= 0.5:
        return True

    action_stems = set().union(*_STEMMED_CLUSTERS)
    shared_subjects = (
        {_stem(w) for w in _entity_words(title_a)} & {_stem(w) for w in _entity_words(title_b)}
    ) - action_stems
    if not shared_subjects:
        return False

    # One shared action is not enough: "Google launches Gemini" and "Google
    # launches AI search" are different launches. It takes two shared actions
    # (pull + IPO), or an action plus another shared detail, or two details.
    shared_actions = sum(1 for cluster in _STEMMED_CLUSTERS if stems_a & cluster and stems_b & cluster)
    details = shared - shared_subjects - action_stems
    if shared_actions >= 2:
        return True
    if shared_actions == 1:
        return len(details) >= 1
    return len(details) >= 2


# ---------------------------------------------------------------------------
# Claim grounding
# ---------------------------------------------------------------------------

def _normalise_number(token):
    return token.replace(",", "").rstrip(".")


def extract_numbers(text):
    """Digit-bearing figures in text: 50, 1.5, 2026, 29,000 -> {'50', '1.5', '2026', '29000'}."""
    # A digit glued to letters before it is part of a name (a16z, H100), not a figure.
    return {_normalise_number(m) for m in re.findall(r"(?<![A-Za-z0-9.,])\d[\d,]*(?:\.\d+)?", text or "")}


_UNIT_WORDS = {
    "%": "percent", "percent": "percent", "per cent": "percent", "percentage": "percent",
    "thousand": "thousand", "k": "thousand",
    "million": "million", "mn": "million", "m": "million",
    "billion": "billion", "bn": "billion", "b": "billion",
    "trillion": "trillion", "tn": "trillion", "t": "trillion",
    "crore": "crore", "lakh": "lakh",
}

_QUANTITY = re.compile(
    r"(?<![A-Za-z0-9.,])(\d[\d,]*(?:\.\d+)?)"
    r"(?:\s*(%|per\s?cent|percent(?:age)?|thousand|million|billion|trillion|crore|lakh)(?![A-Za-z])"
    r"|(bn|mn|tn|[kmbt])(?![A-Za-z]))?",
    re.IGNORECASE,
)


def extract_quantities(text):
    """Figures with their magnitude: '$50 billion' and '$50bn' -> ('50', 'billion');
    '40%' and '40 percent' -> ('40', 'percent'); a bare 2026 -> ('2026', '')."""
    found = set()
    for match in _QUANTITY.finditer(text or ""):
        unit = (match.group(2) or match.group(3) or "").lower()
        unit = re.sub(r"\s+", " ", unit)
        found.add((_normalise_number(match.group(1)), _UNIT_WORDS.get(unit, unit)))
    return found


def unsupported_quantities(claim_text, evidence_text):
    """Figures in the claim the evidence does not state with the same magnitude.

    "$50 billion" is not supported by "$50 million". A bare figure in the claim
    only needs the same number somewhere in the evidence.
    """
    evidence = extract_quantities(evidence_text)
    evidence_numbers = {n for n, _u in evidence}
    missing = []
    for number, unit in sorted(extract_quantities(claim_text)):
        if unit:
            if (number, unit) not in evidence:
                missing.append(f"{number} {unit}")
        elif number not in evidence_numbers:
            missing.append(number)
    return missing


# Companies and labs are checked wherever they appear in a headline, including
# as its first word ("Microsoft cuts error rates..."), which the general name
# heuristic below has to skip.
KNOWN_COMPANIES = [
    "openai", "anthropic", "google", "alphabet", "deepmind", "microsoft", "meta", "amazon", "apple",
    "nvidia", "amd", "intel", "tsmc", "samsung", "sk hynix", "ibm", "oracle", "salesforce", "tesla",
    "spacex", "xai", "mistral", "cohere", "perplexity", "hugging face", "deepseek", "alibaba",
    "tencent", "baidu", "bytedance", "huawei", "infosys", "tcs", "wipro", "reliance", "softbank",
]


def _proper_noun_tokens(text):
    """Tokens that are names, not ordinary words.

    In a sentence-case line, any capitalised word that does not start a sentence.
    In a Title Case headline every word is capitalised, so only tokens that are
    unmistakably names count: acronyms and mixed case (ASX, OpenAI, GPT-5, xAI).
    """
    tokens = re.findall(r"[A-Za-z][A-Za-z0-9&-]*", text or "")
    if not tokens:
        return set()
    capitalised = [t for t in tokens if t[0].isupper()]
    title_case = len(capitalised) / len(tokens) > 0.6
    names = set()
    for sentence in split_sentences(text) or [text]:
        words = re.findall(r"[A-Za-z][A-Za-z0-9&-]*", sentence)
        for position, word in enumerate(words):
            upper_count = sum(1 for ch in word if ch.isupper())
            mixed = upper_count >= 2 or (upper_count >= 1 and not word[0].isupper())
            if title_case:
                if mixed:
                    names.add(word)
            elif word[0].isupper() and (position > 0 or mixed):
                if word.lower() not in _STOPWORDS and len(word) > 2:
                    names.add(word)
    return names


def ungrounded_claims(claim_text, evidence_text):
    """Numbers and names in claim_text that never appear in evidence_text.

    The fact-check is deliberately literal: if a figure or a name is on screen or
    spoken, it has to be in the article the story is attributed to.
    """
    evidence_lower = (evidence_text or "").lower()
    missing = unsupported_quantities(claim_text, evidence_text)
    names = {n.lower() for n in _proper_noun_tokens(claim_text)}
    names.update(c for c in KNOWN_COMPANIES if contains_any(claim_text, [c]))
    for name in sorted(names):
        if not re.search(r"(?<![a-z0-9])" + re.escape(name) + r"(?![a-z0-9])", evidence_lower):
            missing.append(name)
    return missing
