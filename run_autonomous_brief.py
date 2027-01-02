"""
Master Autonomous Production Pipeline - SanMitra AI News Wire v7.0
Executes the full end-to-end autonomous cycle with zero manual intervention:
  1. Multi-Agent News Gathering, Fact-Checking & Curation (Crew Architecture)
  2. Story-Specific Editorial Visual Sourcing (14-day anti-repetition memory)
  3. Dual-Anchor Edge TTS Voiceover Synthesis (-14 LUFS mastering)
  4. Timed SRT Subtitles & Remotion Burn-in Captions
  5. LinkedIn Executive Dispatch
  6. High-Contrast YouTube Thumbnails (A/B/C) with Algorithmic CTR Ranking
  7. Headless 1080p Remotion Video Rendering
  8. Automated YouTube Upload (Private by default) & Google Drive Backup
"""

import argparse
from datetime import datetime, timedelta, timezone
import json
import re
import os
import shutil
import subprocess
import sys

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
        sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    except Exception:
        pass


def run_step(cmd, description):
    print(f"\n[*] {description}...")
    print(f"    Command: {cmd}")
    res = subprocess.run(cmd, shell=True)
    if res.returncode != 0:
        print(f"[!] Warning/Error during '{description}' (Exit code: {res.returncode})")
        return False
    return True


def finish_article_only(date_str, active_file, record=True):
    """End a LinkedIn-only run: check the article exists, record its stories, back it up.
    record=False (--no-upload) is a test run that leaves the story memory and Drive alone."""
    article = os.path.join("out", "aibrief", f"linkedin_article_{date_str}.md")
    if not os.path.exists(article):
        print(f"[X] {article} was not written. Nothing recorded.")
        sys.exit(1)
    # The crew wrote the plain version; this replaces it with the article in the
    # editor's published format. If Claude cannot run, the plain one stays.
    try:
        from src.aibrief.write_linkedin_article import write_article
        with open(active_file, "r", encoding="utf-8") as f:
            ep = json.load(f)
        notes = write_article(ep)
        print("[+] LinkedIn article written in the published format.")
    except Exception as e:
        ep = None
        notes = [f"The LinkedIn article is the PLAIN version: Claude could not write the full one ({e})."]
    if ep:
        try:
            from src.aibrief.write_linkedin_cover import write_cover
            notes += write_cover(date_str, weekly=bool(ep.get("weekly")))
            print(f"[+] LinkedIn cover saved: {os.path.join('out', 'aibrief', f'linkedin_cover_{date_str}.png')}")
        except Exception as e:
            notes.append(f"There is NO COVER today: it could not be made ({e}).")
    for note in notes:
        print(f"[!] {note}")
    qa_path = os.path.join("out", "aibrief", f"qa_summary_{date_str}.md")
    if notes and os.path.exists(qa_path):
        with open(qa_path, "a", encoding="utf-8") as f:
            f.write("\n## LinkedIn article\n" + "".join(f"- {n}\n" for n in notes))
    if record:
        from src.aibrief.crew.crew_orchestrator import record_aired_stories, save_aired_episode
        save_aired_episode(date_str, active_file)
        record_aired_stories(date_str)
        gdrive_folder = os.environ.get("GDRIVE_FOLDER_ID", "")
        if gdrive_folder and os.path.exists("upload_to_gdrive.py"):
            run_step(f"python upload_to_gdrive.py --date {date_str} --folder-id {gdrive_folder} --article-only",
                     "Backing up the LinkedIn article to Google Drive")
    print(f"\n[+] LinkedIn article ready: {article} (no video: article-only run)")


def run_pipeline(date_str=None, privacy="private", upload_youtube=True, render_video=True, force_visuals=False,
                 publish_at=None, article_only=False):
    if not date_str:
        ist = timezone(timedelta(hours=5, minutes=30))
        date_str = datetime.now(ist).strftime("%Y-%m-%d")

    print("=" * 80)
    print("🎬 SANMITRA AI NEWS WIRE — FULLY AUTONOMOUS BROADCAST DESK")
    print(f"📅 Production Date: {date_str}")
    print(f"🔒 YouTube Privacy Mode: {privacy.upper()}")
    print("=" * 80)

    # 1. Multi-Agent Intelligence Gathering & Editorial Assembly
    from src.aibrief.crew import run_autonomous_crew
    ep = run_autonomous_crew(target_date=date_str, force_visuals=force_visuals, visuals=not article_only)
    if not ep:
        print("[X] Agent crew failed to assemble episode. Aborting pipeline.")
        sys.exit(1)

    active_file = os.path.join("src", "aibrief", "data", "active_episode.json")

    # 2. Source Traceability Gate
    if os.path.exists("validate_episode_sources.py"):
        ok_trace = run_step(f"python validate_episode_sources.py --date {date_str}", "Source Traceability Gate")
        if not ok_trace:
            print("[X] Source traceability validation failed. Halting before voice and video rendering.")
            sys.exit(1)

    # The daily video was retired on 1 Jan 2027: the nightly run writes the LinkedIn
    # article only. The stories are still recorded, or the next days would repeat
    # them and Sunday's round-up would have nothing to compare against.
    if article_only:
        finish_article_only(date_str, active_file, record=upload_youtube)
        return

    # 3. Audio Bed Verification
    if not os.path.exists("public/audio/aibrief_theme.wav"):
        run_step("python generate_aibrief_music.py", "Synthesizing Newsroom Theme Music Bed")

    # 4. Dual-Anchor Voiceover Synthesis (Christopher & Aria)
    ok_vo = run_step(f"python generate_aibrief_vo.py {active_file}", "Synthesizing Dual-Anchor Voiceover Audio")
    if not ok_vo:
        print("[X] Voiceover synthesis failed!")
        sys.exit(1)

    # 4b. Length check: under 10 minutes the episode looks like a Short.
    with open(os.path.join("src", "aibrief", "data", "timings.json"), "r", encoding="utf-8") as f:
        total_frames = sum(v.get("durationInFrames", 0) for v in json.load(f).values())
    # 8-9 stories of 50-60 seconds: aim for 7-10 minutes. Under 6 looks like a Short.
    if total_frames > 10 * 60 * 30:
        print(f"[!] Episode runs {total_frames / 30 / 60:.1f} minutes; the target is under 10.")
    if total_frames < 6 * 60 * 30:
        print(f"[X] Episode runs {total_frames / 30 / 60:.1f} minutes; at least 6 are required. Not rendering.")
        sys.exit(1)

    # 5. Timed SRT Subtitles & Remotion Captions
    if not run_step("python generate_subtitles.py", "Generating Timed Subtitles & Word Timestamps"):
        print("[X] Subtitle generation failed. Not publishing a video without captions.")
        sys.exit(1)

    # 5b. Evidence cards (datelines, name tags, stats, reported lines), timed to the words.
    # Not fatal: without them the episode renders as before.
    if not run_step("python generate_evidence_cards.py", "Building On-Screen Evidence Cards"):
        with open(os.path.join("src", "aibrief", "data", "evidence_cards.json"), "w", encoding="utf-8") as f:
            f.write("{}")

    # 6. Thumbnails Rendering & Algorithmic CTR Ranking
    os.makedirs(os.path.join("out", "aibrief"), exist_ok=True)
    thumb_path = f"out/aibrief/thumbnail_{date_str}.png"
    thumb_primary = "out/aibrief/thumbnail_primary.png"
    thumb_a = "out/aibrief/thumb_A.png"
    thumb_b = "out/aibrief/thumb_B.png"
    thumb_c = "out/aibrief/thumb_C.png"

    run_step(f"npx remotion still AIBriefThumbnailA {thumb_a}", "Rendering Thumbnail Variant A (Breaking Red)")
    run_step(f"npx remotion still AIBriefThumbnailB {thumb_b}", "Rendering Thumbnail Variant B (Exclusive Cyan)")
    run_step(f"npx remotion still AIBriefThumbnailC {thumb_c}", "Rendering Thumbnail Variant C (Critical Emerald)")

    try:
        from src.aibrief.thumbnail_ranker import rank_and_select_thumbnail
        candidates = [
            (thumb_a, "Variant A (Breaking Red)"),
            (thumb_b, "Variant B (Exclusive Cyan)"),
            (thumb_c, "Variant C (Critical Emerald)")
        ]
        rank_res = rank_and_select_thumbnail(candidates, output_primary_path=thumb_primary, date_alias_path=thumb_path)
        print(f"[+] AI Thumbnail Ranker Winner: {rank_res['winning_variant']} (Score: {rank_res['winning_score']}/100)")
    except Exception as e:
        print(f"[!] Thumbnail ranking notice: {e}. Fallback to Variant A.")
        if os.path.exists(thumb_a):
            shutil.copyfile(thumb_a, thumb_path)
            shutil.copyfile(thumb_a, thumb_primary)

    # 7. Render 1080p Master Video
    kw_slug = "Global_AI_Brief"
    try:
        stories = ep.get("stories", [])
        if stories:
            top_title = stories[0].get("headline", "")
            import re
            clean = re.sub(r'[^a-zA-Z0-9]+', '_', top_title).strip('_')[:40]
            if clean:
                kw_slug = clean
    except Exception:
        pass

    video_out = f"out/aibrief/AI_News_{date_str}_{kw_slug}.mp4"
    legacy_alias = f"out/aibrief/AI_Brief_{date_str}.mp4"

    if render_video:
        # Chunked: a single 20k+ frame render has crashed on the production PC.
        ok_render = run_step(f"python render_master.py {video_out}", f"Rendering 1080p Master Video -> {video_out}")
        if not ok_render:
            print("[X] Remotion render failed!")
            sys.exit(1)
        shutil.copyfile(video_out, legacy_alias)

    # 8. Automated YouTube Upload
    upload_failed = False
    if upload_youtube:
        video_id = None
        ok_yt = False
        if os.path.exists(video_out):
            print(f"\n[*] Uploading 1080p Broadcast to YouTube ({f'PRIVATE until {publish_at}' if publish_at else privacy.upper()})...")
            # Sunday's round-up goes to the Weekly playlist, every other episode to Daily.
            with open(active_file, "r", encoding="utf-8") as f:
                playlist = "weekly" if json.load(f).get("weekly") else "daily"
            cmd = (f"python upload_to_youtube.py --date {date_str} --video-file {video_out} --thumb-file {thumb_path} "
                   f"--privacy {privacy} --playlist {playlist}" + (f" --publish-at {publish_at}" if publish_at else ""))
            res = subprocess.run(cmd, shell=True, capture_output=True, text=True, encoding="utf-8", errors="replace")
            print(res.stdout + res.stderr)
            ok_yt = res.returncode == 0
            m = re.search(r"Video ID: (\S+)", res.stdout)
            video_id = m.group(1) if m else None
        if ok_yt:
            print("🎉 Video successfully uploaded to YouTube!")
            # Keep what actually aired; Sunday's weekly round-up is built from these.
            from src.aibrief.crew.crew_orchestrator import save_aired_episode
            save_aired_episode(date_str, active_file)
            if video_id:
                try:
                    from src.aibrief.generate_linkedin_article import build_linkedin_article
                    build_linkedin_article(video_url=f"https://youtu.be/{video_id}")
                except Exception as e:
                    print(f"[!] LinkedIn article link update failed: {e}")
            # The day's lead story as a vertical Short pointing to this episode.
            # A failed Short never fails the episode.
            if video_id:
                try:
                    from make_short import make_daily_short
                    make_daily_short(date_str, video_id, privacy=privacy, publish_at=publish_at)
                except Exception as e:
                    print(f"[!] Daily Short failed (episode unaffected): {e}")
            # Only aired stories count against the 7-day repeat window.
            from src.aibrief.crew.crew_orchestrator import record_aired_stories
            record_aired_stories(date_str)
        else:
            # Reported as a failed run (red in GitHub Actions, with an email),
            # after the Drive backup below has had its chance to run.
            upload_failed = True
            print("[X] YouTube upload FAILED. If the log shows 'invalid_grant', the YouTube token "
                  "has expired: publish the OAuth consent screen and refresh YOUTUBE_TOKEN_JSON.")
        qa_path = os.path.join("out", "aibrief", f"qa_summary_{date_str}.md")
        if os.path.exists(qa_path):
            with open(qa_path, "a", encoding="utf-8") as f:
                f.write(f"\nYouTube upload ({privacy}): {'OK' if ok_yt else 'FAILED'}\n")

    # 9. Google Drive Backup
    gdrive_folder = os.environ.get("GDRIVE_FOLDER_ID", "")
    if gdrive_folder and os.path.exists("upload_to_gdrive.py"):
        run_step(f"python upload_to_gdrive.py --folder-id {gdrive_folder}", "Syncing Deliverables to Google Drive")

    if upload_failed:
        sys.exit(1)

    print("\n" + "=" * 80)
    print("🏆 FULL AUTONOMOUS BROADCAST DESK EXECUTION COMPLETE!")
    print(f"📺 Channel: https://www.youtube.com/@SanMitraTechSolutions")
    print(f"💼 LinkedIn Post: out/aibrief/linkedin_post.txt")
    print(f"🖼️ YouTube Thumbnail: {thumb_primary}")
    print(f"📹 1080p Broadcast: {video_out}")
    print("=" * 80)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="SanMitra Autonomous Daily AI Brief Runner")
    parser.add_argument("--date", type=str, help="Target broadcast date (YYYY-MM-DD)")
    parser.add_argument("--privacy", type=str, default="private", choices=["private", "unlisted", "public"], help="YouTube visibility")
    parser.add_argument("--no-video", action="store_true", help="Skip video rendering")
    parser.add_argument("--no-upload", action="store_true", help="Skip YouTube upload")
    parser.add_argument("--article-only", action="store_true",
                        help="Write the LinkedIn article and record its stories; no voice, video or YouTube "
                             "(add --no-upload to test without recording)")
    parser.add_argument("--force-visuals", action="store_true", help="Force redownload of editorial visual stills")
    parser.add_argument("--publish-at-ist", type=str, metavar="HH:MM",
                        help="Upload as private and let YouTube make it public at this IST time on the broadcast date")
    args = parser.parse_args()

    publish_at = None
    if args.publish_at_ist:
        ist = timezone(timedelta(hours=5, minutes=30))
        day = args.date or datetime.now(ist).strftime("%Y-%m-%d")
        local = datetime.strptime(f"{day} {args.publish_at_ist}", "%Y-%m-%d %H:%M").replace(tzinfo=ist)
        if local <= datetime.now(ist):
            print(f"[*] --publish-at-ist {args.publish_at_ist} on {day} is in the past; publishing immediately on arrival.")
            publish_at = None
        else:
            publish_at = local.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    run_pipeline(
        date_str=args.date,
        privacy=args.privacy,
        upload_youtube=not args.no_upload,
        render_video=not args.no_video,
        force_visuals=args.force_visuals,
        publish_at=publish_at,
        article_only=args.article_only,
    )
