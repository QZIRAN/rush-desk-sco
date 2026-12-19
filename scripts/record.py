"""Record the isolated Rush Desk viewport. No desktop capture or request logging."""
from hashlib import sha256
from pathlib import Path
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "http://127.0.0.1:8765"
ASSETS = {"/": "web/index.html", "/style.css": "web/style.css", "/app.js": "web/app.js"}
FILES = """ .gitattributes .github/workflows/ce.yml .gitignore LICENSE README.md
app/check.py app/decisions.py app/embedded.py app/sco.py app/server.py app/source.py app/weather.py
compose.yaml iris/Api.cls iris/RushOrders.cls iris/RushWeather.cls iris/State.cls scripts/launch.py
tests/test_policy.py web/app.js web/index.html web/style.css """.split()
PIN = "d2a9a911dffe25788c87eaeec64cc82fcbf33d02b23a14cc2251b194d6d3f825"
WIDTH, HEIGHT, STRIP, FPS = 1440, 840, 120, 8
LIMIT = 8 * 1024 * 1024 - 4096  # Leave room for a single-file ZIP header.
MOVIE = "Rush-Desk-CE.mp4"
# Fingerprints of reviewed application text for every decision point.
SCREENS = {
    "initial": "e8736bba20b6f350c8e115c6af4d58483d5feeda7cf6fe227ed2983f9793dd3c",
    "call": "d5e3f6ce77508b9d54fe19e4e7fd390e9b5f7993f539c52433fcb53a50cd72be",
    "linked": "641a63c9eae29148724964a1f26b5d099dd2c7314f2b24438c10344c4de5e289",
    "ginger": "7ef9c761593d713a197e1dc7a439d7848fc5682758b036c48c1a07d8ce8f7008",
    "boundary": "24c4df1c70cd63cedca44f9ec7852097121d4abd43d1befb03cf3e09019a030d",
    "time": "ef4a050c3d6cdd9a2d442ae17a024acaa445ae2f55cd5b69b44d2f034bbbaaa5",
    "empty": "51e236f962a9137b0f4a604bebd2e89fe67dd15707223e6297dc7e41dcae38b8",
    "watch": "8116be720c12d87dbeb34068f77e69a6b56e112a1e390ead64d7cd3a6a478ef1",
    "rh1": "17e2c5b7dc71a8f70429708ed5b95d7ed086e8462589867ad5e5cffc392eb637",
    "rh2": "696f40f21d2cefbb95066c230ab3cf0270209e24c2a86781e6a263057f56c29b",
    "rh3": "515a1efbea0cc980050a120d42e8033162b41582733e9602af87def2e93e85aa",
    "rh4": "8032efcc246134fa792b200411ac225ae92cc7edd9639b62641d07e9ada640e9",
    "rh5": "e539ab2b769b4b998130ef8659fbe7aa76e798fa9340eae81ed886b34e7a4c1b",
    "rh6": "659897ecfccbd5082c35f719aec97154a68b384c9de44c6ebd729c6f8b590d07",
    "rh7": "c78553d71265a6c616b726e49a3711a1843610950fbe19390bcd35b68ddd5010",
    "rh8": "234c5427666106b502a8e8c8da9f315409c2a60c109383fc01f578b9ce455e7f",
    "rh9": "ad74c3e1c0a8bfa12c722c1340e93d91e2250a8d5c0960a924c026377432b487",
    "rh10": "7428c4ec73dac47d36da5be3ecf66d0e7659b1b370438a3abb3c94efe28ea2df",
    "rh11": "9732e7598ff39ecb83ea1eae3c5980160af7cb536cfb88b80dbc1833f4cfbc6f"
}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def verify_source():
    files = {}
    for name in FILES:
        p = ROOT / name
        require(not p.is_symlink() and p.resolve().is_relative_to(ROOT), "unsafe source path")
        files[name] = sha256(p.read_bytes()).hexdigest()
    require(sha256(json.dumps(files, sort_keys=True).encode()).hexdigest() == PIN, "source changed")


def allowed(url, method):
    if not url.startswith(ORIGIN + "/"):
        return False
    path = url[len(ORIGIN):]
    if method == "POST":
        return bool(re.fullmatch(r"/api/weather/(?:[1-9]|10|11)", path))
    return method == "GET" and (path in ASSETS or path in ("/api/brief", "/api/weather")
                                or path in ("/api/lots?item=PART014", "/api/lots?item=PART004",
                                            "/api/lots?item=PART006", "/api/lots?item=PROD001"))


def fingerprint(text):
    # Multiple open lines within a PO can be returned in different SQL scan order.
    button = r"Check PART0[0-9]{2} · [0-9,]+ due"
    text = re.sub("(?:" + button + "){2,}", lambda m: "".join(sorted(
        re.findall(button, m[0]))), text)
    return sha256(" ".join(text.casefold().split()).encode()).hexdigest()


def checked_screen(page, name):
    require(page.url == ORIGIN + "/" and len(page.frames) == 1 and len(page.context.pages) == 1,
            "unexpected navigation")
    snap = page.evaluate("""() => ({
        text: document.body.textContent, item: document.querySelector('#item').value,
        dialog: document.querySelector('#detail').open,
        ok: document.querySelector('#error').hidden &&
            document.querySelector('#connection').classList.contains('up') &&
            !document.querySelector('img,video,canvas,object,embed,iframe,input,textarea,form')
    })""")
    key = fingerprint(snap["text"] + "|" + snap["item"] + "|" + str(snap["dialog"]))
    require(snap["ok"] and SCREENS.get(name) == key, "unapproved screen " + name)


def scenes(page, capture):
    def hold(key, seconds, section, caption):
        capture(key, seconds, section, caption)

    page.goto(ORIGIN + "/", wait_until="networkidle")
    page.locator("#connection.up").wait_for()
    page.locator(".supplier").first.hover()
    hold("initial", 5, "01   CALL", "Who should Sam call first on Monday? Cocoa Ridge owes 4,630 units.")
    page.locator(".supplier").first.click()
    page.locator("[data-item]").first.hover()
    hold("call", 5, "01   CALL", "Confirm the oldest missing receipt and check the item before picking.")
    page.locator("[data-item]").first.click()
    page.locator(".ready").wait_for()
    hold("linked", 4, "01   CALL", "The order opens its item in the lot picker. Check usable stock.")
    page.select_option("#item", "PART004")
    page.get_by_text("93 units", exact=True).wait_for()
    page.locator("#allLots").hover()
    hold("ginger", 4, "02   PICK", "Keep more than 21 days of shelf life for the gingerbread cookies.")
    page.click("#allLots")
    page.locator("#content .case").nth(5).evaluate("e => e.scrollIntoView({block:'center'})")
    hold("boundary", 6, "02   PICK", "Hold through January 1. Pick the 93 units expiring January 4.")
    page.click("#close")
    page.select_option("#item", "PART006")
    page.get_by_text("250 units", exact=True).wait_for()
    page.click("#allLots")
    page.locator("#content .case").nth(3).evaluate("e => e.scrollIntoView({block:'center'})")
    hold("time", 6, "02   PICK", "Same day, different times. Pick the 12:46 lot before the 12:48 lot.")
    page.click("#close")
    page.select_option("#item", "PROD001")
    page.get_by_text("Do not pick", exact=True).wait_for()
    hold("empty", 4, "02   PICK", "No stock for the finished basket. Pause picking and check replenishment.")
    page.select_option("#item", "PART004")
    page.get_by_text("93 units", exact=True).wait_for()
    page.locator("#advance").hover()
    hold("watch", 4, "03   WATCH", "Check outdoor humidity before releasing the next batch.")
    observations = [
        ("12:45", 3, "Humidity reaches 71%. Monitor the loading bay."),
        ("13:00", 5, "81% opens a real SCO issue. Inspect seals and isolate suspect cookies."),
        ("13:05", 3, "86% is still high. Continue work on the same issue."),
        ("13:08", 4, "A duplicate reading creates no additional ticket."),
        ("13:12", 5, "The 55% observation is stale. Keep the last valid reading of 86%."),
        ("13:15", 3, "70% is below the alert threshold but above the recovery threshold."),
        ("13:25", 5, "65% closes the incident. Check product condition before release."),
        ("13:40", 2, "62% confirms recovery."),
        ("14:00", 4, "A new surge to 79% opens a separate issue."),
        ("14:15", 3, "77% keeps the second incident open."),
        ("14:30", 6, "61% closes the second incident. Both episodes are resolved."),
    ]
    for i, (clock, seconds, caption) in enumerate(observations, 1):
        page.click("#advance")
        page.get_by_text("replay clock " + clock).wait_for()
        hold("rh" + str(i), seconds, "03   WATCH", caption)


def caption_band(section, title):
    from PIL import Image, ImageDraw, ImageFont
    base = Path("/usr/share/fonts/truetype/dejavu")
    bold = str(base / "DejaVuSans-Bold.ttf")
    normal = str(base / "DejaVuSans.ttf")
    band = Image.new("RGB", (WIDTH, STRIP), "#123736")
    draw = ImageDraw.Draw(band)
    draw.rectangle((0, 0, WIDTH, 4), "#ffa562")
    draw.text((44, 29), section, font=ImageFont.truetype(bold, 20), fill="#ffc48d")
    font = ImageFont.truetype(bold, 26)
    require(draw.textlength(title, font=font) <= WIDTH - 266, "caption width")
    draw.text((215, 23), title, font=font, fill="white")
    draw.text((215, 70), "Rush Desk   /   SCO Community Edition   /   Dec 11, 2026 snapshot   /   Synthetic outdoor weather",
              font=ImageFont.truetype(normal, 18), fill="#c3e2d9")
    return band.tobytes()


def validate_movie(size, frames, seconds):
    require(0 < size <= LIMIT, "size")
    require(frames == 81 * FPS and abs(81 - seconds) < 0.2, "duration")


def verify_output(folder, expected):
    film = folder / MOVIE
    require(not folder.is_symlink() and list(folder.iterdir()) == [film], "output directory")
    require(film.is_file() and not film.is_symlink() and film.stat().st_nlink == 1, "file")
    require(0 < film.stat().st_size <= LIMIT, "size")
    data = film.read_bytes()
    require(data[4:8] == b"ftyp" and sha256(data).hexdigest() == expected, "integrity")


def record(path):
    import imageio_ffmpeg as encoder
    from PIL import Image
    from playwright.sync_api import sync_playwright

    verify_source()
    assets, failed, posted, captured, reads = set(), [], [], [], []
    total = 0
    ff = encoder.get_ffmpeg_exe()
    args = [ff, "-loglevel", "error", "-nostdin", "-f", "rawvideo", "-pix_fmt", "rgb24",
            "-s", f"{WIDTH}x{HEIGHT+STRIP}", "-r", str(FPS), "-i", "-", "-an", "-map_metadata",
            "-1", "-c:v", "libx264", "-threads", "2", "-pix_fmt", "yuv420p", "-preset", "veryfast",
            "-crf", "16", "-maxrate", "480k", "-bufsize", "960k", "-movflags", "+faststart", str(path)]

    def gate(route):
        req = route.request
        if allowed(req.url, req.method):
            route.continue_()
        else:
            failed.append("route")
            route.abort()

    def verify_response(res):
        suffix = res.url[len(ORIGIN):]
        if not allowed(res.url, res.request.method):
            failed.append("origin")
        elif res.status != 200 and (suffix != "/api/lots?item=PROD001" or res.status != 404):
            failed.append("status")
        elif suffix in ASSETS:
            if res.body() != (ROOT / ASSETS[suffix]).read_bytes():
                failed.append("asset")
            assets.add(suffix)
        elif res.request.method == "POST":
            posted.append(suffix)
        else:
            reads.append(suffix)

    with sync_playwright() as pw:
        chrome = shutil.which("google-chrome")
        require(chrome and os.geteuid() != 0, "browser unavailable")
        browser = pw.chromium.launch(executable_path=chrome, headless=True, chromium_sandbox=True,
                                     args=["--disable-background-networking", "--disable-sync",
                                           "--disable-extensions", "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
        context = browser.new_context(viewport={"width": WIDTH, "height": HEIGHT}, locale="en-US",
                                      timezone_id="UTC", service_workers="block", accept_downloads=False)
        context.route("**/*", gate)
        def reject_socket(socket):
            failed.append("socket")
            socket.close()
        context.route_web_socket("**/*", reject_socket)
        page = context.new_page()
        page.on("popup", lambda _: failed.append("popup"))
        page.on("download", lambda _: failed.append("download"))
        page.on("response", verify_response)
        page.on("pageerror", lambda _: failed.append("script"))
        page.set_default_timeout(35000)
        process = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL)

        def capture(key, seconds, section, title):
            nonlocal total
            require(not failed and assets == set(ASSETS), "unexpected page or response")
            checked_screen(page, key)
            band = caption_band(section, title)
            start = time.monotonic()
            for frame in range(seconds * FPS):
                require(not failed and page.url == ORIGIN + "/", "unexpected navigation")
                image = page.screenshot(type="jpeg", quality=94, timeout=10000)
                checked_screen(page, key)
                with Image.open(io.BytesIO(image)) as shot:
                    require(shot.size == (WIDTH, HEIGHT), "dimensions")
                    process.stdin.write(shot.convert("RGB").tobytes())
                process.stdin.write(band)
                total += 1
                time.sleep(max(0, start + (frame+1)/FPS - time.monotonic()))
            captured.append(key)

        try:
            scenes(page, capture)
            require(not failed and captured == list(SCREENS) and len(captured) == 19, "incomplete capture")
            require(posted == ["/api/weather/" + str(i) for i in range(1, 12)], "missing interactions")
            require(reads == ["/api/brief", "/api/lots?item=PART004", "/api/weather"] +
                    ["/api/lots?item=" + code for code in
                     ("PART014", "PART004", "PART006", "PROD001", "PART004")], "missing reads")
        finally:
            process.stdin.close()
            browser.close()
            require(process.wait(timeout=35) == 0, "encoding")
    frames, seconds = encoder.count_frames_and_secs(str(path))
    require(frames == total, "frame count")
    validate_movie(path.stat().st_size, frames, seconds)
    print("PASS video frames", frames, "seconds", seconds)


def main():
    if sys.argv[1:] == ["--verify-source"]:
        verify_source()
        return
    require(sys.argv[1:] in (["--capture"], ["--verify-output"]) and os.environ.get("GITHUB_ACTIONS") == "true"
            and os.environ.get("GITHUB_REPOSITORY") == "QZIRAN/rush-desk-sco", "runner only")
    folder = Path(os.environ["RUNNER_TEMP"]) / "rush-result"
    if sys.argv[1:] == ["--verify-output"]:
        verify_output(folder, os.environ["EXPECTED_DIGEST"])
        print("PASS single reviewed MP4", (folder / MOVIE).stat().st_size, "bytes")
        return
    folder.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory() as temp:
        film = Path(temp) / MOVIE
        record(film)
        require(film.is_file() and not film.is_symlink(), "file")
        with (folder / MOVIE).open("xb") as dst:
            dst.write(film.read_bytes())
    digest = sha256((folder / MOVIE).read_bytes()).hexdigest()
    verify_output(folder, digest)
    print("PASS reviewed output SHA256", digest)


if __name__ == "__main__":
    try:
        main()
    except ValueError as exc:
        name = next((key for key in SCREENS if str(exc) == "unapproved screen " + key), None)
        print("STOP screen", name or "validation")
        sys.exit(1)
    except Exception:
        print("STOP recording failed a release check")
        sys.exit(1)
