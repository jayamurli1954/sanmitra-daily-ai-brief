@echo off
REM ==============================================================================
REM SanMitra AI News Wire - 7:00 PM IST evening production on this PC
REM Collects the day's AI news, builds today's episode (8-10 stories, topping up
REM fact-checked stories), renders it, and uploads it to YouTube as PRIVATE with
REM a scheduled publish at 21:30 IST. YouTube makes it public; the PC can be off.
REM A late or catch-up run (the PC was asleep at 7 PM) cannot be ready by 9:30 PM:
REM   started 8 PM to midnight -> still builds TODAY's episode, public at 23:59 IST
REM                               (or on upload, if the upload finishes after that)
REM   started midnight to 5 AM -> builds YESTERDAY's episode if it never aired,
REM                               public on upload; otherwise does nothing
REM   started 5 AM to 7 PM     -> builds today's episode, public at 21:30 IST
REM A run never builds tomorrow's episode: on 27 Nov 2026 a 10:20 PM run claimed
REM 28 Nov instead of the unaired 27 Nov, and an episode built the night before
REM would miss the next day's news and make the next 7 PM run skip.
REM Only one production may run at a time: the runs share timings, audio and
REM metadata files, so a second run started alongside the first corrupts both.
REM ==============================================================================
cd /d "D:\MyProjects\Remotion Studio"
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1
if not exist "out\aibrief\logs" mkdir "out\aibrief\logs"

REM Refuse to start while another production is running (scheduled or started by hand).
powershell -NoProfile -Command "if (Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'python.exe' -and $_.CommandLine -match 'run_autonomous_brief|nightly_brief_collector|weekly_roundup' }) { exit 1 } else { exit 0 }"
if errorlevel 1 (
    echo %DATE% %TIME% run_nightly_production.bat skipped: another production run is already active >> "out\aibrief\logs\skipped_runs.log"
    exit /b 0
)

REM The aired check further down (after git pull) skips a date that already aired,
REM so between midnight and 5 AM an already-aired yesterday means nothing to do.
for /f %%i in ('powershell -NoProfile -Command "if ((Get-Date).Hour -lt 5) { (Get-Date).AddDays(-1).ToString('yyyy-MM-dd') } else { (Get-Date).ToString('yyyy-MM-dd') }"') do set EPISODE_DATE=%%i
REM 23:59 on yesterday's date is already past, so run_autonomous_brief publishes on upload.
for /f %%i in ('powershell -NoProfile -Command "$h = (Get-Date).Hour; if ($h -ge 5 -and $h -lt 20) { '21:30' } else { '23:59' }"') do set PUBLISH_AT=%%i
for /f %%i in ('powershell -NoProfile -Command "Get-Date -Format yyyy-MM-dd_HHmm"') do set RUNSTAMP=%%i
set LOG=out\aibrief\logs\nightly_%RUNSTAMP%.log

echo ====================================================================== >> "%LOG%"
echo PRODUCTION for %EPISODE_DATE% at %PUBLISH_AT% IST - started %DATE% %TIME% >> "%LOG%"
echo ====================================================================== >> "%LOG%"

REM Sync with GitHub, then see who holds %EPISODE_DATE%. Claims and releases are
REM empty commits ("episode claim <date> by cloud|PC", "episode release <date> by ...")
REM and git log lists the newest first, so the first match is the current holder.
REM The cloud (.github\workflows\cloud_fallback.yml) reads them the same way.
git pull --no-rebase --no-edit origin main >> "%LOG%" 2>&1
if errorlevel 1 (
    echo [!] GitHub synchronization failed; skipping local production. >> "%LOG%"
    exit /b 1
)
set "LAST_EVENT="
for /f "delims=" %%e in ('git log origin/main -200 --format^=%%s ^| findstr /C:"episode claim %EPISODE_DATE% by" /C:"episode release %EPISODE_DATE% by"') do if not defined LAST_EVENT set "LAST_EVENT=%%e"
if defined LAST_EVENT echo Latest claim or release for %EPISODE_DATE%: %LAST_EVENT% >> "%LOG%"

REM A current cloud claim means GitHub is producing the episode: stand down.
echo.%LAST_EVENT% | findstr /C:"episode claim %EPISODE_DATE% by cloud" >nul
if errorlevel 1 goto cloudnotholding
echo [i] GitHub Actions holds the claim for %EPISODE_DATE%: skipping local run. >> "%LOG%"
exit /b 0
:cloudnotholding

REM If the episode has already been aired / recorded, skip local run entirely
if exist "src\aibrief\data\aired\%EPISODE_DATE%.json" (
    echo [i] Episode %EPISODE_DATE% has already aired / recorded in src\aibrief\data\aired: skipping local run. >> "%LOG%"
    exit /b 0
)

REM Submit the 19:00 run to GitHub when the PC is awake. This also covers delayed cron.
REM The workflow rechecks the claim on main and shares concurrency with cron.
echo.%LAST_EVENT% | findstr /C:"episode claim %EPISODE_DATE% by PC" >nul
if not errorlevel 1 (
    echo [i] A PC claim already exists; skipping to prevent a second upload. >> "%LOG%"
    exit /b 0
)
echo.%LAST_EVENT% | findstr /C:"episode release %EPISODE_DATE% by cloud" >nul
if not errorlevel 1 goto reclaim
for /f %%i in ('powershell -NoProfile -Command "if ((Get-Date).TimeOfDay.TotalMinutes -lt 1230 -and (Get-Date).Hour -ge 5) { 1 } else { 0 }"') do set CLOUD_WINDOW=%%i
if "%CLOUD_WINDOW%"=="1" (
    gh workflow run cloud_fallback.yml --ref main -f date=%EPISODE_DATE% -f dry_run=false >> "%LOG%" 2>&1
    exit /b
)
:reclaim
git commit --allow-empty --only -m "Auto: episode claim %EPISODE_DATE% by PC [skip ci]" >> "%LOG%" 2>&1
if errorlevel 1 exit /b 1
set "PC_CLAIM="
for /f %%i in ('git rev-parse HEAD') do set PC_CLAIM=%%i
if not defined PC_CLAIM exit /b 1
git push origin %PC_CLAIM%:main >> "%LOG%" 2>&1
if errorlevel 1 (
    echo [!] Claim was not confirmed on GitHub; stopping this run. >> "%LOG%"
    git reset --soft %PC_CLAIM%~1 >> "%LOG%" 2>&1
    exit /b 1
)

REM 0. An editor's brief saved as prompts\%EPISODE_DATE%.md instead of prompts\editor\
REM    would be overwritten by the collector: move it into prompts\editor\ first.
python adopt_editor_brief.py --date %EPISODE_DATE% >> "%LOG%" 2>&1

REM 1. Sunday's episode is the week's round-up of stories that did not air Monday to
REM    Saturday. Any other day: collect the day's news into prompts\%EPISODE_DATE%.md
REM    (a short brief is not fatal: step 2 tops it up from the live harvest).
for /f %%i in ('powershell -NoProfile -Command "([datetime]'%EPISODE_DATE%').DayOfWeek"') do set EPISODE_DAY=%%i
if /i "%EPISODE_DAY%"=="Sunday" goto weekly
python nightly_brief_collector.py --date %EPISODE_DATE% >> "%LOG%" 2>&1
echo Collector exit code %ERRORLEVEL% >> "%LOG%"
goto produce
:weekly
python weekly_roundup.py --date %EPISODE_DATE% >> "%LOG%" 2>&1
echo Weekly round-up exit code %ERRORLEVEL% >> "%LOG%"
REM No unaired stories this week: fall back to the day's news.
if not exist "prompts\%EPISODE_DATE%.md" python nightly_brief_collector.py --date %EPISODE_DATE% >> "%LOG%" 2>&1
:produce

REM 2. Build, fact-check, voice, render and upload (private until %PUBLISH_AT% IST).
python run_autonomous_brief.py --date %EPISODE_DATE% --privacy private --publish-at-ist %PUBLISH_AT% >> "%LOG%" 2>&1
set RC=%ERRORLEVEL%

REM 3. Monday's "AI for Accountants" LinkedIn post from the week's episodes
REM    (writes only when the episode date is a Monday; never fails the run).
python weekly_finance_post.py --date %EPISODE_DATE% >> "%LOG%" 2>&1

REM A failed run that never aired hands the episode back, so a later cloud run
REM (GitHub often starts scheduled runs late) or a manual one can still produce it.
if %RC% neq 0 if not exist "src\aibrief\data\aired\%EPISODE_DATE%.json" (
    echo [!] Run failed before airing: releasing the claim for %EPISODE_DATE%. >> "%LOG%"
    git commit --allow-empty --only -m "Auto: episode release %EPISODE_DATE% by PC [skip ci]" >> "%LOG%" 2>&1
    git push origin main >> "%LOG%" 2>&1
)

if %RC% equ 0 (
    git config user.name "SanMitra Intelligence Bot"
    git config user.email "bot@sanmitratech.com"
    git add prompts/ src/aibrief/data/aired/ src/aibrief/data/visual_memory.json src/aibrief/data/story_memory_ledger.json >> "%LOG%" 2>&1
    git commit -m "Auto: episode memory for %EPISODE_DATE% (PC run) [skip ci]" >> "%LOG%" 2>&1
    git push origin main >> "%LOG%" 2>&1
)

echo Finished at %TIME% with exit code %RC%. >> "%LOG%"
exit /b %RC%
