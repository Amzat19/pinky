"""Record the live page to demo/pinky-demo.mp4. Every click is real; only captions and title cards are added.

    pip install playwright imageio-ffmpeg && python demo/record.py
"""
import asyncio
import base64
import subprocess
import tempfile
from pathlib import Path

import imageio_ffmpeg
from playwright.async_api import async_playwright

URL = "https://pinky-can6v.sprites.app"
OUT = Path(__file__).with_name("pinky-demo.mp4")
SETUP = """() => {
  document.documentElement.style.zoom = 1.5
  const cap = document.createElement('div'); cap.id = 'cap'
  cap.style.cssText = 'position:fixed;left:0;right:0;bottom:0;background:#16262c;color:#fff;font:600 25px/1.35 Figtree;padding:16px 40px;z-index:9;text-align:center;min-height:66px'
  const card = document.createElement('div'); card.id = 'card'
  card.style.cssText = 'position:fixed;inset:0;pointer-events:none;background:#16262c;color:#fff;z-index:10;display:flex;flex-direction:column;justify-content:center;padding:0 90px;font:500 25px/1.5 Figtree;transition:opacity .5s'
  document.body.append(cap, card); document.querySelector('main').style.paddingBottom = '260px'
  window.say = t => cap.textContent = t
  window.show = (a, b) => { card.innerHTML = '<div style="font:750 58px/1.08 Bricolage Grotesque;letter-spacing:-.02em;margin-bottom:22px"></div><div style="white-space:pre-line"></div>'
    card.children[0].textContent = a; card.children[1].textContent = b; card.style.opacity = 1 }
  window.hide = () => card.style.opacity = 0
  window.glide = (el, gap) => new Promise(done => { const z = 1.5, from = scrollY
    const to = Math.max(0, from + el.getBoundingClientRect().top - gap), t0 = performance.now()
    const step = t => { const k = Math.min(1, (t - t0) / 1100), e = k * k * (3 - 2 * k); scrollTo(0, from + (to - from) * e); k < 1 ? requestAnimationFrame(step) : done() }
    requestAnimationFrame(step) })
}"""


async def main():
    frames = []
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page(viewport={"width": 1920, "height": 1080})
        await page.goto(URL, wait_until="networkidle")
        await page.wait_for_selector(".knot")
        await page.evaluate(SETUP)
        await page.evaluate("show('“I’ll send that over tomorrow.”', 'You meant it. Then tomorrow happened.')")
        cdp = await page.context.new_cdp_session(page)

        async def keep(event):
            frames.append((event["metadata"]["timestamp"], base64.b64decode(event["data"])))
            await cdp.send("Page.screencastFrameAck", {"sessionId": event["sessionId"]})
        cdp.on("Page.screencastFrame", lambda e: asyncio.ensure_future(keep(e)))
        await cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 95, "maxWidth": 1920, "maxHeight": 1080})

        async def scene(caption, seconds, target=None, gap=70):
            await page.evaluate("t => say(t)", caption)
            if target:
                await page.evaluate("([s, g]) => glide([...document.querySelectorAll('.knot,aside section')].find(e => e.textContent.includes(s)), g)", [target, gap])
            await page.wait_for_timeout(int(seconds * 1000))

        await page.wait_for_timeout(4000)
        await page.evaluate("say('This is Pinky. It reads your email and finds the promises you made.'); hide()")
        await page.wait_for_timeout(5500)
        await scene("You promised a file. Pinky found it in Box and attached it to a draft reply.", 6.5, "volunteer rota")
        await scene("What only you know stays a gap. It does not make up news or excuses.", 5.5, "ring them")
        await scene("It keeps an eye on what is due next, and lets vague promises go.", 5.5, "Riverside")
        await scene("Kept promises are crossed off, with the message that proves it.", 5, "I'll call them now", 330)
        await scene("It can only write drafts. Let’s try to make it send.", 3, "It cannot send")
        await page.click("#send")
        await page.wait_for_function("document.querySelectorAll('#routes li').length >= 5", timeout=30000)
        await scene("Fly’s connector gateway refuses every way of sending. That is a policy, not a prompt.", 6.5)
        await scene("Try it with your own words.", 1, "Is that a promise?")
        await page.fill("#text", "")
        await page.type("#text", "Thanks for lunch! I'll return your ladder on Wednesday. Let's do it again some time.", delay=38)
        await page.click("#check")
        await page.wait_for_function("document.querySelectorAll('#found li').length >= 1", timeout=60000)
        await scene("One real promise with a date. One nice thought.", 5.5)
        await scene("It sleeps on a Fly Sprite, wakes every two hours, checks, and sleeps again.", 5.5, "Last times it woke up")
        await page.evaluate("show('Pinky', 'Keeps your promises. Never sends a thing.\\n\\npinky-can6v.sprites.app\\nBuilt on Fly.io Sprites with the AgentMail, Gemini and Box connectors.\\nEveryone in this mailbox is invented.')")
        await page.wait_for_timeout(5500)
        await page.evaluate("say('.')")
        await page.wait_for_timeout(300)
        await cdp.send("Page.stopScreencast")
        await browser.close()

    with tempfile.TemporaryDirectory() as folder:
        folder, listing = Path(folder), []
        for n, (stamp, data) in enumerate(frames):
            (folder / f"{n:05}.jpg").write_bytes(data)
            length = frames[n + 1][0] - stamp if n + 1 < len(frames) else 0.3
            listing.append(f"file '{n:05}.jpg'\nduration {max(length, 0.001):.4f}")
        (folder / "list.txt").write_text("\n".join(listing))
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "concat", "-i", folder / "list.txt",
                        "-vf", "fps=30,scale=1920:1080,format=yuv420p", "-c:v", "libx264", "-crf", "20", "-preset", "veryfast",
                        "-movflags", "+faststart", OUT], check=True)
    print(len(frames), "frames,", round(frames[-1][0] - frames[0][0]), "seconds,", OUT.stat().st_size // 1024, "KB")


asyncio.run(main())
