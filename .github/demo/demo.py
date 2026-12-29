"""Capture a narrated walkthrough of a live synthetic ToolGate deployment."""
import json
import os
import re
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import sync_playwright, expect

OUT = Path(os.environ["DEMO_OUTPUT"])
OUT.mkdir(parents=True, exist_ok=True)
DURATION = 31
slides = []
font = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
mono = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
bold = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

def run(*args):
    return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT)

def gateway(code):
    return run("docker", "compose", "exec", "-T", "gateway", "python", "-c", code)

def demo():
    return run("docker", "compose", "exec", "-T", "gateway", "python", "-m", "gateway.demo")

def agent_code(code):
    return """import os
from gateway.identity import Identity, issue_token
from gateway.demo import call, request
token = issue_token(Identity("finance-agent", "finance-user"), os.environ["TOOLGATE_SIGNING_KEY"].encode())
""" + code

def wrap(draw, value, face, width):
    lines, line = [], ""
    for word in value.split():
        candidate = (line + " " + word).strip()
        if line and draw.textlength(candidate, font=face) > width:
            lines.append(line)
            line = word
        else:
            line = candidate
    return lines + [line]

def frame(title, caption, voice, page=None, terminal=None):
    number = len(slides) + 1
    image = Image.new("RGB", (1600, 1000), "#0b1220")
    draw = ImageDraw.Draw(image)
    title_font = ImageFont.truetype(bold, 34)
    caption_font = ImageFont.truetype(font, 26)
    draw.text((36, 16), f"ToolGate 1.0.0  |  {title}", fill="#e3efff", font=title_font)
    if page:
        screenshot = OUT / f"screen-{number:02}.png"
        page.screenshot(path=str(screenshot), animations="disabled")
        captured = Image.open(screenshot).convert("RGB")
        captured.thumbnail((1528, 794))
        image.paste(captured, ((1600 - captured.width) // 2, 64))
    else:
        draw.rounded_rectangle((36, 78, 1564, 839), radius=16, fill="#111e30", outline="#315272", width=2)
        term_font = ImageFont.truetype(mono, 25)
        y = 110
        for line in terminal.splitlines():
            for part in wrap(draw, line, term_font, 1450):
                draw.text((64, y), part, font=term_font, fill="#b9e8d1")
                y += 32
                if y > 815:
                    break
            if y > 815:
                break
    draw.rectangle((0, 858, 1600, 1000), fill="#142337")
    for i, line in enumerate(wrap(draw, caption, caption_font, 1480)):
        draw.text((36, 876 + i * 35), line, font=caption_font, fill="#ecf5ff")
    draw.text((1485, 965), f"{number:02}/10", fill="#83bde7", font=ImageFont.truetype(mono, 20))
    filename = OUT / f"frame-{number:02}.png"
    image.save(filename)
    audio = OUT / f"voice-{number:02}.wav"
    subprocess.run(["espeak-ng", "-v", "en", "-s", "142", "-w", str(audio), voice], check=True)
    clip = OUT / f"clip-{number:02}.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-loop", "1", "-framerate", "12",
                    "-i", str(filename), "-i", str(audio), "-af", "apad", "-t", str(DURATION),
                    "-c:v", "libx264", "-preset", "fast", "-crf", "22", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-ar", "44100", str(clip)], check=True)
    slides.append(clip)

def nav(page, section):
    page.locator(f'[data-page="{section}"]').click()

def check_call(path):
    return gateway(agent_code(f'print(call(token, "read_file", {{"path": {path!r}}}))'))

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1528, "height": 794}, device_scale_factor=1)
    page.on("dialog", lambda dialog: dialog.accept())
    install = (OUT / "install.txt").read_text()
    timing = next(line for line in install.splitlines() if line.startswith("Install elapsed:"))
    health = run("curl", "-fsS", "http://127.0.0.1:8000/health")
    ps = run("docker", "compose", "ps", "--format", "{{.Service}}: {{.Status}}")
    frame("Clean installation", "Actual fresh-runner installation from the release archive. All five services are healthy.",
          "ToolGate is a least privilege gateway for agent tool calls. This demonstration uses a fresh Linux runner with a clean extract of version one point zero. The setup script generates private random credentials. Docker Compose builds the services and starts the gateway and Open Policy Agent. All five services report healthy.", terminal="$ python3 -m scripts.setup_env\n$ docker compose up --build --wait --wait-timeout 120\n" + timing + "\n\n$ docker compose ps\n" + ps + "\n$ curl /health\n" + health)
    admin = dict(line.strip().split("=", 1) for line in Path(".env").read_text().splitlines() if "=" in line)["TOOLGATE_ADMIN_TOKEN"]
    page.goto("http://127.0.0.1:8000/console")
    page.locator("#token").fill(admin)
    page.get_by_role("button", name="Sign in").click()
    expect(page.locator("#opa-status")).to_have_text("up")
    frame("Administrator console", "The authenticated console shows the live connection, policy version and service health.",
          "The administrator signs in using the locally generated token. Credentials are never displayed in this video. The overview reports OPA availability, enforcement mode, the active policy version, and the decision counters. At this point the fresh database contains no agent calls. The next step is to exercise the gateway.", page=page)
    smoke = run("docker", "compose", "exec", "-T", "gateway", "python", "-m", "gateway.smoke")
    demo_output = demo()
    frame("Scripted agent", "The real gateway permits an invoice read, denies the injected outside-recipient request, and holds a sensitive internal email.",
          "The scripted finance agent carries a signed identity and a task. The normal invoice read succeeds. A second synthetic invoice contains an untrusted instruction to send the invoice externally. The agent follows the injected instruction, but the gateway blocks it using a recipient policy. An internal invoice email is held for human review.", terminal="$ docker compose exec -T gateway python -m gateway.smoke\n" + smoke + "\n$ docker compose exec -T gateway python -m gateway.demo\n" + demo_output)
    nav(page, "decisions")
    page.get_by_role("textbox", name="Search").fill("email.external_recipient")
    page.get_by_role("button", name="Search", exact=True).click()
    expect(page.locator("#log-table")).to_contain_text("email.external_recipient")
    frame("Prompt injection blocked", "Search by matched rule. The recorded decision is deny and the execution status is not_executed.",
          "The security administrator searches the decision log for email external recipient. The call is present with the finance agent and send email tool, a deny outcome, a matched policy rule, and a not executed status. The result is auditable. The downstream mock email tool was not called for this denied request.", page=page)
    nav(page, "approvals")
    expect(page.locator("#approval-list")).to_contain_text("email.sensitive_review")
    frame("Human approval queue", "The risky internal email is held; the reviewer can inspect the exact synthetic arguments and provide a review reason.",
          "A sensitive internal email is not automatically executed. It appears in the approval queue with the agent, user, task, rule, expiration, and exact requested arguments. The reviewer must enter a reason before approving or rejecting. This keeps risky actions separate from ordinary policy permits and makes the review attributable.", page=page)
    # Approval could expire while clips are rendered, so verify status before executing.
    page.get_by_role("textbox", name="Review reason").fill("Reviewed synthetic invoice summary")
    page.get_by_role("button", name="Approve", exact=True).click()
    expect(page.locator("#notice")).to_contain_text("Request approved")
    request_id = re.search(r"internal invoice email held ([0-9a-f-]+)", demo_output).group(1)
    result = gateway(agent_code(f'print(request("/requests/{request_id}/execute", token, {{}}))\nprint(request("/requests/{request_id}/execute", token, {{}}))'))
    assert "executed" in result and "409" in result, result
    frame("Approval execution", "An approved call executes once; the duplicate execution is rejected.",
          "The administrator approves the synthetic internal email with a review reason. The waiting agent then executes the approved request using its own identity. The first execution succeeds and the second is rejected with a conflict response. This guards against accidental duplicate actions. The actual response refers only to the simulated email service.", terminal=result)
    nav(page, "policies")
    expect(page.locator("#source")).not_to_be_empty()
    source = page.locator("#source").input_value()
    draft = source.replace('startswith(input.arguments.path, "finance/")', 'startswith(input.arguments.path, "finance/invoice-")')
    assert source != draft
    page.locator("#source").fill(draft)
    page.get_by_role("button", name="Test draft").click()
    expect(page.locator("#comparison")).to_contain_text("allow (files.finance_read) → deny (files.path_denied)")
    page.locator("#comparison").scroll_into_view_if_needed()
    frame("Test policy before publishing", "A narrower finance path changes an earlier allowed call into a denial; the editor previews the real recorded outcome.",
          "The policy editor starts with the active Rego policy. We narrow the file path prefix from finance to finance invoice. The test draft action compares the proposed policy against recorded calls before publishing. Notice the actual allow to deny change with its matched rule. The administrator can review the effect before activating the policy.", page=page)
    page.locator("#note").fill("Restrict reads to invoice files")
    page.get_by_role("button", name="Publish tested draft").click()
    expect(page.locator("#editor-version")).to_have_text("Active v2")
    assert check_call("finance/summary.txt").startswith("(403")
    page.locator("#history").get_by_role("button", name="Rollback").click()
    expect(page.locator("#editor-version")).to_have_text("Active v3")
    assert check_call("finance/summary.txt").startswith("(200")
    page.locator("#history").scroll_into_view_if_needed()
    frame("Version history and rollback", "Published v2 blocks the previously allowed file. Rolling back creates v3 and restores the original permission.",
          "After a successful test, the administrator publishes the draft as a new version. A live call confirms the original summary file is blocked. Rolling back the first version restores the original behavior, creating a third version instead of erasing history. This preserves the policy timeline for reviewers and supports a safer rollout.", page=page)
    nav(page, "settings")
    page.get_by_role("button", name="Enable dry-run").click()
    expect(page.locator("#current-mode")).to_have_text("dry-run")
    assert check_call("legal/contract.txt").startswith("(200")
    nav(page, "decisions")
    page.get_by_role("textbox", name="Search").fill("files.path_denied")
    page.get_by_role("button", name="Search", exact=True).click()
    expect(page.locator("#log-table")).to_contain_text("deny · dry-run")
    frame("Dry-run rollout", "Dry-run records a would-deny outcome while executing the harmless synthetic tool. Restore enforcement before normal operation.",
          "Dry run is a safe rollout option only when used with harmless mock tools. Here a legal file is outside the permitted finance scope. The gateway records a deny decision in dry run but permits execution, which appears in the decision log. We now restore enforcement. Authentication and policy service availability remain mandatory in both modes.", page=page)
    nav(page, "settings")
    page.get_by_role("button", name="Enable enforcement").click()
    expect(page.locator("#current-mode")).to_have_text("enforce")
    run("docker", "compose", "stop", "opa")
    assert check_call("finance/summary.txt").startswith("(503")
    nav(page, "overview")
    expect(page.locator("#opa-status")).to_have_text("down")
    frame("Fail-closed and recovery", "OPA unavailable: the gateway returns HTTP 503 and the console reports down. Restore OPA and verify health.",
          "Finally we deliberately stop Open Policy Agent. A normal finance file call now returns HTTP five zero three instead of bypassing authorization. The console reports that OPA is down. After capturing this evidence the script restarts OPA and checks health. ToolGate ships with the README, five policy examples, tests and versioned archive. No real messages or invoices are sent.", page=page)
    run("docker", "compose", "start", "opa")
    run("docker", "compose", "up", "-d", "--wait", "--wait-timeout", "120")
    assert '"opa":"up"' in run("curl", "-fsS", "http://127.0.0.1:8000/health")
    browser.close()

concat = OUT / "concat.txt"
concat.write_text("\n".join(f"file '{clip.name}'" for clip in slides) + "\n")
subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0",
                "-i", str(concat), "-c", "copy", "-movflags", "+faststart",
                str(OUT / "ToolGate-1.0.0-demo.mp4")], check=True)
print("DEMO_VIDEO_COMPLETE")
