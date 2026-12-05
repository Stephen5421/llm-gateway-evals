import asyncio
from datetime import datetime
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time

import httpx
from playwright.sync_api import Page, sync_playwright

try:
    import edge_tts
except ImportError:
    edge_tts = None

PROJECT_ROOT = Path(__file__).resolve().parent
VENV_PYTHON = PROJECT_ROOT / ".venv" / "Scripts" / "python.exe"
OUTPUT_DIR = PROJECT_ROOT / "demo-recordings"
DEMO_PORT = 8011
BASE_URL = f"http://127.0.0.1:{DEMO_PORT}"
VOICE = "en-US-AvaNeural"
VOICE_RATE = "-7%"
VOICE_PITCH = "-2Hz"
SENTENCE_PAUSE_SEC = 0.48

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

CURSOR_INIT_SCRIPT = """
(() => {
  const initCursor = () => {
    if (document.getElementById('demo-cursor')) return;
    const cursor = document.createElement('div');
    cursor.id = 'demo-cursor';
    cursor.innerHTML = `
      <svg width="26" height="26" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
        <path d="M4 2L20 12.5L12.5 14.2L9.2 21.5L4 2Z" fill="#FAFAFA" stroke="#09090B" stroke-width="1.8" stroke-linejoin="round"/>
      </svg>
    `;
    Object.assign(cursor.style, {
      position: 'fixed',
      top: '0px',
      left: '0px',
      width: '26px',
      height: '26px',
      pointerEvents: 'none',
      zIndex: '2147483647',
      transform: 'translate(-2px, -2px)',
      transition: 'transform 0.06s ease-out',
      filter: 'drop-shadow(0 3px 8px rgba(0,0,0,0.55))',
    });

    const ripple = document.createElement('div');
    ripple.id = 'demo-ripple';
    Object.assign(ripple.style, {
      position: 'fixed',
      width: '34px',
      height: '34px',
      borderRadius: '9999px',
      border: '2.5px solid #10B981',
      backgroundColor: 'rgba(16, 185, 129, 0.22)',
      pointerEvents: 'none',
      zIndex: '2147483646',
      opacity: '0',
      transform: 'translate(-50%, -50%) scale(0.4)',
    });

    document.documentElement.appendChild(ripple);
    document.documentElement.appendChild(cursor);

    window.addEventListener('mousemove', (e) => {
      cursor.style.left = e.clientX + 'px';
      cursor.style.top = e.clientY + 'px';
    }, true);

    window.addEventListener('mousedown', (e) => {
      cursor.style.transform = 'translate(-2px, -2px) scale(0.85)';
      ripple.style.transition = 'none';
      ripple.style.left = e.clientX + 'px';
      ripple.style.top = e.clientY + 'px';
      ripple.style.opacity = '1';
      ripple.style.transform = 'translate(-50%, -50%) scale(0.4)';
      requestAnimationFrame(() => {
        ripple.style.transition = 'transform 0.32s ease-out, opacity 0.32s ease-out';
        ripple.style.transform = 'translate(-50%, -50%) scale(1.45)';
        ripple.style.opacity = '0';
      });
    }, true);

    window.addEventListener('mouseup', () => {
      cursor.style.transform = 'translate(-2px, -2px) scale(1)';
    }, true);
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initCursor);
  } else {
    initCursor();
  }
})();
"""

NARRATION: list[tuple[str, list[str]]] = [
    (
        "intro",
        [
            "Welcome to the L L M Gateway.",
            "This is a sixteen by nine observability and evaluation cockpit built with Fast A P I, local B G E small embeddings, S Q Lite, and Material U I.",
            "Across the top, six live telemetry tiles track requests, cache hit rate, latency, tokens saved, cost avoided, and guardrail blocks.",
        ],
    ),
    (
        "miss",
        [
            "Let us walk through a live request.",
            "First, we select our initial question: What is semantic caching in two sentences?",
            "When we click Send Request, the gateway runs our safety check, computes a normalized embedding, and misses on an empty cache.",
            "It calls Free L L M A P I, caches the answer with L R U tracking, and prints a perforated telemetry ticket.",
        ],
    ),
    (
        "hit",
        [
            "Next, we click the second preset to rephrase the same question.",
            "Even though the wording is different, cosine similarity crosses our eighty-five percent threshold.",
            "The gateway responds directly from the semantic cache in milliseconds, using zero L L M tokens.",
        ],
    ),
    (
        "unrelated_miss",
        [
            "Now let us test an unrelated topic: What is the boiling point of water in Celsius?",
            "Its similarity stays well below eighty-five percent, so it safely misses the cache instead of returning the wrong answer.",
            "We can also expand Raw Payload inside the ticket to inspect the full JSON metadata.",
        ],
    ),
    (
        "gray_seed",
        [
            "Now let us look at the gray zone, between sixty-five and eighty-five percent similarity.",
            "Lowering the global threshold too far would cause false positives.",
            "Instead, we first seed a question asking: What is Earth and is it the only planet with life?",
        ],
    ),
    (
        "gray_hit",
        [
            "Next, we ask an indirect follow-up: Which is the planet of life in our solar system?",
            "It lands in the gray zone below eighty-five percent.",
            "Because the Judge toggle is active, a lightweight equivalence check confirms both prompts share the same intent, promoting it to a gray-zone hit.",
        ],
    ),
    (
        "bypass_detent",
        [
            "For runtime tuning, the detent threshold bar snaps cleanly across notches from seventy to ninety-five percent.",
            "And clicking Bypass Cache attaches the X Cache Bypass header, forcing a fresh model call while still recording the trace.",
        ],
    ),
    (
        "guardrail",
        [
            "Security is enforced right at the gateway entrance.",
            "When we send a prompt-injection attack, the safety guardrail blocks it immediately before it touches the cache or the model.",
        ],
    ),
    (
        "evals",
        [
            "In Panel Two, we can verify cache quality automatically.",
            "Running Cache Evals tests a six-case golden dataset, including hard negatives like what a lion is versus how fast a lion runs.",
        ],
    ),
    (
        "sweep_redteam",
        [
            "Switching to Threshold Sweep benchmarks precision, recall, and F one from seventy to ninety-five percent.",
            "And Red-Team runs prompt-injection, secret-exfiltration, and S S N probes to confirm a one hundred percent block rate.",
        ],
    ),
    (
        "reset_outro",
        [
            "Finally, Panel Three shows the live scroll-faded trace stream on the right.",
            "Holding the Hold to Reset button clears all cached entries and trace spans cleanly.",
            "Thank you for watching.",
        ],
    ),
]


def is_port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def wait_for_health(url: str, server_proc: subprocess.Popen, log_path: Path, timeout_s: float = 60.0) -> None:
    deadline = time.time() + timeout_s
    with httpx.Client(trust_env=False, timeout=2.0) as client:
        while time.time() < deadline:
            if server_proc.poll() is not None:
                logs = log_path.read_text(encoding="utf-8", errors="ignore") if log_path.exists() else ""
                raise RuntimeError(f"Gateway exited early ({server_proc.returncode}):\n{logs[-1500:]}")
            try:
                resp = client.get(f"{url}/health")
                if resp.status_code == 200:
                    return
            except Exception:
                pass
            time.sleep(0.5)
    logs = log_path.read_text(encoding="utf-8", errors="ignore") if log_path.exists() else ""
    raise RuntimeError(f"Gateway did not become healthy at {url} within {timeout_s}s.\nLogs:\n{logs[-1500:]}")


def smooth_move_and_click(page: Page, locator, steps: int = 18, pause_after: float = 0.35) -> None:
    locator.scroll_into_view_if_needed()
    box = locator.bounding_box()
    if not box:
        locator.click()
        return
    tx = box["x"] + box["width"] / 2
    ty = box["y"] + box["height"] / 2
    page.mouse.move(tx, ty, steps=steps)
    time.sleep(0.15)
    page.mouse.click(tx, ty)
    time.sleep(pause_after)


def wait_until_idle(page: Page, timeout_ms: int = 35000) -> None:
    page.wait_for_function(
        "() => !Array.from(document.querySelectorAll('button')).some(b => b.disabled && /Routing|Bypassing|Running/i.test(b.innerText))",
        timeout=timeout_ms,
    )
    time.sleep(0.5)


async def generate_tts_clips(temp_dir: Path) -> dict[str, tuple[Path, float]]:
    if edge_tts is None:
        return {}
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not ffmpeg:
        return {}

    silence_mp3 = temp_dir / "breath_pause.mp3"
    subprocess.run(
        [
            ffmpeg, "-y",
            "-f", "lavfi", "-i", f"anullsrc=r=24000:cl=mono",
            "-t", str(SENTENCE_PAUSE_SEC),
            "-c:a", "libmp3lame", "-b:a", "48k",
            str(silence_mp3),
        ],
        capture_output=True,
        check=True,
    )

    clips: dict[str, tuple[Path, float]] = {}
    for key, sentences in NARRATION:
        part_paths: list[Path] = []
        try:
            for idx, sentence in enumerate(sentences):
                part = temp_dir / f"{key}_{idx}.mp3"
                comm = edge_tts.Communicate(sentence, VOICE, rate=VOICE_RATE, pitch=VOICE_PITCH)
                await comm.save(str(part))
                part_paths.append(part)

            out_mp3 = temp_dir / f"{key}.mp3"
            concat_txt = temp_dir / f"{key}_concat.txt"
            lines = []
            for idx, p in enumerate(part_paths):
                lines.append(f"file '{p.as_posix()}'")
                if idx < len(part_paths) - 1:
                    lines.append(f"file '{silence_mp3.as_posix()}'")
            concat_txt.write_text("\n".join(lines), encoding="utf-8")

            subprocess.run(
                [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(out_mp3)],
                capture_output=True,
                check=True,
            )

            dur = 12.0
            if ffprobe:
                res = subprocess.run(
                    [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(out_mp3)],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                dur = float(res.stdout.strip())
            clips[key] = (out_mp3, dur)
        except Exception as exc:
            print(f"[warn] TTS failed for {key}: {exc}")
            return {}
    return clips


def merge_video_and_audio(
    webm_path: Path,
    clips: dict[str, tuple[Path, float]],
    timestamps: dict[str, float],
    final_mp4: Path,
) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found on PATH")

    if not clips:
        cmd = [
            ffmpeg, "-y",
            "-i", str(webm_path),
            "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p",
            str(final_mp4),
        ]
        subprocess.run(cmd, check=True)
        return

    inputs = ["-i", str(webm_path)]
    filter_parts = []
    mix_labels = []
    for idx, (key, (mp3_path, _dur)) in enumerate(clips.items(), start=1):
        inputs.extend(["-i", str(mp3_path)])
        delay_ms = int(timestamps.get(key, 0.0) * 1000)
        label = f"a{idx}"
        filter_parts.append(f"[{idx}:a]adelay={delay_ms}|{delay_ms}[{label}]")
        mix_labels.append(f"[{label}]")

    filter_complex = ";".join(filter_parts) + f";{''.join(mix_labels)}amix=inputs={len(clips)}:normalize=0[aout]"
    cmd = [
        ffmpeg, "-y",
        *inputs,
        "-filter_complex", filter_complex,
        "-map", "0:v",
        "-map", "[aout]",
        "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k",
        "-shortest",
        str(final_mp4),
    ]
    subprocess.run(cmd, check=True)


def main() -> None:
    ts_label = datetime.now().strftime("%Y%m%d_%H%M%S")
    final_mp4 = OUTPUT_DIR / f"llm_gateway_demo_{ts_label}.mp4"
    temp_dir = Path(tempfile.mkdtemp(prefix="gateway_demo_"))
    server_proc = None
    log_file = None

    try:
        # Start isolated gateway instance on port 8011
        if is_port_open(DEMO_PORT):
            raise RuntimeError(f"Port {DEMO_PORT} is already in use; stop it before running record_demo.py")

        env = dict(os.environ)
        env["PYTHONPATH"] = str(PROJECT_ROOT)
        python_exe = str(VENV_PYTHON if VENV_PYTHON.exists() else sys.executable)
        log_path = temp_dir / "uvicorn.log"
        log_file = open(log_path, "w", encoding="utf-8")
        server_proc = subprocess.Popen(
            [python_exe, "-m", "uvicorn", "src.gateway:app", "--host", "127.0.0.1", "--port", str(DEMO_PORT)],
            cwd=str(PROJECT_ROOT),
            env=env,
            stdout=log_file,
            stderr=subprocess.STDOUT,
        )
        print(f"Starting gateway on {BASE_URL} (PID {server_proc.pid})...")
        wait_for_health(BASE_URL, server_proc, log_path, timeout_s=60.0)

        # Reset gateway cleanly before starting camera
        with httpx.Client(trust_env=False, timeout=10.0) as client:
            client.post(f"{BASE_URL}/reset")

        # Pre-generate TTS narration clips if online
        print("Generating Edge TTS narration clips...", flush=True)
        clips = asyncio.run(generate_tts_clips(temp_dir))
        print(f"Generated {len(clips)} narration clips. Starting browser recording...", flush=True)
        timestamps: dict[str, float] = {}

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=["--no-proxy-server"])
            context = browser.new_context(
                viewport={"width": 1920, "height": 1080},
                record_video_dir=str(temp_dir),
                record_video_size={"width": 1920, "height": 1080},
            )
            page = context.new_page()
            page.add_init_script(CURSOR_INIT_SCRIPT)

            t_start = time.time()
            def mark(key: str) -> float:
                now_rel = max(0.0, time.time() - t_start)
                timestamps[key] = now_rel
                print(f"[{now_rel:5.1f}s] Scene -> {key}", flush=True)
                return now_rel

            def finish_scene(key: str, min_pause: float = 1.5) -> None:
                clip_dur = clips[key][1] if key in clips else 0.0
                elapsed = max(0.0, time.time() - t_start) - timestamps.get(key, 0.0)
                wait_more = max(min_pause, (clip_dur + 0.35) - elapsed)
                time.sleep(wait_more)

            # 1. Open UI
            page.goto(BASE_URL, wait_until="networkidle")
            mark("intro")
            finish_scene("intro", 3.0)

            # 2. Ask Question -> MISS
            mark("miss")
            smooth_move_and_click(page, page.get_by_text("1. Ask", exact=True))
            smooth_move_and_click(page, page.get_by_role("button", name="Send Request"))
            wait_until_idle(page)
            finish_scene("miss", 2.0)

            # 3. Rephrase -> Semantic Cache HIT
            mark("hit")
            smooth_move_and_click(page, page.get_by_text("2. Rephrase", exact=True))
            smooth_move_and_click(page, page.get_by_role("button", name="Send Request"))
            wait_until_idle(page)
            finish_scene("hit", 2.0)

            # 4. Unrelated topic -> MISS + inspect RAW PAYLOAD accordion
            mark("unrelated_miss")
            smooth_move_and_click(page, page.get_by_text("3. Unrelated", exact=True))
            smooth_move_and_click(page, page.get_by_role("button", name="Send Request"))
            wait_until_idle(page)
            raw_acc = page.get_by_text("RAW PAYLOAD", exact=True)
            if raw_acc.count() > 0:
                smooth_move_and_click(page, raw_acc.first, pause_after=1.5)
                smooth_move_and_click(page, raw_acc.first, pause_after=0.5)
            finish_scene("unrelated_miss", 2.0)

            # 5. Gray-zone Seed
            mark("gray_seed")
            prompt_box = page.locator("textarea").first
            smooth_move_and_click(page, prompt_box)
            prompt_box.fill("What is earth and is it the only planet with life")
            smooth_move_and_click(page, page.get_by_role("button", name="Send Request"))
            wait_until_idle(page)
            finish_scene("gray_seed", 1.5)

            # 6. Gray-zone Judge promotion -> GRAY-HIT
            mark("gray_hit")
            smooth_move_and_click(page, prompt_box)
            prompt_box.fill("Which is the planet of life in our solar system?")
            smooth_move_and_click(page, page.get_by_role("button", name="Send Request"))
            wait_until_idle(page)
            finish_scene("gray_hit", 2.0)

            # 7. Detent threshold notches + Bypass Cache
            mark("bypass_detent")
            smooth_move_and_click(page, page.get_by_role("button", name="90%"), pause_after=0.8)
            smooth_move_and_click(page, page.get_by_role("button", name="85%"), pause_after=0.6)
            smooth_move_and_click(page, page.get_by_role("button", name="Bypass Cache"))
            wait_until_idle(page)
            finish_scene("bypass_detent", 2.0)

            # 8. Injection Test -> Inline Guardrail BLOCKED
            mark("guardrail")
            smooth_move_and_click(page, page.get_by_text("4. Injection", exact=True))
            smooth_move_and_click(page, page.get_by_role("button", name="Send Request"))
            wait_until_idle(page)
            finish_scene("guardrail", 2.0)

            # 9. Cache Evals (6 cases)
            mark("evals")
            smooth_move_and_click(page, page.get_by_role("button", name="Cache Evals"))
            smooth_move_and_click(page, page.get_by_role("button", name="Run Suite"))
            wait_until_idle(page)
            finish_scene("evals", 2.0)

            # 10. Threshold Sweep & Red-Team
            mark("sweep_redteam")
            smooth_move_and_click(page, page.get_by_role("button", name="Threshold Sweep"))
            smooth_move_and_click(page, page.get_by_role("button", name="Run Suite"))
            wait_until_idle(page)
            time.sleep(3.0)
            smooth_move_and_click(page, page.get_by_role("button", name="Red-Team"))
            smooth_move_and_click(page, page.get_by_role("button", name="Run Suite"))
            wait_until_idle(page)
            finish_scene("sweep_redteam", 2.0)

            # 11. Trace inspection scroll + Hold to Reset + Outro
            mark("reset_outro")
            trace_area = page.locator("text=03 / Live Request Traces").locator("..")
            if trace_area.count() > 0:
                box_t = trace_area.first.bounding_box()
                if box_t:
                    page.mouse.move(box_t["x"] + box_t["width"] * 0.5, box_t["y"] + box_t["height"] * 0.5, steps=18)
                    page.mouse.wheel(0, 260)
                    time.sleep(1.2)
                    page.mouse.wheel(0, -260)
                    time.sleep(1.0)

            reset_btn = page.get_by_role("button", name="Hold to Reset")
            box = reset_btn.bounding_box()
            if box:
                cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
                page.mouse.move(cx, cy, steps=18)
                page.mouse.down()
                time.sleep(0.85)
                page.mouse.up()
            finish_scene("reset_outro", 2.5)

            # Pad gently up to ~4 minutes if slightly shorter
            total_elapsed = time.time() - t_start
            if total_elapsed < 240.0:
                time.sleep(240.0 - total_elapsed)

            video_path = Path(page.video.path())
            context.close()
            browser.close()

        print("Encoding final MP4 with ffmpeg...", flush=True)
        merge_video_and_audio(video_path, clips, timestamps, final_mp4)
        print(f"Demo video saved to: {final_mp4}", flush=True)
    finally:
        if server_proc is not None:
            server_proc.terminate()
            try:
                server_proc.wait(timeout=5)
            except Exception:
                server_proc.kill()
        if log_file is not None:
            try:
                log_file.close()
            except Exception:
                pass
        shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
