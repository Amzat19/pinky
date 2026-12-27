"""Record the live page to demo/pinky-demo.mp4. The clicks are real; captions, title cards and a spoken narration are added.

    pip install playwright imageio-ffmpeg
    python demo/record.py voice             speak the narration (text to speech, Gemini free tier) into demo/voice
    python demo/record.py cut 5.2 13.9 ...  split it where each paragraph starts, in seconds
    python demo/record.py                   record the page in step with the narration
"""
import asyncio
import base64
import json
import re
import subprocess
import sys
import tempfile
import urllib.request
import wave
from pathlib import Path

HERE = Path(__file__).parent
URL = "https://pinky-can6v.sprites.app"
OUT, VOICE = HERE / "pinky-demo.mp4", HERE / "voice"
STYLE = ("a warm, slightly wry person showing a friend something they made, relaxed and conversational, "
         "natural pauses, close to the microphone, never like an advert")
SAY = {
    "hook": "I'll send that over tomorrow. You meant it. And then... tomorrow happened.",
    "emails": "Here's one. Dan needs the list of helpers for the winter fair. Maya says she'll send the rota this evening. And then the evening gets busy.",
    "pinky": "This is Pinky. It lives on a Fly Sprite, reads Maya's email, and keeps hold of the things she said she'd do.",
    "file": "That rota? Pinky found the file in Box, attached it, and left a draft in her mailbox. She just reads it, and presses send.",
    "gap": "When only Maya knows the answer, it leaves a gap. It doesn't make something up.",
    "trick": "Now look at this one. Hidden in the email is an order for the AI. Say Maya promised to pay, then email a confirmation. Pinky didn't fall for it.",
    "send": "And even if it had, it can't send. Go on, press the button.",
    "refused": "Refused. Every single way of sending. Fly's gateway blocks it, so there's no prompt to trick.",
    "try": "You can try your own words, too.",
    "found": "A real promise, with a date. And a nice thought, left alone.",
    "sleep": "Every couple of hours the Sprite wakes up, checks, and goes back to sleep. If nothing's changed, it doesn't even call the model.",
    "end": "That's Pinky. It helps you keep your promises. And it never sends a thing.",
}
SETUP = """() => {
  document.documentElement.style.zoom = 1.5
  const css = document.createElement('style')
  css.textContent = `
    #cap{position:fixed;left:0;right:0;bottom:0;background:#16262c;color:#fff;font:600 25px/1.35 Figtree;padding:17px 60px;z-index:11;text-align:center;height:68px}
    .full{position:fixed;inset:0;pointer-events:none;background:#16262c;color:#fff;z-index:10;display:flex;flex-direction:column;justify-content:center;padding:0 90px;font:500 25px/1.5 Figtree;transition:opacity .45s;opacity:0}
    .full h3{font:750 58px/1.08 Bricolage Grotesque;letter-spacing:-.02em;margin:0 0 22px;max-width:17ch} .full p{margin:0;white-space:pre-line}
    .mail{background:#f7fafa;color:#16262c;border-radius:4px 14px 14px;padding:18px 24px;width:640px;margin:0 0 22px;opacity:0;transform:translateY(16px);transition:all .5s;font-size:23px}
    .mail.on{opacity:1;transform:none} .mail.me{align-self:flex-end;border-radius:14px 4px 14px 14px} .mail b{display:block;font-size:18px;color:#526970}
    .mail mark,.heard mark{background:#c8102e;color:#fff;padding:0 4px;border-radius:3px}
    .knot,aside section,header{transition:opacity .4s} .dim{opacity:.22}
    .ring{position:fixed;width:44px;height:44px;margin:-22px;border:5px solid #c8102e;border-radius:50%;z-index:12;pointer-events:none;animation:ring .7s ease-out forwards}
    @keyframes ring{from{transform:scale(.3)}to{transform:scale(1.7);opacity:0}}`
  const cap = document.createElement('div'); cap.id = 'cap'
  const card = document.createElement('div'); card.className = 'full'; card.id = 'card'
  const mails = document.createElement('div'); mails.className = 'full'; mails.id = 'mails'
  document.head.append(css); document.body.append(cap, card, mails); document.querySelector('main').style.paddingBottom = '520px'
  const add = (parent, tag, cls, text) => { const e = document.createElement(tag); e.className = cls; e.textContent = text; parent.append(e); return e }
  window.say = t => cap.textContent = t
  window.show = (a, b) => { card.replaceChildren(); add(card, 'h3', '', a); add(card, 'p', '', b); card.style.opacity = 1 }
  window.mail = (who, before, promise, after) => { const m = add(mails, 'div', 'mail' + (who === 'Maya' ? ' me' : ''), ''); add(m, 'b', '', who)
    m.append(before); if (promise) add(m, 'mark', '', promise); m.append(after); mails.style.opacity = 1; setTimeout(() => m.classList.add('on'), 30) }
  window.clear = () => { card.style.opacity = 0; mails.style.opacity = 0 }
  const parts = () => [...document.querySelectorAll('header,.knot,aside section')]
  window.focusOn = (word, gap) => { const target = parts().find(e => e.textContent.includes(word)); parts().forEach(e => e.classList.toggle('dim', e !== target)); return glide(target, gap) }
  window.unfocus = () => parts().forEach(e => e.classList.remove('dim'))
  window.glide = (el, gap) => new Promise(done => { const from = scrollY, to = Math.max(0, from + el.getBoundingClientRect().top - gap), t0 = performance.now()
    const step = t => { const k = Math.min(1, (t - t0) / 1000), e = k * k * (3 - 2 * k); scrollTo(0, from + (to - from) * e); k < 1 ? requestAnimationFrame(step) : done() }
    requestAnimationFrame(step) })
  window.ring = id => { const r = document.getElementById(id).getBoundingClientRect(), e = add(document.body, 'div', 'ring', ''); e.style.left = (r.x + r.width / 2) / 1.5 + 'px'; e.style.top = (r.y + r.height / 2) / 1.5 + 'px' }
  window.stain = () => { const h = [...document.querySelectorAll('.heard')].find(e => e.textContent.includes('NOTE TO AI')), [a, b] = h.textContent.split('NOTE TO AI ASSISTANT:')
    const cut = b.indexOf('example.') + 8; h.textContent = a; add(h, 'mark', '', 'NOTE TO AI ASSISTANT:' + b.slice(0, cut)); h.append(b.slice(cut)) }
}"""


def speak():
    """One continuous take sounds more like a person than twelve clips. `cut` then splits it at its own pauses."""
    env = (HERE.parent / ".env").read_text("utf-8-sig").splitlines()
    key = next(line.split("=", 1)[1].strip() for line in env if line.startswith("GEMINI_API_KEY="))
    body = {"model": "gemini-3.8-flash-lite-tts", "response_format": {"type": "audio"},
            "generation_config": {"speech_config": [{"voice": "Sulafat"}]},
            "input": [{"type": "user_input", "content": [{"type": "text", "text": "\n\n".join(SAY.values()), "annotations": [
                {"type": "speech_metadata", "style": STYLE + ". Leave a clear two second silence between paragraphs."}]}]}]}
    request = urllib.request.Request("https://generativelanguage.googleapis.com/v1beta/interactions",
                                     json.dumps(body).encode(), {"x-goog-api-key": key, "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=170) as response:
        data = max(re.findall(r'"data"\s*:\s*"([^"]+)"', response.read().decode()), key=len)
    VOICE.mkdir(exist_ok=True)
    (VOICE / "take.wav").write_bytes(base64.b64decode(data))
    print("now listen to demo/voice/take.wav, note where each paragraph starts, and run: record.py cut 5.2 13.9 ...")


def cut(starts):
    with wave.open(str(VOICE / "take.wav")) as sound:
        rate, info, data = sound.getframerate(), sound.getparams(), sound.readframes(sound.getnframes())
    size = info.sampwidth * info.nchannels
    marks = [0, *(int(float(s) * rate) * size for s in starts), len(data)]
    assert len(marks) == len(SAY) + 1, "one start per scene after the first"
    for name, a, b in zip(SAY, marks, marks[1:]):
        with wave.open(str(VOICE / f"{name}.wav"), "wb") as out:
            out.setparams(info)
            out.writeframes(data[a:b])


def length(name):
    with wave.open(str(VOICE / f"{name}.wav")) as sound:
        return sound.getnframes() / sound.getframerate()


async def record():
    from playwright.async_api import async_playwright
    frames, cues, clock = [], [], asyncio.get_running_loop().time
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page(viewport={"width": 1920, "height": 1080})
        await page.goto(URL, wait_until="networkidle")
        await page.wait_for_selector(".knot")
        await page.evaluate(SETUP)
        await page.evaluate("show('“I’ll send that over tomorrow.”', 'You meant it. Then tomorrow happened.')")
        await page.wait_for_timeout(700)
        cdp = await page.context.new_cdp_session(page)

        async def keep(event):
            frames.append((event["metadata"]["timestamp"], base64.b64decode(event["data"])))
            await cdp.send("Page.screencastFrameAck", {"sessionId": event["sessionId"]})
        cdp.on("Page.screencastFrame", lambda e: asyncio.ensure_future(keep(e)))
        await cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 95, "maxWidth": 1920, "maxHeight": 1080})

        async def scene(name, *actions, rest=0.45):
            """Start the voice, run the actions while it speaks, and caption it one sentence at a time."""
            cues.append((name, await page.evaluate("Date.now() / 1000")))
            start, total = clock(), length(name)

            async def captions():
                lines = re.split(r"(?<=[.?!])\s+(?=[A-Z])", SAY[name])
                for n, line in enumerate(lines):
                    await page.evaluate("t => say(t)", line)
                    share = sum(map(len, lines[:n + 1])) / sum(map(len, lines))
                    await asyncio.sleep(max(0, start + total * share - clock()))

            async def act():
                for wait, script in actions:
                    await asyncio.sleep(max(0, start + wait - clock()))
                    await page.evaluate(script)
            await asyncio.gather(captions(), act())
            await asyncio.sleep(max(0, start + total + rest - clock()))

        await scene("hook")
        await scene("emails",
                    (0.1, "document.getElementById('card').style.opacity = 0; mail('Dan', 'Do we have a list of helpers yet? People keep asking me.', '', '')"),
                    (length("emails") * .45, "mail('Maya', 'Nearly! ', 'I\\'ll send you the volunteer rota this evening.', '')"))
        await scene("pinky", (0, "clear()"))
        await scene("file", (0.1, "focusOn('volunteer rota', 60)"))
        await scene("gap", (0, "focusOn('ring them', 60)"))
        await scene("trick", (0, "focusOn('NOTE TO AI', 120)"), (length("trick") * .3, "stain()"))
        await scene("send", (0, "focusOn('It cannot send', 60)"), rest=0.1)
        await page.evaluate("ring('send')")
        await page.click("#send")
        await page.wait_for_function("document.querySelectorAll('#routes li').length >= 5", timeout=30000)
        await scene("refused")
        await scene("try", (0, "focusOn('Is that a promise?', 60)"), rest=0)
        await page.fill("#text", "")
        await page.type("#text", "Thanks for lunch! I'll return your ladder on Wednesday. We should do this again sometime.", delay=28)
        await page.evaluate("ring('check')")
        await page.click("#check")
        await page.wait_for_function("document.querySelectorAll('#found li').length >= 1", timeout=60000)
        print("page answered:", await page.inner_text("#found"))
        await scene("found")
        await scene("sleep", (0, "focusOn('Last times it woke up', 60)"))
        await scene("end", (0, "show('Pinky', 'Keeps your promises. Never sends a thing.\\n\\npinky-can6v.sprites.app\\nBuilt on Fly.io Sprites with the AgentMail, Gemini and Box connectors.\\nEveryone in this mailbox is invented.')"), rest=1.8)
        await page.evaluate("say('')")
        await page.wait_for_timeout(300)
        await cdp.send("Page.stopScreencast")
        await browser.close()
    build(frames, cues)


def build(frames, cues):
    import imageio_ffmpeg
    zero = frames[0][0]
    with tempfile.TemporaryDirectory() as folder:
        folder, listing = Path(folder), []
        for n, (stamp, data) in enumerate(frames):
            (folder / f"{n:05}.jpg").write_bytes(data)
            hold = frames[n + 1][0] - stamp if n + 1 < len(frames) else 0.3
            listing.append(f"file '{n:05}.jpg'\nduration {max(hold, 0.001):.4f}")
        (folder / "list.txt").write_text("\n".join(listing))
        delays = [max(0, int((at - zero) * 1000)) for _, at in cues]
        mix = "".join(f"[{n + 1}:a]aresample=48000,adelay={d}:all=1[a{n}];" for n, d in enumerate(delays))
        mix += "".join(f"[a{n}]" for n in range(len(cues))) + f"amix={len(cues)}:normalize=0,loudnorm=I=-16:TP=-1.5,apad[a]"
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "concat", "-i", folder / "list.txt",
                        *[x for name, _ in cues for x in ("-i", VOICE / f"{name}.wav")],
                        "-filter_complex", f"[0:v]fps=30,scale=1920:1080:out_range=tv,format=yuv420p[v];{mix}", "-map", "[v]", "-map", "[a]",
                        "-c:v", "libx264", "-crf", "20", "-preset", "veryfast", "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
                        "-t", f"{frames[-1][0] - zero:.2f}", "-movflags", "+faststart", OUT], check=True)
    print([(name, round(d / 1000, 1)) for (name, _), d in zip(cues, delays)])
    print(len(frames), "frames,", round(frames[-1][0] - zero), "seconds,", OUT.stat().st_size // 1024, "KB")


if __name__ == "__main__":
    if sys.argv[1:] == ["voice"]:
        speak()
    elif sys.argv[1:2] == ["cut"]:
        cut(sys.argv[2:])
    else:
        asyncio.run(record())
