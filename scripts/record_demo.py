"""Automated Playwright screen-recording pipeline for Telecom Call Intelligence + cci.ai.

Boots both local apps (Streamlit dashboard on :8501 and cci.ai FastAPI demo in
DEMO_MOCK_ONLY=1 mode on :8001), drives a choreographed walkthrough with a
visible pointer cursor, click ripples, smooth scrolling, and chapter tracking,
then encodes web-ready MP4/WebM + poster + chapters.json into showcase_bundle/.

Usage:
    .venv/bin/python scripts/record_demo.py
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import requests
from playwright.sync_api import Locator, Page, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "showcase_raw"
BUNDLE_DIR = ROOT / "showcase_bundle"

STREAMLIT_PORT = 8501
CCI_PORT = 8001
STREAMLIT_URL = f"http://127.0.0.1:{STREAMLIT_PORT}"
CCI_URL = f"http://127.0.0.1:{CCI_PORT}"

VIEWPORT = {"width": 1440, "height": 900}

# Visible pointer cursor + expanding click ripple (headless Chromium hides OS cursor).
CURSOR_OVERLAY_JS = r"""
(() => {
  const MOUNT_ID = '__demo_cursor_layer';
  function mount() {
    if (!document.body || document.getElementById(MOUNT_ID)) return;
    const style = document.createElement('style');
    style.textContent = `
      #${MOUNT_ID} {
        position: fixed;
        inset: 0;
        pointer-events: none;
        z-index: 2147483647;
        overflow: hidden;
      }
      #__demo_cursor {
        position: fixed;
        top: 0;
        left: 0;
        width: 24px;
        height: 24px;
        transform: translate3d(-100px, -100px, 0);
        transition: transform 0.04s linear;
        filter: drop-shadow(0 2px 6px rgba(15, 23, 42, 0.35));
      }
      .__demo_ripple {
        position: fixed;
        width: 14px;
        height: 14px;
        margin-left: -7px;
        margin-top: -7px;
        border-radius: 999px;
        border: 2.5px solid #CD040B;
        background: rgba(205, 4, 11, 0.14);
        transform: scale(0.4);
        opacity: 0.95;
        animation: __demo_ripple_anim 520ms cubic-bezier(0.16, 1, 0.3, 1) forwards;
      }
      @keyframes __demo_ripple_anim {
        to {
          transform: scale(3.1);
          opacity: 0;
        }
      }
    `;
    document.head.appendChild(style);

    const layer = document.createElement('div');
    layer.id = MOUNT_ID;

    const cursor = document.createElement('div');
    cursor.id = '__demo_cursor';
    cursor.innerHTML = `<svg width="24" height="24" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
      <path d="M4.5 2.5L19.5 11.2L12.2 13.1L8.9 20.1L4.5 2.5Z" fill="#0F172A" stroke="#FFFFFF" stroke-width="1.8" stroke-linejoin="round"/>
    </svg>`;
    layer.appendChild(cursor);
    document.body.appendChild(layer);

    let lastX = window.__demoCursorX ?? 720;
    let lastY = window.__demoCursorY ?? 450;
    cursor.style.transform = `translate3d(${lastX}px, ${lastY}px, 0)`;

    window.addEventListener('mousemove', (e) => {
      lastX = e.clientX;
      lastY = e.clientY;
      window.__demoCursorX = lastX;
      window.__demoCursorY = lastY;
      cursor.style.transform = `translate3d(${lastX}px, ${lastY}px, 0)`;
    }, { passive: true, capture: true });

    window.addEventListener('mousedown', (e) => {
      const ripple = document.createElement('span');
      ripple.className = '__demo_ripple';
      ripple.style.left = `${e.clientX}px`;
      ripple.style.top = `${e.clientY}px`;
      layer.appendChild(ripple);
      window.setTimeout(() => ripple.remove(), 550);
    }, { passive: true, capture: true });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', mount, { once: true });
  } else {
    mount();
  }
})();
"""


def wait_for_health(url: str, label: str, timeout_s: float = 45.0) -> None:
    deadline = time.monotonic() + timeout_s
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        try:
            resp = requests.get(url, timeout=3)
            if 200 <= resp.status_code < 300:
                return
        except requests.RequestException as exc:
            last_err = exc
        time.sleep(0.5)
    raise RuntimeError(f"{label} did not become healthy at {url} within {timeout_s}s: {last_err}")


def start_servers() -> list[subprocess.Popen[bytes]]:
    procs: list[subprocess.Popen[bytes]] = []
    streamlit_cmd = [
        sys.executable,
        "-m",
        "streamlit",
        "run",
        "dashboard/app.py",
        "--server.port",
        str(STREAMLIT_PORT),
        "--server.address",
        "127.0.0.1",
        "--server.headless",
        "true",
        "--browser.gatherUsageStats",
        "false",
    ]
    cci_env = {**os.environ, "DEMO_MOCK_ONLY": "1"}
    cci_cmd = [
        sys.executable,
        "-m",
        "uvicorn",
        "demo.app:app",
        "--host",
        "127.0.0.1",
        "--port",
        str(CCI_PORT),
    ]
    print("Starting Streamlit dashboard on :8501 ...")
    procs.append(
        subprocess.Popen(
            streamlit_cmd,
            cwd=str(ROOT),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    )
    print("Starting cci.ai demo server (DEMO_MOCK_ONLY=1) on :8001 ...")
    procs.append(
        subprocess.Popen(
            cci_cmd,
            cwd=str(ROOT),
            env=cci_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    )
    wait_for_health(f"{STREAMLIT_URL}/_stcore/health", "Streamlit dashboard")
    wait_for_health(f"{CCI_URL}/health", "cci.ai demo server")
    print("Both servers are healthy.")
    return procs


def stop_servers(procs: list[subprocess.Popen[bytes]]) -> None:
    for proc in procs:
        if proc.poll() is None:
            proc.terminate()
    deadline = time.monotonic() + 5.0
    for proc in procs:
        while proc.poll() is None and time.monotonic() < deadline:
            time.sleep(0.1)
        if proc.poll() is None:
            proc.kill()


def smooth_scroll(page: Page, target_y: float, duration_ms: int = 1100) -> None:
    """Ease-in-out scroll on whichever visible container actually scrolls."""
    page.evaluate(
        """async ({ targetY, durationMs }) => {
          function findScroller() {
            const known = [
              document.querySelector('[data-testid="stMain"]'),
              document.querySelector('[data-testid="stAppViewContainer"]'),
              document.querySelector('section.main'),
              document.querySelector('.main'),
              document.scrollingElement,
              document.documentElement,
            ].filter(Boolean);
            for (const el of known) {
              if (el.scrollHeight > el.clientHeight + 20) return el;
            }
            // Fallback: find the largest scrollable container in the DOM.
            let best = document.scrollingElement || document.documentElement;
            let bestDelta = 0;
            for (const el of document.querySelectorAll('div, section, main')) {
              const s = getComputedStyle(el);
              if (s.overflowY !== 'auto' && s.overflowY !== 'scroll') continue;
              const delta = el.scrollHeight - el.clientHeight;
              if (delta > bestDelta) {
                bestDelta = delta;
                best = el;
              }
            }
            return best;
          }
          const scroller = findScroller();
          const startY = scroller.scrollTop;
          const clampedTarget = Math.max(0, Math.min(targetY, scroller.scrollHeight - scroller.clientHeight));
          const delta = clampedTarget - startY;
          if (Math.abs(delta) < 4) return;
          await new Promise((resolve) => {
            const t0 = performance.now();
            function tick(now) {
              const p = Math.min(1, (now - t0) / durationMs);
              const ease = p < 0.5 ? 4 * p * p * p : 1 - Math.pow(-2 * p + 2, 3) / 2;
              scroller.scrollTop = startY + delta * ease;
              if (p < 1) {
                requestAnimationFrame(tick);
              } else {
                resolve();
              }
            }
            requestAnimationFrame(tick);
          });
        }""",
        {"targetY": target_y, "durationMs": duration_ms},
    )
    page.wait_for_timeout(150)


def scroll_to_text(page: Page, text: str, offset_top: int = 80, duration_ms: int = 1000) -> bool:
    """Smoothly scroll the nearest scrollable ancestor so the visible matching heading sits near the top."""
    result = page.evaluate(
        """async ({ text, offsetTop, durationMs }) => {
          const upper = text.toUpperCase();
          const els = Array.from(document.querySelectorAll('h1,h2,h3,h4,div,p,span,section'));
          const match = els.find(el => {
            const r = el.getBoundingClientRect();
            if (r.width === 0 || r.height === 0) return false;
            const s = getComputedStyle(el);
            if (s.visibility === 'hidden' || s.display === 'none') return false;
            const t = (el.textContent || '').trim().toUpperCase();
            return el.children.length <= 2 && t.includes(upper) && t.length < 140;
          });
          if (!match) return false;

          let scroller = match.parentElement;
          while (scroller && scroller !== document.body && scroller !== document.documentElement) {
            const s = getComputedStyle(scroller);
            if ((s.overflowY === 'auto' || s.overflowY === 'scroll') && scroller.scrollHeight > scroller.clientHeight + 20) {
              break;
            }
            scroller = scroller.parentElement;
          }
          if (!scroller || scroller === document.body) {
            scroller = document.scrollingElement || document.documentElement;
          }

          const rect = match.getBoundingClientRect();
          const scrollerTop = (scroller === document.scrollingElement || scroller === document.documentElement)
            ? 0
            : scroller.getBoundingClientRect().top;
          const targetY = scroller.scrollTop + (rect.top - scrollerTop) - offsetTop;
          const clampedTarget = Math.max(0, Math.min(targetY, scroller.scrollHeight - scroller.clientHeight));
          const startY = scroller.scrollTop;
          const delta = clampedTarget - startY;
          if (Math.abs(delta) < 4) return true;

          await new Promise((resolve) => {
            const t0 = performance.now();
            function tick(now) {
              const p = Math.min(1, (now - t0) / durationMs);
              const ease = p < 0.5 ? 4 * p * p * p : 1 - Math.pow(-2 * p + 2, 3) / 2;
              scroller.scrollTop = startY + delta * ease;
              if (p < 1) {
                requestAnimationFrame(tick);
              } else {
                resolve();
              }
            }
            requestAnimationFrame(tick);
          });
          return true;
        }""",
        {"text": text, "offsetTop": offset_top, "durationMs": duration_ms},
    )
    page.wait_for_timeout(150)
    return bool(result)


def glide_to(page: Page, locator: Locator, steps: int = 24) -> tuple[float, float]:
    locator.scroll_into_view_if_needed()
    page.wait_for_timeout(180)
    box = locator.bounding_box()
    if box is None:
        raise RuntimeError("Target element has no bounding box")
    cx = box["x"] + box["width"] / 2
    cy = box["y"] + box["height"] / 2
    page.mouse.move(cx, cy, steps=steps)
    return cx, cy


def glide_and_click(page: Page, locator: Locator, steps: int = 24) -> None:
    cx, cy = glide_to(page, locator, steps=steps)
    page.wait_for_timeout(160)
    page.mouse.down()
    page.wait_for_timeout(90)
    page.mouse.up()
    page.wait_for_timeout(120)
    # Keep pointer parked at the clicked target.
    page.mouse.move(cx, cy, steps=1)


def force_reveals_visible(page: Page) -> None:
    page.evaluate(
        "document.querySelectorAll('.reveal').forEach(el => el.classList.add('is-visible'))"
    )


def ffprobe_duration(path: Path) -> float:
    ffprobe = shutil.which("ffprobe") or "/opt/homebrew/bin/ffprobe"
    out = subprocess.check_output(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        text=True,
    ).strip()
    return float(out)


def encode_bundle(
    raw_video: Path, trim_start: float, raw_chapters: list[dict[str, object]]
) -> None:
    ffmpeg = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"
    BUNDLE_DIR.mkdir(parents=True, exist_ok=True)

    mp4_path = BUNDLE_DIR / "telecom-cci-demo.mp4"
    webm_path = BUNDLE_DIR / "telecom-cci-demo.webm"
    poster_path = BUNDLE_DIR / "telecom-cci-poster.webp"
    chapters_path = BUNDLE_DIR / "chapters.json"

    ss_arg = f"{trim_start:.2f}"
    poster_ss = f"{trim_start + 0.6:.2f}"

    print(f"Encoding MP4 (trim start {ss_arg}s) ...")
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-ss",
            ss_arg,
            "-i",
            str(raw_video),
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            "26",
            "-preset",
            "medium",
            "-movflags",
            "+faststart",
            "-an",
            str(mp4_path),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    print(f"Encoding VP9 WebM (trim start {ss_arg}s) ...")
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-ss",
            ss_arg,
            "-i",
            str(raw_video),
            "-c:v",
            "libvpx-vp9",
            "-crf",
            "35",
            "-b:v",
            "0",
            "-row-mt",
            "1",
            "-an",
            str(webm_path),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    print(f"Extracting poster WebP at {poster_ss}s ...")
    poster_png = BUNDLE_DIR / ".poster_tmp.png"
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-ss",
            poster_ss,
            "-i",
            str(raw_video),
            "-frames:v",
            "1",
            str(poster_png),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    from PIL import Image

    with Image.open(poster_png) as img:
        img.save(poster_path, format="WEBP", quality=85, method=6)
    poster_png.unlink(missing_ok=True)

    duration = round(ffprobe_duration(mp4_path), 1)
    chapters = []
    for ch in raw_chapters:
        raw_t = float(ch["raw_time"])
        chapters.append(
            {
                "id": ch["id"],
                "label": ch["label"],
                "url": ch["url"],
                "product": ch["product"],
                "time": round(max(0.0, raw_t - trim_start), 1),
            }
        )

    payload = {
        "title": "Telecom Call Intelligence + cci.ai",
        "duration_seconds": duration,
        "viewport": VIEWPORT,
        "generated_at": time.strftime("%Y-%m-%d"),
        "chapters": chapters,
    }
    chapters_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    print("\nShowcase bundle ready:")
    for path in (mp4_path, webm_path, poster_path, chapters_path):
        size_mb = path.stat().st_size / (1024 * 1024)
        print(f"  {path.relative_to(ROOT)}  ({size_mb:.2f} MB)")
    print(f"\nDuration: {duration}s")
    for ch in chapters:
        print(f"  [{ch['time']:5.1f}s] {ch['label']}  ({ch['url']})")


def record_walkthrough() -> tuple[Path, float, list[dict[str, object]]]:
    if RAW_DIR.exists():
        shutil.rmtree(RAW_DIR)
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    raw_chapters: list[dict[str, object]] = []
    trim_start = 0.0

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            viewport=VIEWPORT,
            record_video_dir=str(RAW_DIR),
            record_video_size=VIEWPORT,
        )
        page = context.new_page()
        page.add_init_script(CURSOR_OVERLAY_JS)
        rec_t0 = time.monotonic()
        video = page.video

        def mark(ch_id: str, label: str, url: str, product: str) -> None:
            raw_chapters.append(
                {
                    "id": ch_id,
                    "label": label,
                    "url": url,
                    "product": product,
                    "raw_time": time.monotonic() - rec_t0,
                }
            )

        # Warm load Streamlit (trimmed out from final output)
        print("Recording: loading Streamlit dashboard ...")
        page.goto(f"{STREAMLIT_URL}/", wait_until="networkidle")
        page.wait_for_selector('[data-testid="stTabs"]', timeout=25000)
        page.wait_for_timeout(3200)
        smooth_scroll(page, 0, duration_ms=150)
        page.mouse.move(720, 420, steps=1)
        trim_start = time.monotonic() - rec_t0

        # Chapter 1: Cost Breakdown (Hero + Evidence)
        print("Chapter 1: Cost Breakdown")
        mark("cost-to-serve", "1. Cost Breakdown", "telecom-call-intelligence.streamlit.app", "tci")
        page.wait_for_timeout(1900)
        scroll_to_text(page, "1 — The Evidence", offset_top=40, duration_ms=950)
        page.wait_for_timeout(1700)

        # Chapter 2: Call Phase Breakdown Summary & Drill-Down
        print("Chapter 2: Call Phase Breakdown & Drill-Down")
        mark(
            "phase-breakdown",
            "2. Call Phase Breakdown",
            "telecom-call-intelligence.streamlit.app",
            "tci",
        )
        scroll_to_text(page, "Phase Cost Intelligence", offset_top=40, duration_ms=1050)
        page.wait_for_timeout(2400)
        scroll_to_text(page, "2 — Phase Drill-Down", offset_top=40, duration_ms=1050)
        page.wait_for_timeout(1600)
        glide_and_click(page, page.get_by_role("tab", name="Diagnosis"))
        page.wait_for_timeout(1500)
        smooth_scroll(page, 0, duration_ms=850)
        page.wait_for_timeout(300)

        # Chapter 3: Automation Strategy & Ranked Monthly Savings
        print("Chapter 3: Automation Strategy & Savings")
        mark(
            "automation-strategy",
            "3. Automation & Savings",
            "telecom-call-intelligence.streamlit.app",
            "tci",
        )
        glide_and_click(page, page.get_by_role("tab", name="Automation Strategy"))
        page.wait_for_timeout(1500)
        scroll_to_text(page, "4 — Which AI Agents to Build", offset_top=40, duration_ms=1050)
        page.wait_for_timeout(2000)
        scroll_to_text(page, "ROI Calculator", offset_top=40, duration_ms=850)
        page.wait_for_timeout(1500)
        smooth_scroll(page, 0, duration_ms=850)
        page.wait_for_timeout(300)

        # Chapter 4: Tokens Spent & Inference Cost (QA & Pipeline Health)
        print("Chapter 4: Tokens Spent & Inference Cost")
        mark("tokens-cost", "4. Tokens & Cost", "telecom-call-intelligence.streamlit.app", "tci")
        glide_and_click(page, page.get_by_role("tab", name="QA & Pipeline Health"))
        page.wait_for_timeout(2200)
        scroll_to_text(page, "Data Quality Gate", offset_top=40, duration_ms=950)
        page.wait_for_timeout(1700)

        # Chapter 5: KPIs Extracted (Scorecard vs Industry Benchmark + Agent Quality Signals)
        print("Chapter 5: KPIs Extracted")
        mark(
            "kpis-extracted", "5. KPIs Extracted", "telecom-call-intelligence.streamlit.app", "tci"
        )
        scroll_to_text(page, "KPI Scorecard", offset_top=40, duration_ms=950)
        page.wait_for_timeout(2300)
        scroll_to_text(page, "Agent Quality Signals", offset_top=40, duration_ms=950)
        page.wait_for_timeout(1700)

        # Chapter 6: cci.ai Live 6-Agent Run
        print("Chapter 6: cci.ai Live 6-Agent Run")
        page.goto(f"{CCI_URL}/", wait_until="networkidle")
        force_reveals_visible(page)
        mark("cci-live-run", "6. cci.ai 6-Agent Run", "cci.ai / live-demo", "cci")
        page.wait_for_timeout(1000)
        page.locator("#try-it").scroll_into_view_if_needed()
        page.wait_for_timeout(500)
        glide_and_click(page, page.locator("#btn-sample-toggle"))
        page.wait_for_timeout(450)
        glide_and_click(
            page, page.locator("#sample-menu button").filter(has_text="Billing Dispute")
        )
        page.wait_for_timeout(900)
        glide_and_click(page, page.locator("#btn-analyze"))
        page.wait_for_selector("#screen-pipeline:not(.hidden)", timeout=10000)
        page.wait_for_selector("#screen-results:not(.hidden)", timeout=30000)

        # Chapter 7: Phase & Automation Playbook
        print("Chapter 7: Phase & Automation Playbook")
        mark("cci-results", "7. Phase & Playbook", "cci.ai / results", "cci")
        page.wait_for_timeout(1400)
        page.locator("#tab-phase").scroll_into_view_if_needed()
        page.wait_for_timeout(1800)
        page.locator("#tab-btn-automation").scroll_into_view_if_needed()
        page.wait_for_timeout(400)
        glide_and_click(page, page.locator("#tab-btn-automation"))
        page.wait_for_timeout(1000)
        page.locator("#tab-automation").scroll_into_view_if_needed()
        page.wait_for_timeout(1800)

        # Chapter 8: Architecture & Measured Unit Cost
        print("Chapter 8: Architecture & Unit Cost")
        page.goto(f"{CCI_URL}/architecture", wait_until="networkidle")
        force_reveals_visible(page)
        mark("cci-architecture", "8. Architecture & Cost", "cci.ai / architecture", "cci")
        page.wait_for_timeout(1000)
        smooth_scroll(page, 500, duration_ms=1050)
        page.wait_for_timeout(1900)
        scroll_to_text(page, "Real inference cost", offset_top=70, duration_ms=900)
        page.wait_for_timeout(1900)

        context.close()
        raw_path = Path(video.path()) if video else next(RAW_DIR.glob("*.webm"))
        browser.close()

    return raw_path, trim_start, raw_chapters


def main() -> int:
    procs = start_servers()
    try:
        raw_video, trim_start, raw_chapters = record_walkthrough()
    finally:
        stop_servers(procs)
    encode_bundle(raw_video, trim_start, raw_chapters)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
