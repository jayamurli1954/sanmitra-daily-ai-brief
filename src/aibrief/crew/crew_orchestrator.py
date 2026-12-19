"""
Crew Orchestrator - SanMitra AI News Wire

Produces today's episode JSON from a prompt in the approved format:

  1. If prompts/<date>.md already exists (the 11 PM nightly collector or a human
     editor wrote it), it is used. If it has fewer than 12 usable stories, the
     crew tops it up with verified stories about other events.
  2. Otherwise the crew harvests, fact-checks and writes prompts/<date>.md from
     the extracted article text.
  3. build_episode_from_prompt.py builds the episode from that prompt, so the
     source traceability gate always has a prompt to check against.

An episode has 8-10 news stories of about 40-55 seconds plus, when Hugging Face
has a strongly upvoted paper, one research story (under 10 minutes); with fewer
than 8 news stories, no episode is made.
Every subprocess result is checked, and the orchestrator never falls back to an
episode JSON that is already on disk, which could be yesterday's.
"""

from datetime import datetime, timedelta
import json
import logging
import os
import re
import shutil
import subprocess
import sys

from src.aibrief.story_memory_ledger import StoryMemoryLedger

from .fact_checker import MAX_EPISODE_STORIES, MIN_EPISODE_STORIES, SPARE_STORIES, FactChecker, is_research_desk
from .linkedin_publisher import LinkedInPublisher
from .news_harvester import NewsHarvester
from .prompt_writer import append_stories, write_prompt
from .story_rewriter import rewrite_prompt_stories
from .text_utils import IST, same_event

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("CrewOrchestrator")

DATA_DIR = os.path.join("src", "aibrief", "data")
ACTIVE_EPISODE = os.path.join(DATA_DIR, "active_episode.json")
AIRED_DIR = os.path.join(DATA_DIR, "aired")


def _run(args, description):
    logger.info(f"{description}: {' '.join(args)}")
    return subprocess.run([sys.executable] + args).returncode == 0


def prompt_story_headlines(prompt_path):
    """News headlines the builder will actually keep from this prompt (sourced,
    de-duplicated). The research story rides on top and does not count."""
    from build_episode_from_prompt import parse_markdown_prompt
    with open(prompt_path, "r", encoding="utf-8") as f:
        episode = parse_markdown_prompt(f.read())
    return [s["headline"] for s in episode.get("stories", []) if not is_research_desk(s.get("researchDesk"))]


def _build_episode(prompt_path, target_date):
    """Build the episode and return what was just written to active_episode.json.

    The video renders active_episode.json, so that file is the one checked; a
    date-named file left over from an earlier build proves nothing.
    """
    if os.path.exists(ACTIVE_EPISODE):
        os.remove(ACTIVE_EPISODE)
    if not _run(["build_episode_from_prompt.py", prompt_path], "Building episode from prompt"):
        logger.error("Episode build failed.")
        return None
    if not os.path.exists(ACTIVE_EPISODE):
        logger.error("Build finished but active_episode.json was not written.")
        return None
    with open(ACTIVE_EPISODE, "r", encoding="utf-8") as f:
        episode = json.load(f)
    if episode.get("date") != target_date:
        logger.error(f"Built episode is dated {episode.get('date')}, expected {target_date}; check the prompt's date line.")
        return None
    news_stories = [s for s in episode.get("stories", []) if not is_research_desk(s.get("research_desk") or s.get("researchDesk"))]
    if len(news_stories) < MIN_EPISODE_STORIES:
        logger.error(f"Built episode has {len(news_stories)} news stories (excluding research desk); at least {MIN_EPISODE_STORIES} are required.")
        return None
    return episode


def aired_headlines(target_date):
    """Headlines of an episode already uploaded for target_date (empty if none)."""
    path = os.path.join(AIRED_DIR, f"{target_date}.json")
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        return [s.get("headline", "") for s in json.load(f).get("stories", []) if s.get("headline")]


def save_aired_episode(target_date, episode_path=ACTIVE_EPISODE):
    """Copy what was uploaded to aired/<date>.json, the record Sunday's round-up and the
    research slot read. A second upload for the same date keeps the first one's stories
    too, so neither episode's stories come back in the round-up."""
    with open(episode_path, "r", encoding="utf-8") as f:
        episode = json.load(f)
    path = os.path.join(AIRED_DIR, f"{target_date}.json")
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            earlier = json.load(f).get("stories", [])
        have = {s.get("headline") for s in episode.get("stories", [])}
        episode["stories"] = episode.get("stories", []) + [s for s in earlier if s.get("headline") not in have]
    os.makedirs(AIRED_DIR, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(episode, f, ensure_ascii=False, indent=2)


def _set_aside_aired_prompt(prompt_path, target_date, aired, warnings):
    """A second run for a date that already has an upload must not build the same brief
    again (4 Nov 2026: the old 10:15 PM run and the new 7 PM run both made a 4 Nov
    episode, and the second reused the first's brief). When most of the brief's stories
    already aired, it is moved aside and the crew drafts a fresh one."""
    if not aired or not os.path.exists(prompt_path):
        return False
    headlines = prompt_story_headlines(prompt_path)
    repeats = [h for h in headlines if any(h == a or same_event(h, a) for a in aired)]
    if not headlines or len(repeats) * 2 < len(headlines):
        return False
    stamp = datetime.now(IST).strftime("%H%M")
    backup = os.path.join("out", "aibrief", "logs", f"prompt_{target_date}_already_aired_{stamp}.md")
    os.makedirs(os.path.dirname(backup), exist_ok=True)
    shutil.move(prompt_path, backup)
    note = (f"{len(repeats)} of {len(headlines)} stories in {prompt_path} already aired in today's earlier "
            f"episode; the brief was moved to {backup} and a fresh one drafted.")
    logger.warning(note)
    warnings.append(note)
    return True


def record_aired_stories(target_date, episode_path=ACTIVE_EPISODE):
    """Add the episode's stories to the 14-day ledger. Call only after a successful upload,
    so a failed run does not block its unaired stories for the next 7 days."""
    with open(episode_path, "r", encoding="utf-8") as f:
        episode = json.load(f)
    ledger = StoryMemoryLedger()
    already = {s.get("headline") for s in ledger.data.get("stories", []) if s.get("first_covered") == target_date}
    for story in episode.get("stories", []):
        if story.get("headline") in already:
            continue
        ledger.record_story(
            headline=story["headline"],
            companies=[],
            topics=[],
            country=story.get("region", "WORLD"),
            source_urls=[story.get("sourceUrl")] if story.get("sourceUrl") else [],
            impact_score=int(story.get("importanceScore", 80)),
            current_date_str=target_date,
        )


def write_qa_summary(target_date, episode, prompt_origin, rejections, warnings):
    """A one-page summary for the human skim before the video is made public."""
    os.makedirs(os.path.join("out", "aibrief"), exist_ok=True)
    path = os.path.join("out", "aibrief", f"qa_summary_{target_date}.md")
    lines = [f"# QA summary — {target_date}", "", f"Prompt: {prompt_origin}", ""]
    lines.append(f"## Stories ({len(episode.get('stories', []))})")
    for i, s in enumerate(episode.get("stories", []), 1):
        label = "company announcement" if s.get("sourceType") == "company" else "reporting"
        lines.append(f"{i}. [{s.get('region')}] {s.get('headline')}")
        lines.append(f"   - {s.get('source')} ({label}): {s.get('sourceUrl')}")
    if warnings:
        lines += ["", "## Warnings"] + [f"- {w}" for w in warnings]
    if rejections:
        lines += ["", f"## Rejected by fact-check ({len(rejections)})"]
        lines += [f"- {r['title'][:90]} — {r['reason']}" for r in rejections]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    logger.info(f"QA summary written: {path}")
    return path


def _crew_verify(target_date, max_stories, exclude_titles=()):
    harvester = NewsHarvester(target_date=target_date)
    candidates = harvester.harvest()
    fact_checker = FactChecker(target_date=target_date, fetch_article=harvester.fetch_article,
                               ledger=StoryMemoryLedger())
    # Stories from an episode already uploaded today count as repeats too.
    exclude = list(exclude_titles) + aired_headlines(target_date)
    verified = fact_checker.assemble_stories(candidates, max_stories=max_stories, exclude_titles=exclude)
    return verified, fact_checker.rejections


def _merge_editor_brief(editor_path, prompt_path, target_date, warnings):
    """Put the editor's own stories first; collector stories on the same event become "Also:" sources."""
    from .editor_brief import merge_editor_brief
    with open(editor_path, "r", encoding="utf-8") as f:
        editor_md = f.read()
    other_md = ""
    if os.path.exists(prompt_path):
        with open(prompt_path, "r", encoding="utf-8") as f:
            other_md = f.read()
        # Keep the collector's version for reference; the merged brief replaces it.
        backup = os.path.join("out", "aibrief", "logs", f"prompt_{target_date}_before_editor_merge.md")
        os.makedirs(os.path.dirname(backup), exist_ok=True)
        with open(backup, "w", encoding="utf-8") as f:
            f.write(other_md)
    merged, report = merge_editor_brief(editor_md, other_md, target_date, MAX_EPISODE_STORIES)
    with open(prompt_path, "w", encoding="utf-8") as f:
        f.write(merged)
    logger.info(f"Merged editor brief {editor_path}: {report['editor']} editor stories, "
                f"{report['added']} collector stories added, {len(report['duplicates'])} duplicates folded in, "
                f"{len(report['dropped_for_space'])} dropped for space; {report['total']} in total.")
    for dup, kept in report["duplicates"]:
        logger.info(f"  [DUPLICATE] {dup[:70]} -> same event as editor/kept story '{kept[:60]}'")
    warnings.append(f"Editor brief merged: {report['editor']} editor stories + {report['added']} others "
                    f"({len(report['duplicates'])} duplicates removed).")


def _append_research_story(prompt_path, target_date, story, weekly, warnings, label):
    from .editor_brief import parse_stories, render
    from .prompt_writer import render_story_sections

    with open(prompt_path, "r", encoding="utf-8") as f:
        stories = parse_stories(f.read())
    stories.append(parse_stories("\n".join(render_story_sections([story])))[0])
    with open(prompt_path, "w", encoding="utf-8") as f:
        f.write(render(stories, target_date, weekly=weekly))
    logger.info(f"{label} added: {story['title'][:70]}")
    warnings.append(f"{label} from Hugging Face Daily Papers: {story['title'][:70]}")


def _add_daily_paper(prompt_path, target_date, warnings):
    """Add the day's most upvoted Hugging Face paper on top of the news stories.

    Research rides as an 11th story (editor's decision, 2026-11-04, after viewers'
    searches showed most interest in the latest AI research), so it never takes a
    news story's place. The crew's own harvest leaves papers out for the same reason."""
    with open(prompt_path, "r", encoding="utf-8") as f:
        md = f.read()
    # Sunday's round-up gets the longer Research of the Week instead.
    if "arxiv.org/abs/" in md or "## Weekly Round-up" in md:
        return
    harvester = NewsHarvester(target_date=target_date)
    candidates = harvester.filter_candidates(harvester.fetch_daily_paper())
    if not candidates:
        return
    checker = FactChecker(target_date=target_date, fetch_article=harvester.fetch_article, ledger=StoryMemoryLedger())
    verified = checker.assemble_stories(candidates, max_stories=1, exclude_titles=aired_headlines(target_date))
    if not verified:
        logger.info(f"Daily paper not used: {checker.rejections}")
        return
    _append_research_story(prompt_path, target_date, verified[0], False, warnings, "Research Watch story")


def _aired_paper_ids(target_date, days=7):
    """arXiv ids of papers that aired in the days before target_date."""
    day = datetime.strptime(target_date, "%Y-%m-%d")
    ids = set()
    for n in range(1, days + 1):
        path = os.path.join(DATA_DIR, "aired", f"{(day - timedelta(days=n)):%Y-%m-%d}.json")
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                for s in json.load(f).get("stories", []):
                    ids.update(re.findall(r"arxiv\.org/abs/([\w.]+)", s.get("sourceUrl", "")))
    return ids


def _add_research_of_the_week(prompt_path, target_date, warnings):
    """Sunday's round-up closes with a longer explainer of the week's top paper:
    the most upvoted one Monday-Saturday that has not aired, else the most upvoted,
    told from its abstract, introduction and conclusion."""
    with open(prompt_path, "r", encoding="utf-8") as f:
        md = f.read()
    if "## Weekly Round-up" not in md or "arxiv.org/abs/" in md:
        return
    harvester = NewsHarvester(target_date=target_date)
    feature = harvester.fetch_week_paper(exclude_ids=_aired_paper_ids(target_date))
    if not feature:
        return
    _append_research_story(prompt_path, target_date, feature, True, warnings, "Research of the Week")


def run_autonomous_crew(target_date=None, force_visuals=False, replay_prompt=False):
    """Returns the built episode dict, or None if no trustworthy 8+ story episode could be made."""
    if not target_date:
        target_date = datetime.now(IST).strftime("%Y-%m-%d")

    logger.info("=" * 70)
    logger.info(f"AI NEWS WIRE CREW FOR: {target_date}")
    logger.info("=" * 70)

    prompt_path = os.path.join("prompts", f"{target_date}.md")
    rejections, warnings = [], []

    def give_up(reason):
        logger.error(reason)
        write_qa_summary(target_date, {"stories": []}, "none", rejections, [reason])
        return None

    if replay_prompt:
        if not os.path.isfile(prompt_path):
            return give_up(f"Archived prompt missing: {prompt_path}")
        prompt_origin = f"dry-run replay of {prompt_path}"
    else:
        _set_aside_aired_prompt(prompt_path, target_date, aired_headlines(target_date), warnings)

        editor_path = os.path.join("prompts", "editor", f"{target_date}.md")
        if os.path.exists(editor_path):
            _merge_editor_brief(editor_path, prompt_path, target_date, warnings)

        if os.path.exists(prompt_path):
            existing = prompt_story_headlines(prompt_path)
            prompt_origin = f"existing prompt {prompt_path} ({len(existing)} usable stories)"
            if len(existing) < MIN_EPISODE_STORIES:
                logger.warning(f"{prompt_path} has only {len(existing)} usable stories; topping up from the crew.")
                extra, rejections = _crew_verify(target_date, MAX_EPISODE_STORIES + SPARE_STORIES - len(existing),
                                                 exclude_titles=existing)
                if len(existing) + len(extra) < MIN_EPISODE_STORIES:
                    return give_up(f"Only {len(existing) + len(extra)} stories available "
                                   f"(prompt {len(existing)} + crew {len(extra)}); minimum is {MIN_EPISODE_STORIES}. No episode today.")
                append_stories(prompt_path, extra)
                prompt_origin += f", topped up with {len(extra)} crew-verified stories"
                warnings.append(f"The prompt had {len(existing)} stories; {len(extra)} were added by the crew.")
        else:
            verified, rejections = _crew_verify(target_date, MAX_EPISODE_STORIES + SPARE_STORIES)
            if len(verified) < MIN_EPISODE_STORIES:
                return give_up(f"Only {len(verified)} stories passed fact-checking (minimum {MIN_EPISODE_STORIES}). No episode today.")
            write_prompt(verified, target_date)
            prompt_origin = f"crew-drafted prompt {prompt_path}"

        # After the brief is complete, whoever wrote it, so a crew-drafted brief gets one too.
        try:
            _add_daily_paper(prompt_path, target_date, warnings)
            _add_research_of_the_week(prompt_path, target_date, warnings)
        except Exception as e:
            logger.warning(f"Research story skipped: {e}")

        # Anchors read our own words, not the outlets' sentences.
        warnings += rewrite_prompt_stories(prompt_path)

    episode = _build_episode(prompt_path, target_date)
    if not episode:
        return None

    # The downloader reads active_episode.json, so it runs after the first build;
    # the second build attaches the freshly downloaded stills to each story.
    downloader_args = ["download_daily_editorial_visuals.py", "--date", target_date]
    if force_visuals:
        downloader_args.append("--force")
    if not _run(downloader_args, "Downloading editorial visuals"):
        return give_up("Editorial visual validation failed.")
    episode = _build_episode(prompt_path, target_date)
    if not episode:
        return None

    from download_daily_editorial_visuals import load_visual_memory
    day_visuals = next((entry["assets"] for entry in load_visual_memory()["history"]
                        if entry["date"] == target_date), [])
    if len(day_visuals) != len(episode["stories"]):
        return give_up("Visual provenance is incomplete.")
    for story, asset in zip(episode["stories"], day_visuals):
        warnings.append(f"Hero for {story['headline']} — {asset['badge']}: {asset['url']}")

    write_qa_summary(target_date, episode, prompt_origin, rejections, warnings)

    deliverables = LinkedInPublisher(episode).publish_deliverables()
    logger.info(f"LinkedIn post: {deliverables.get('article')}")
    return episode


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="SanMitra Autonomous Crew Orchestrator")
    parser.add_argument("--date", type=str, help="Target broadcast date (YYYY-MM-DD)")
    parser.add_argument("--force-visuals", action="store_true", help="Force redownload of visual stills")
    args = parser.parse_args()
    sys.exit(0 if run_autonomous_crew(target_date=args.date, force_visuals=args.force_visuals) else 1)
