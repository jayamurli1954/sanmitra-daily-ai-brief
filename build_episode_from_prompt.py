"""
Master Prompt-to-Episode Parser for SanMitra AI News Wire v6.0.
Strictly implements broadcast newsroom architecture:
1. Never reads Markdown headings (#, ##, ###).
2. Strips all markdown syntax (**, *, _, [url], etc.) from narration.
3. Never speaks "Story 1", "Story 2", "Item 1", or "Headline 1".
4. Never reads source URLs or raw "Source: Reuters" aloud.
5. Deduplicates similar stories appearing in multiple sections.
6. Converts article format into natural Bloomberg/Reuters broadcast television narration.
7. Employs neutral anchor transitions ("Our lead story today.", "In China.", "Also today.").
8. Each story keeps enough sentences to carry a broadcast of at least five minutes.
9. Avoids repeating on-screen headline verbatim in the narration.
"""

import argparse
from datetime import datetime
import json
import os
import re
import sys

from validate_episode_sources import is_proper_article_url
from src.aibrief.crew.fact_checker import (
    FEATURE_DESK, FEATURE_MAX_SENTENCES, FEATURE_MAX_WORDS, MAX_EPISODE_STORIES, MIN_EPISODE_STORIES,
    STORY_MAX_SENTENCES, STORY_MAX_WORDS, is_research_desk,
)
from src.aibrief.crew.text_utils import is_election_story, not_single_news_story, same_story_in_episode, source_link_problem, split_sentences
from src.aibrief.paywall_detector import find_free_alternative, is_paywalled_url
from src.aibrief.source_authority import is_company_source, score_source
from src.aibrief.url_cleaner import clean_and_shorten_url

if sys.stdout.encoding != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass

# "Lead: yes" under a headline marks the day's lead story. It opens the episode
# and becomes the day's Short; the line itself is never spoken.
LEAD_LINE = re.compile(r"(?im)^\s*\*{0,2}Lead\*{0,2}\s*:\s*yes\b")


def is_metadata_line(line: str) -> bool:
    """Source, Also, Desk, and bare URLs are records. They are not narration."""
    stripped = line.strip()
    if not stripped:
        return True
    if re.match(r"^https?://", stripped, re.IGNORECASE):
        return True
    # Markdown separators between stories (---, ***, ___, or an em-dash rule)
    if re.fullmatch(r"[-—–*_\s]{3,}|[—–]", stripped):
        return True
    # Anchored to line start, handles bold (**Source:**, **Also:**, **Desk:**) and plain (Source:, Also:, Desk:)
    if re.match(r"^\s*\*{0,2}(?:Source|Also|Desk|Lead)\*{0,2}\s*:", stripped, re.IGNORECASE):
        lower = stripped.lower()
        if "desk:" in lower and len(stripped.split()) > 8:
            return False
        return True
    return False


def strip_unspoken_metadata(text: str) -> str:
    """Remove Desk / Source / Also labels and URLs from text that will be spoken."""
    if not text:
        return ""
    kept = []
    for line in re.split(r"\r?\n", text):
        stripped = line.strip()
        if not stripped or is_metadata_line(stripped):
            continue
        stripped = re.sub(
            r"(?i)^\s*\*{0,2}Desk\*{0,2}\s*:\s*(?:ChatGPT and Grok|Scraper)\b\s*",
            "",
            stripped,
        )
        stripped = re.sub(r"(?i)^\s*\*{0,2}(?:Source|Also)\*{0,2}\s*:\s*", "", stripped)
        if stripped.strip():
            kept.append(stripped.strip())
    text = " ".join(kept)
    text = re.sub(r"(?i)\bDesk:\s*(?:ChatGPT and Grok|Scraper)\b", " ", text)
    text = re.sub(r"https?://\S+", "", text)
    # Editor briefs tag stories "(Theme: ...)" / "(Themes: a; b)"; the 30 Oct episode read one aloud.
    text = re.sub(r"\s*\(\s*Themes?\s*:[^)]*\)", "", text, flags=re.IGNORECASE)
    return text


def clean_text_for_broadcast(text: str) -> str:
    """Removes markdown artifacts, symbols, and formatting."""
    if not text:
        return ""
    # Convert currency symbols for natural speech, with the currency word
    # AFTER the number (natural English order: "12 billion dollars", not
    # "dollars 12 billion"). Handles an optional magnitude word (billion/
    # million/trillion/crore/lakh) immediately following the number.
    _MAGNITUDE_WORDS = {
        "bn": "billion", "b": "billion", "billion": "billion",
        "mn": "million", "m": "million", "million": "million",
        "tn": "trillion", "t": "trillion", "trillion": "trillion",
        "k": "thousand", "thousand": "thousand",
        "cr": "crore", "crore": "crore",
        "lakh": "lakh", "lk": "lakh",
    }

    def _currency_to_words(match, word):
        number = match.group(1)
        raw_mag = (match.group(2) or "").lower()
        magnitude = _MAGNITUDE_WORDS.get(raw_mag, raw_mag)
        return f"{number} {magnitude} {word}".replace("  ", " ").strip() + " "

    _MAG_PATTERN = r'(?:(billion|million|trillion|crore|lakh|bn|mn|tn|cr|lk|[bmtk])\b)?'
    text = re.sub(
        rf'₹\s*([\d,.]+)\s*{_MAG_PATTERN}',
        lambda m: _currency_to_words(m, "rupees"),
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        rf'\$\s*([\d,.]+)\s*{_MAG_PATTERN}',
        lambda m: _currency_to_words(m, "dollars"),
        text,
        flags=re.IGNORECASE,
    )
    # Catch any remaining bare symbols (e.g. "$" with no attached number)
    text = text.replace('₹', ' rupees ')
    text = text.replace('$', ' dollars ')
    # Remove URLs
    text = re.sub(r'https?://\S+', '', text)
    # Remove markdown links [text](url) -> text
    text = re.sub(r'\[([^\]]+)\]\([^\)]+\)', r'\1', text)
    # Remove Story/Headline labels
    text = re.sub(r'(?i)\b(?:Story|Headline|Item)\s+\d+[:\-\s]*', '', text)
    # Remove Markdown headers (#, ##, ###)
    text = re.sub(r'#+\s*', '', text)
    # Remove bold/italics
    text = re.sub(r'[*_~`]{1,3}', '', text)
    # Remove bullets/symbols
    text = re.sub(r'[✓•👉📌🔹🌐🔴💬🔔💡—–]', ' ', text)
    # Clean whitespace
    text = re.sub(r'(?i)\bpasted text\b', '', text)
    text = re.sub(r'\s+', ' ', text).strip()
    return text

def deduplicate_stories(raw_stories: list) -> list:
    """Removes duplicate stories covering the same event across different regions."""
    unique_stories = []
    seen_signatures = []

    for story in raw_stories:
        head = story["headline"].lower()
        # Extract meaningful keywords (> 4 chars)
        words = set(re.findall(r'[a-z]{4,}', head))
        # Remove common filler words and generic financial/announcement terms
        words = words - {
            "launch", "formal", "major", "after", "takes", "center", "stage", "expands", "unveils",
            "billion", "million", "dollars", "dollar", "funding", "investment", "round", "secures",
            "raises", "plans", "announces", "first", "into", "with", "from", "their", "about",
            "open", "source", "sources", "model", "models", "system", "systems", "tech", "technology",
            "tools", "tool", "using", "based", "build", "builds", "building", "release", "releases"
        }
        
        # Same event under different wording ("Firmus pulls ASX float" /
        # "Firmus withdraws historic IPO") is caught by same_event(), and two
        # outlets' takes on one event by the names their bodies share.
        is_duplicate = any(same_story_in_episode(story, kept) for kept in unique_stories)
        for seen in seen_signatures:
            # Overlap threshold
            intersection = words & seen
            # Two shared words is not enough. "Meta" and "Muse" appear in
            # separate stories (research papers, and a hardware kit).
            if len(intersection) >= 3 or (len(words) > 0 and len(intersection) / len(words) > 0.5):
                is_duplicate = True
                break
        
        if not is_duplicate:
            unique_stories.append(story)
            if words:
                seen_signatures.append(words)

    return unique_stories

def format_broadcast_narration(idx: int, region: str, headline: str, body: str, prev_region: str = None,
                               desk: str = "") -> str:
    """Converts a raw news story into a calm, professional Bloomberg/Reuters broadcast delivery."""
    # Clean body of source attributions and the research-desk label.
    # Desk is stored on the episode. It is never spoken.
    cleaned_body = strip_unspoken_metadata(body)
    cleaned_body = re.sub(r'(?im)^\s*\*{0,2}(?:Source|Also)\*{0,2}\s*:[^\n]*', '', cleaned_body)
    cleaned_body = cleaned_body.replace("U.S.", "US")
    cleaned_body = clean_text_for_broadcast(cleaned_body)
    clean_head = clean_text_for_broadcast(headline)

    # Split into clean sentences
    raw_sentences = [s.strip() for s in re.split(r'(?<=[.!?])\s+', cleaned_body) if len(s.strip()) > 15]

    # Deduplicate body if it begins by repeating the exact headline
    filtered_sentences = []
    for s in raw_sentences:
        head_words = set(re.findall(r'[a-z]{4,}', clean_head.lower()))
        s_words = set(re.findall(r'[a-z]{4,}', s.lower()))
        # If sentence is virtually identical to headline, skip or rephrase
        if len(head_words) > 3 and len(s.split()) <= len(clean_head.split()) + 3 and len(head_words & s_words) / len(head_words) > 0.75:
            continue
        filtered_sentences.append(s)

    # About 140 words is 60 seconds at the anchors' pace (8-10 stories, under 10 minutes).
    # A sentence is added only if the story stays within ~140 words, so no story runs
    # much past a minute; the first sentence is always kept.
    # Sunday's Research of the Week runs about two minutes.
    feature = (desk or "").strip().lower() == FEATURE_DESK.lower()
    max_words = FEATURE_MAX_WORDS if feature else STORY_MAX_WORDS
    max_sentences = FEATURE_MAX_SENTENCES if feature else STORY_MAX_SENTENCES
    kept, words = [], 0
    for sentence in filtered_sentences:
        n = len(sentence.split())
        if kept and words + n > max_words + 10:
            break
        kept.append(sentence)
        words += n
        if len(kept) >= max_sentences or words >= max_words:
            break
    content = " ".join(kept) if kept else cleaned_body[:700]

    # Anchor transitions. Each is a sentence of its own, so the story text keeps
    # its capitalisation, and none claims a topic: the old rotation ("Expanding on
    # regulatory scrutiny,", "In enterprise infrastructure,") was read out before
    # stories about weather balloons and grocery prices.
    transition = ""
    if feature:
        transition = "And now, our research story of the week."
    elif is_research_desk(desk):
        transition = "From the research desk."
    elif idx == 1:
        transition = "Our lead story today."
    elif prev_region and region != prev_region:
        transition = {
            "USA": "Turning to the United States.",
            "CHINA": "In China.",
            "ASIA": "In Asia.",
            "INDIA": "Turning to India.",
        }.get(region, "Around the world.")
    else:
        transitions_pool = ["Also today.", "In other news.", "Next.", "Elsewhere."]
        transition = transitions_pool[(idx - 2) % len(transitions_pool)]

    # Combine transition and content
    narration = f"{transition} {content}"
    return clean_text_for_broadcast(narration)

def _line_url(chunk: str, src_match) -> str:
    """The link on a Source/Also line, or on the lines right after it."""
    url_match = re.search(r"https?://\S+", src_match.group(1))
    if not url_match:
        # Look for the URL on following lines if not on the Source line itself
        url_match = re.search(r"https?://\S+", chunk[src_match.end(): src_match.end() + 400])
    return url_match.group(0).rstrip(").,]>\"'") if url_match else ""


def extract_attribution(chunk: str) -> tuple:
    """Pull the outlet name and URL off a story block.

    Returns (source_names, source_url, research_desk). Never invents an outlet or a link.
    A missing Source: line comes back as an empty list so the traceability
    gate can reject the episode instead of printing a fake citation.
    """
    srcs = []
    source_url = ""
    # Anchored to line start, handles bold (**Source:**, **Also:**) and plain (Source:, Also:)
    # Requires a colon so "open-sources" or "resources" never match.
    # The first line whose link viewers can read wins: a subscription site or a
    # non-English page in "Source:" gives way to a free English "Also:" link.
    lines = list(re.finditer(r"(?im)^\s*\*{0,2}(?:Source|Also)\*{0,2}\s*:\s*(.+)$", chunk))
    for src_match in sorted(lines, key=lambda m: bool(source_link_problem(_line_url(chunk, m)))):
        raw_src = src_match.group(1).strip()
        source_url = _line_url(chunk, src_match)
        clean_src = re.sub(r"https?://\S+", "", raw_src)
        clean_src = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", clean_src)
        clean_src = re.sub(r"\[([^\]]+)\]", r"\1", clean_src)
        clean_src = re.sub(r"[*_`]+", "", clean_src)
        if "—" in clean_src:
            clean_src = clean_src.split("—")[0].strip()
        elif " - " in clean_src:
            clean_src = clean_src.split(" - ")[0].strip()
        clean_src = clean_src.replace("/", ",").strip(" -–—*()[]#")
        clean_src = re.sub(r"&#x[0-9a-fA-F]+;?", "", clean_src).strip(" -–—*()[]#")
        if not clean_src and source_url:
            clean_src = score_source(source_url)[2]
        if clean_src:
            srcs.append(clean_src)
        break

    if not source_url:
        url_line = re.search(r"(?m)^\s*(https?://\S+)\s*$", chunk)
        if url_line:
            source_url = url_line.group(1).rstrip(").,]>\"'")
    desk = ""
    desk_match = re.search(r"(?im)^\s*\*{0,2}Desk\*{0,2}\s*:\s*(.+?)(?:\*\*)?\s*$", chunk)
    if desk_match:
        desk = desk_match.group(1).strip()
    return srcs, source_url, desk


def parse_markdown_prompt(md_text: str) -> dict:
    lines = md_text.splitlines()

    # Detect date
    date_match = re.search(r"(\d{1,2})\s+([A-Za-z]+)\s+(20\d\d)", md_text)
    if date_match:
        day, month_str, year = date_match.groups()
        try:
            dt = datetime.strptime(f"{day} {month_str} {year}", "%d %B %Y")
            formatted_date = dt.strftime("%d %B %Y")
            iso_date = dt.strftime("%Y-%m-%d")
        except Exception:
            formatted_date = f"{day} {month_str} {year}"
            iso_date = datetime.now().strftime("%Y-%m-%d")
    else:
        dt = datetime.now()
        formatted_date = dt.strftime("%d %B %Y")
        iso_date = dt.strftime("%Y-%m-%d")

    # Check for regional sections (# WORLD, # USA, # CHINA, # ASIA, # INDIA)
    regional_matches = list(re.finditer(
        r"(?:^|\n)#+\s*(?:[🌍🇺🇸🇨🇳🌏🇮🇳\s]*)(WORLD|USA|CHINA|ASIA|INDIA)\s*(?:\n|$)",
        md_text,
        flags=re.IGNORECASE,
    ))
    
    candidate_stories = []

    if regional_matches:
        for i, match in enumerate(regional_matches):
            reg = match.group(1).upper()
            start_pos = match.end()
            end_pos = regional_matches[i + 1].start() if i + 1 < len(regional_matches) else len(md_text)
            
            # Truncate before Master Prompt, Takeaways, Recap if this is the last regional section
            reg_text = md_text[start_pos:end_pos]
            reg_text = re.split(r"(?:\n#+\s*(?:MASTER\s+PROMPT|TODAY'S\s+KEY|HEADLINES|TAKEAWAYS))", reg_text, flags=re.IGNORECASE)[0]

            # Split stories within this regional block by ###
            story_chunks = re.split(r"(?:^|\n)###\s+", reg_text)
            for chunk in story_chunks:
                chunk = chunk.strip()
                if not chunk or len(chunk) < 20:
                    continue
                
                chunk_lines = chunk.splitlines()
                raw_head = chunk_lines[0].strip()
                head_clean = clean_text_for_broadcast(raw_head)
                
                srcs, source_url, research_desk = extract_attribution(chunk)
                if not srcs or not is_proper_article_url(source_url):
                    print(f"[SKIP] No proper source for {head_clean[:70]!r}. Left out of the video.")
                    continue
                if source_link_problem(source_url) or is_paywalled_url(source_url):
                    alt = find_free_alternative(head_clean, original_url=source_url)
                    if alt and alt.get("url") and is_proper_article_url(alt.get("url")):
                        source_url = alt["url"]
                        srcs = [alt["source"]]
                    else:
                        print(f"[SKIP] No free English link / subscription paywall for {head_clean[:70]!r} "
                              f"({source_link_problem(source_url) or 'paywall'}). Left out of the video.")
                        continue
                source_url = clean_and_shorten_url(source_url)

                body_lines = [l for l in chunk_lines[1:] if not is_metadata_line(l)]
                body_clean = strip_unspoken_metadata(" ".join(body_lines))
                if not_single_news_story(raw_head, source_url):
                    print(f"[SKIP] Not a single news story ({not_single_news_story(raw_head, source_url)}): {head_clean[:70]!r}.")
                    continue
                if is_election_story(head_clean, body_clean):
                    print(f"[SKIP] Election news is not covered (YouTube blocks promotion): {head_clean[:70]!r}.")
                    continue

                if head_clean and body_clean:
                    candidate_stories.append({
                        "region": reg,
                        "headline": head_clean,
                        "body": body_clean,
                        "sources": srcs,
                        "source_url": source_url,
                        "research_desk": research_desk,
                        "lead": bool(LEAD_LINE.search(chunk)),
                    })

    # If no regional sections found, fall back to STORY \d+ blocks
    if not candidate_stories:
        story_pattern = re.compile(r"(?:^|\n)(?:#{1,4}\s*)?(?:STORY\s+(\d+)|Story\s+(\d+))\b", re.IGNORECASE)
        splits = [m.start() for m in story_pattern.finditer(md_text)]
        if splits:
            for idx in range(len(splits)):
                start = splits[idx]
                end = splits[idx + 1] if idx + 1 < len(splits) else len(md_text)
                raw = md_text[start:end]
                clean_block = re.split(r"(?:\n---|\n)(?:HEADLINES\s+RECAP|OUTRO|THUMBNAIL)", raw, flags=re.IGNORECASE)[0]
                
                first_lines = [
                    l.strip() for l in clean_block.splitlines()
                    if l.strip() and not l.upper().startswith("STORY") and not is_metadata_line(l)
                ]
                raw_head = first_lines[0] if first_lines else f"Global AI Development {idx + 1}"
                head_clean = clean_text_for_broadcast(raw_head)

                body_lines = first_lines[1:] if len(first_lines) > 1 else [head_clean]
                body_clean = strip_unspoken_metadata(" ".join(body_lines))
                srcs, source_url, research_desk = extract_attribution(clean_block)
                if not_single_news_story(raw_head, source_url):
                    print(f"[SKIP] Not a single news story ({not_single_news_story(raw_head, source_url)}): {head_clean[:70]!r}.")
                    continue
                if is_election_story(head_clean, body_clean):
                    print(f"[SKIP] Election news is not covered (YouTube blocks promotion): {head_clean[:70]!r}.")
                    continue
                if not srcs or not is_proper_article_url(source_url):
                    print(f"[SKIP] No proper source for {head_clean[:70]!r}. Left out of the video.")
                    continue
                if source_link_problem(source_url) or is_paywalled_url(source_url):
                    alt = find_free_alternative(head_clean, original_url=source_url)
                    if alt and alt.get("url") and is_proper_article_url(alt.get("url")):
                        source_url = alt["url"]
                        srcs = [alt["source"]]
                    else:
                        print(f"[SKIP] No free English link / subscription paywall for {head_clean[:70]!r} "
                              f"({source_link_problem(source_url) or 'paywall'}). Left out of the video.")
                        continue
                source_url = clean_and_shorten_url(source_url)

                candidate_stories.append({
                    "region": "WORLD" if idx == 0 else ("USA" if idx in [1, 2] else ("CHINA" if idx == 3 else ("ASIA" if idx == 4 else "INDIA"))),
                    "headline": head_clean,
                    "body": body_clean,
                    "sources": srcs,
                    "source_url": source_url,
                    "research_desk": research_desk,
                })

    # Deduplicate stories
    unique_stories = deduplicate_stories(candidate_stories)
    # The research story rides on top of the news stories, after them (10 + 1).
    research = [s for s in unique_stories if is_research_desk(s.get("research_desk"))]
    unique_stories = [s for s in unique_stories if s not in research]

    # Balance selection across bureaus (WORLD, USA, CHINA, ASIA, INDIA)
    by_region = {}
    for s in unique_stories:
        by_region.setdefault(s["region"], []).append(s)
    
    selected_stories = []
    # 1. The day's lead opens the episode, whatever its region. It is the story
    #    marked "Lead: yes" (the editor's first story, or the collector's/crew's
    #    top pick); without a mark, the first WORLD story leads as before.
    marked = [s for s in unique_stories if s.get("lead")]
    if marked:
        lead = marked[0]
        by_region[lead["region"]].remove(lead)
        selected_stories.append(lead)
    elif "WORLD" in by_region and by_region["WORLD"]:
        selected_stories.append(by_region["WORLD"].pop(0))
    # 2. USA Safety / Incident
    if "USA" in by_region and by_region["USA"]:
        selected_stories.append(by_region["USA"].pop(0))
    # 3. USA Regulation / Standards
    if "USA" in by_region and by_region["USA"]:
        selected_stories.append(by_region["USA"].pop(0))
    elif "WORLD" in by_region and by_region["WORLD"]:
        selected_stories.append(by_region["WORLD"].pop(0))
    # 4. CHINA Infrastructure / Compute
    if "CHINA" in by_region and by_region["CHINA"]:
        selected_stories.append(by_region["CHINA"].pop(0))
    # 5. ASIA Enterprise Adoption
    if "ASIA" in by_region and by_region["ASIA"]:
        selected_stories.append(by_region["ASIA"].pop(0))
    # 6. INDIA Sovereign Compute
    if "INDIA" in by_region and by_region["INDIA"]:
        selected_stories.append(by_region["INDIA"].pop(0))
    
    # Fill remaining slots from the brief: 8-10 stories of 50-55 seconds keep it under 10 minutes.
    for reg in ["WORLD", "USA", "CHINA", "ASIA", "INDIA"]:
        while len(selected_stories) < MAX_EPISODE_STORIES and reg in by_region and by_region[reg]:
            selected_stories.append(by_region[reg].pop(0))
    selected_stories += research[:1]

    # Load visual memory if present
    visual_mem_path = os.path.join("src", "aibrief", "data", "visual_memory.json")
    visual_memory_badges = {}
    if os.path.exists(visual_mem_path):
        try:
            with open(visual_mem_path, "r", encoding="utf-8") as vmf:
                vmd = json.load(vmf)
                for h in vmd.get("history", []):
                    if h.get("date") == iso_date:
                        for item in h.get("assets", []):
                            visual_memory_badges[item["filename"]] = item.get("badge")
        except Exception:
            pass

    stories = []
    transitions = []
    prev_reg = None

    for idx, s in enumerate(selected_stories, 1):
        reg = s["region"]
        head = s["headline"]
        body = s["body"]
        srcs = s["sources"]

        script = format_broadcast_narration(idx, reg, head, body, prev_reg, s.get("research_desk") or "")
        prev_reg = reg

        pans = [
            ("zoomIn", "panLeft", "zoomOut"),
            ("zoomOut", "panRight", "zoomIn"),
            ("panLeft", "zoomIn", "panRight"),
            ("panRight", "zoomOut", "panLeft")
        ][(idx - 1) % 4]

        # Determine domain of the story for contextual fallback cuts
        s_text = f"{head} {body}".lower()
        if any(k in s_text for k in ["chip", "semiconductor", "wafer", "soc", "hardware", "gpu", "nvidia", "amd", "bigendian", "veerai"]):
            domain_cuts = [
                ("aibrief/backgrounds/ai_chips.jpg", f"{reg} SILICON DIE • FABRICATION CLEANROOM"),
                ("aibrief/backgrounds/cloud_infrastructure.jpg", f"{reg} ACCELERATED COMPUTE • TENSOR CLUSTERS"),
                ("aibrief/assets/story4_quantum_qpu.jpg", f"{reg} MICROELECTRONICS R&D • PACKAGING FLOOR")
            ]
        elif any(k in s_text for k in ["defense", "military", "missile", "nato", "warhead", "cyber", "security", "threat", "targeting", "drone"]):
            domain_cuts = [
                ("aibrief/assets/story2_cyber_defense.jpg", f"{reg} DEFENSE OPERATIONS • AUTONOMOUS TARGETING"),
                ("aibrief/backgrounds/ai_security.jpg", f"{reg} CYBER THREAT OPERATIONS • RED-TEAM DESK"),
                ("aibrief/backgrounds/geopolitics.jpg", f"{reg} STRATEGIC THREAT INTELLIGENCE • NETWORK MONITOR")
            ]
        elif any(k in s_text for k in ["datacenter", "datacentre", "cloud", "bedrock", "inference", "power", "grid", "capacity"]):
            domain_cuts = [
                ("aibrief/backgrounds/cloud_infrastructure.jpg", f"{reg} HYPERSCALE DATACENTER • COMPUTE BACKBONE"),
                ("aibrief/assets/story6_datacenter_servers.jpg", f"{reg} HIGH-DENSITY RACKS • THERMAL MANAGEMENT"),
                ("aibrief/assets/story6_network_grid.jpg", f"{reg} ENTERPRISE CLOUD TELEMETRY • RUNTIME")
            ]
        elif any(k in s_text for k in ["agent", "model", "deepseek", "vista", "arc-agi", "benchmark", "research", "mit", "aleph alpha"]):
            domain_cuts = [
                ("aibrief/assets/story1_code_agents.jpg", f"{reg} FRONTIER AI RESEARCH • NEURAL HARNESS"),
                ("aibrief/backgrounds/ai_standards.jpg", f"{reg} AUTONOMOUS AGENT RUNTIME • EVALUATION HUD"),
                ("aibrief/assets/story3_neural_network.jpg", f"{reg} BENCHMARK VERIFICATION • SYSTEM TELEMETRY")
            ]
        elif any(k in s_text for k in ["glasses", "wearable", "privacy", "ban", "kill switch", "whistleblower", "hearing", "council"]):
            domain_cuts = [
                ("aibrief/backgrounds/global_policy.jpg", f"{reg} MUNICIPAL GOVERNANCE • REGULATORY REVIEW"),
                ("aibrief/assets/editorial/fin_tokyo_district.jpg", f"{reg} CIVIC ENGAGEMENT • STATUTORY SAFEGUARDS"),
                ("aibrief/backgrounds/ai_standards.jpg", f"{reg} STANDARDS VERIFICATION • ETHICS AUDIT")
            ]
        else:
            domain_cuts = [
                ("aibrief/assets/editorial/fin_tokyo_district.jpg", f"{reg} METROPOLITAN COMMERCE • CIVIC STRATEGY"),
                ("aibrief/backgrounds/cloud_infrastructure.jpg", f"{reg} SOVEREIGN INFRASTRUCTURE • DIGITAL FABRIC"),
                ("aibrief/assets/story6_network_grid.jpg", f"{reg} ENTERPRISE AUTOMATION BENCHMARK")
            ]

        # Check for fresh story-specific downloaded assets for this date (single hero visual)
        date_editorial_dir = os.path.join("public", "aibrief", "assets", "editorial", iso_date)
        f_cut1 = os.path.join(date_editorial_dir, f"s{idx}_cut1.jpg")

        if os.path.exists(f_cut1):
            hero_img = f"aibrief/assets/editorial/{iso_date}/s{idx}_cut1.jpg"
            hero_badge = visual_memory_badges.get(f"s{idx}_cut1.jpg", f"{reg} • SPECIAL REPORT")
        else:
            fallback_name = "default_ai_brain_ai.jpg" if idx % 2 == 1 else "default_ai_network.jpg"
            hero_img = f"aibrief/assets/fallbacks/{fallback_name}"
            hero_badge = f"{reg} • SPECIAL REPORT"

        visual_cuts = [
            {"image": hero_img, "badge": hero_badge, "panDirection": pans[0]}
        ]

        slug = re.sub(r"[^a-z0-9]+", "_", head.lower())[:32].strip("_")
        s_id = f"s{idx}_{slug}" if slug else f"story_{idx}"

        stories.append({
            "id": s_id,
            "region": reg,
            "category": f"{reg} Intelligence",
            "categoryTag": f"{reg} • SPECIAL REPORT",
            "headline": head,
            "subheadline": f"Source: {', '.join(srcs[:2])}",
            "importanceScore": 99 if idx == 1 else (95 if idx <= 3 else 90),
            "durationSeconds": max(int(len(script.split()) * 0.42), 24),
            "source": ", ".join(srcs[:2]),
            "sourceUrl": clean_and_shorten_url(s.get("source_url") or ""),
            "researchDesk": s.get("research_desk") or "",
            "script": script,
            # The story's own first sentence, not a line shared by every story.
            "whyThisMatters": next(iter(split_sentences(body)), "")[:220],
            "sourceType": "company" if is_company_source(s.get("source_url") or "") else "reporting",
            "keyPoints": [head[:80], srcs[0] if srcs else ""],
            "visualCuts": visual_cuts
        })

    # Transitions across regions
    regions_ordered = []
    for s in stories:
        r = s["region"]
        if not regions_ordered or regions_ordered[-1] != r:
            regions_ordered.append(r)

    for r in regions_ordered:
        if r != "WORLD":
            transitions.append({
                "id": f"transition_{r.lower()}",
                "region": r,
                "title": f"NEXT: {r} & REGIONAL STRATEGY",
                "display": f"NEXT: {r}",
                "durationSeconds": 2
            })

    # Recap checklist
    recap_items = [f"✓ {s['headline'][:48]}" for s in stories[:7]]
    # Sunday's brief is the week's round-up (weekly_roundup.py writes it).
    weekly = bool(re.search(r"(?im)^##\s*Weekly Round-up", md_text))
    recap_script = ("To recap this week's top stories. " if weekly else "To recap today's top stories. ")         + " ".join(s['headline'].rstrip(".") + "." for s in stories[:6])

    # Filter out research desk stories from the opening headlines
    news_stories = [s for s in stories if not is_research_desk(s.get("research_desk") or s.get("researchDesk"))]
    headline_lines = [s['headline'].rstrip(".") + "." for s in news_stories]

    lead_head = stories[0]['headline'] if stories else "Frontier Artificial Intelligence"
    intro_script = (
        f"This week in AI, the stories you may have missed: {lead_head}. "
        f"From the SanMitra Newsroom, this is the Weekly AI Round-up for the week ending {formatted_date}: "
        "important developments that did not make our daily briefs."
    ) if weekly else (
        f"From the SanMitra Newsroom, this is the Daily AI Brief for {formatted_date}. "
        "First, today's top headlines: "
        + " ".join(headline_lines)
        + " And now, the news in brief."
    )

    # Outro script
    outro_script = (
        ("Those were the week's important developments beyond the daily headlines. " if weekly else
         "Those were today's critical developments across global artificial intelligence. ") +
        "From our bureaus covering World, USA, China, Asia, and India, thank you for watching SanMitra AI News Wire. "
        "Subscribe now for daily institutional AI intelligence."
    )

    # Title & tags with clean word boundaries
    def clean_title_part(h: str, max_chars: int = 35) -> str:
        h = h.strip()
        if len(h) <= max_chars:
            return h
        return h[:max_chars].rsplit(" ", 1)[0].strip()

    top_heads = " | ".join([clean_title_part(s["headline"]) for s in stories[:3]])
    yt_title = (f"This Week in AI | {top_heads} | Weekly Round-up {formatted_date}" if weekly
                else f"{top_heads} | AI News {formatted_date}")

    episode = {
        "weekly": weekly,
        "date": iso_date,
        "formattedDate": formatted_date,
        "title": yt_title,
        "intro": {
            "durationSeconds": max(int(len(intro_script.split()) * 0.42), 20),
            "headline": "GLOBAL AI INTELLIGENCE WIRE",
            "subheadline": "SANMITRA NEWSROOM COMMAND CENTER",
            "script": clean_text_for_broadcast(intro_script),
            "headlines": [s['headline'] for s in news_stories]
        },
        "transitions": transitions,
        "stories": stories,
        "recap": {
            "durationSeconds": 12,
            "headline": "TODAY'S CRITICAL DEVELOPMENTS",
            "script": clean_text_for_broadcast(recap_script),
            "items": recap_items
        },
        "outro": {
            "durationSeconds": 12,
            "headline": "SANMITRA AI NEWS WIRE",
            "subheadline": "Daily Global AI Intelligence",
            "cta": "SUBSCRIBE FOR DAILY AI INTELLIGENCE",
            "bureaus": ["WORLD", "USA", "CHINA", "ASIA", "INDIA"],
            "script": clean_text_for_broadcast(outro_script)
        },
        "ticker": ["SanMitra AI News Wire v6.0"] + [s["headline"][:45] for s in stories],
        "thumbnail": {
            "date": formatted_date.upper(),
            "headline": (
                stories[0]["headline"].upper() if stories and len(stories[0]["headline"]) <= 45
                else stories[0]["headline"][:45].rsplit(" ", 1)[0].upper() if stories
                else "BIGGEST AI NEWS TODAY"
            ),
            "subheadline": "GLOBAL INTELLIGENCE BRIEFING",
            "storyHighlights": [
                (s["headline"][:36].rsplit(" ", 1)[0].upper() if len(s["headline"]) > 36 else s["headline"].upper())
                for s in stories[:4]
            ]
        },
        "youtubeMetadata": {
            "title": yt_title,
            "descriptionIntro": f"Daily institutional-grade AI intelligence from the SanMitra Newsroom covering {formatted_date}.",
            "tags": ["AI", "ArtificialIntelligence", "SuperIntelligence", "OpenAI", "DeepSeek", "TechNews", "SanMitra"]
        }
    }

    return episode

def main():
    parser = argparse.ArgumentParser(description="Build episode from markdown prompt")
    parser.add_argument("prompt_file", help="Path to markdown prompt file")
    parser.add_argument("--output", help="Optional output JSON path")
    args = parser.parse_args()

    if not os.path.exists(args.prompt_file):
        print(f"[X] Prompt file not found: {args.prompt_file}")
        sys.exit(1)

    with open(args.prompt_file, "r", encoding="utf-8") as f:
        md_text = f.read()

    episode = parse_markdown_prompt(md_text)
    if not episode.get("stories"):
        print("[X] No story had a proper source. The video was not updated.")
        sys.exit(1)
    date_str = episode["date"]

    data_dir = os.path.join("src", "aibrief", "data")
    os.makedirs(data_dir, exist_ok=True)

    out_path = args.output or os.path.join(data_dir, f"{date_str}.json")
    active_path = os.path.join(data_dir, "active_episode.json")

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(episode, f, indent=2, ensure_ascii=False)
    with open(active_path, "w", encoding="utf-8") as f:
        json.dump(episode, f, indent=2, ensure_ascii=False)

    print(f"[+] Successfully converted prompt into episode JSON:")
    print(f"    - Date: {date_str} ({episode['formattedDate']})")
    print(f"    - Stories: {len(episode['stories'])}")
    for i, s in enumerate(episode['stories'], 1):
        print(f"      {i}. [{s['region']}] {s['headline']}")
        print(f"         Narration: {s['script'][:80]}...")
    print(f"    - Output: {out_path} and {active_path}")

if __name__ == "__main__":
    main()
