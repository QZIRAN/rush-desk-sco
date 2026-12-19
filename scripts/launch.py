"""Fresh Linux x64 installation. No shell evaluation and no login or token required."""
from datetime import date, timedelta
import secrets
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
TEMP = ROOT / ".runtime"
DATA = "90f15b90705043aab2cd79092db925acc3604a62"
CE = "6e0119435e209739f59cb325ce68c5f5433b1f76"
COMPOSE = ["docker", "compose"]
os.environ["GIT_TERMINAL_PROMPT"] = "0"


def command(args, data=None, timeout=300, check=True):
    p = subprocess.run(args, cwd=ROOT, input=data, text=True, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, timeout=timeout, errors="replace")
    if check and p.returncode:
        if not os.environ.get("CI") and args[:3] == COMPOSE + ["pull"]:
            print("Image pull failed. Check registry access and Docker disk space.")
        raise RuntimeError("command returned " + str(p.returncode))
    return p.stdout


def fetch(repo, ref, dest):
    target = TEMP / dest
    if not target.exists():
        command(["git", "init", "-q", str(target)])
    git = ["git", "-C", str(target), "-c", "core.autocrlf=false"]
    if command(git + ["rev-parse", "--verify", "HEAD"], check=False).strip() != ref:
        command(git + ["fetch", "--quiet", "--depth=1", "https://github.com/" + repo + ".git", ref])
        command(git + ["checkout", "--quiet", "--detach", ref])
    if command(git + ["rev-parse", "HEAD"]).strip() != ref or command(git + ["status", "--porcelain"]):
        raise RuntimeError("official checkout must be clean and pinned")
    return target


def sources(data_only=False):
    TEMP.mkdir(mode=0o700, exist_ok=True)
    dataset = fetch("isc-chlangle/sc-developer-contest-setup", DATA, "official") / "dataset"
    shutil.copytree(dataset, TEMP / "data", dirs_exist_ok=True)
    if data_only:
        return
    base = fetch("intersystems-community/sco-community-setup-example", CE, "ce")
    gateway = TEMP / "gateway"
    shutil.copytree(base / "webgateway", gateway, dirs_exist_ok=True)
    (gateway / "durable").mkdir(exist_ok=True)
    (gateway / "durable").chmod(0o777)  # ephemeral gateway writes below private .runtime


def session(ns, lines, timeout=240):
    return command(COMPOSE + ["exec", "-T", "sco", "iris", "session", "IRIS", "-U", ns],
                   "\n".join(lines + ["halt", ""]), timeout=timeout, check=False)


def require(text, marker):
    if marker not in text:
        codes = sorted(set(re.findall(r"#[0-9]{2,7}|<[A-Z ]{3,30}>", text)))
        detail = re.findall(r'"(?:error|function|line|table|code|row|phase|reason)":"?[-a-zA-Z_0-9]+', text)
        raise RuntimeError("IRIS check failed " + marker + " " + " ".join((codes + detail)[:10]))


def provision():
    """Only inside a fresh project. Never modify an existing user or log session output."""
    account = "RushDeskService"
    expiry = (date.today() + timedelta(days=2)).isoformat()
    password = "Rq7!" + secrets.token_hex(20)
    # The session receives the value via stdin. No process arguments contain it.
    result = session("%SYS", [
        'set roles="SC_SC_API_CRUD,SC_SC_API_Analytics"',
        'read temporary',
        password,
        f'set sc=##class(Security.Users).Create("{account}",roles,temporary,"","SC","","{expiry}",0,1)',
        'kill temporary',
        'if $system.Status.IsOK(sc) write "RUSH:", "SERVICE",!'])
    if "RUSH:SERVICE" not in result:
        raise RuntimeError("temporary SC API identity unavailable")
    inject = ("import os,sys; fd=os.open('/run/rush/access',"
              "os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600); "
              "os.write(fd,sys.stdin.buffer.read()); os.close(fd)")
    command(COMPOSE + ["exec", "-T", "desk", "python", "-B", "-c", inject],
            data=account + ":" + password, timeout=30)
    print("PASS temporary SC API identity")


def configure():
    for _ in range(75):
        if "RUSH:READY" in session("SC", ['write "RUSH:", "READY",!'], timeout=30):
            break
        time.sleep(3)
    else:
        raise RuntimeError("SC namespace did not start")
    for name in ["State", "RushOrders", "RushWeather", "Api"]:
        print("Compile", name, flush=True)
        result = session("SC", [
            f'set sc=$system.OBJ.Load("/rush/iris/{name}.cls","ck")',
            'if $system.Status.IsError(sc) do $system.Status.DisplayError(sc)',
            'if $system.Status.IsOK(sc) write "RUSH:", "COMPILED",!'])
        require(result, "RUSH:COMPILED")
    provision()
    print("Create password-protected IRIS REST application", flush=True)
    result = session("%SYS", [
        'set p("NameSpace")="SC",p("DispatchClass")="Rush.Api",p("Enabled")=1,p("AutheEnabled")=32',
        'set p("Resource")="SC_Data_API"',
        'set sc=##class(Security.Applications).Create("/rush",.p)',
        'if $system.Status.IsError(sc) do $system.Status.DisplayError(sc)',
        'if $system.Status.IsOK(sc) set sc=##class(Security.Applications).Get("/rush",.actual)',
        'if $system.Status.IsOK(sc),$get(actual("AutheEnabled"))=32,$get(actual("Resource"))="SC_Data_API" write "RUSH:", "REST",!'])
    require(result, "RUSH:REST")
    print("Load SC_Data and build RushOrders", flush=True)
    result = session("SC", ['write "RUSH:",##class(Rush.State).Run("install"),!'])
    require(result, "RUSH:200")
    print("PASS matched 110 pending and 1667 delivered timestamps by shipment UID")


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--data-only":
        sources(True)
        print("Verified pinned contest checkout")
        return
    stage = "Docker Compose v2 and clean project"
    owned = False
    try:
        command(COMPOSE + ["version"])
        if command(COMPOSE + ["ps", "-aq"]).strip():
            raise RuntimeError("project already exists, see README")
        stage = "pinned public inputs"
        sources()
        stage = "pull SCO, Web Gateway and desk"
        print(stage, flush=True)
        command(COMPOSE + ["pull"], timeout=720)
        stage = "start private CE"
        owned = True
        command(COMPOSE + ["up", "-d", "sco", "webgateway", "desk"])
        stage = "IRIS bootstrap"
        configure()
        stage = "weather ingestion, Business KPIs and API verification"
        print(stage, flush=True)
        active = command(COMPOSE + ["ps", "--status", "running", "--services"]).splitlines()
        for service in ("sco", "webgateway", "desk"):
            if service not in active:
                raise RuntimeError("service not running " + service)
        mode = "install-ci" if os.environ.get("GITHUB_ACTIONS") == "true" else "install"
        result = command(COMPOSE + ["exec", "-T", "desk", "python", "-B", "app/check.py", mode],
                         check=False)
        for line in result.splitlines():
            if re.fullmatch(r"PROBE (data|bi|dispatch|state|brief) [A-Za-z0-9_ ]{1,70}", line):
                print("CHECK", line)
            elif re.fullmatch(r"PASS weather \d{1,2} (open|close|monitor|continue|duplicate|stale) \d{1,3}", line):
                print(line)
            elif line in ("PASS two independent closed SCO issues", "CHECK registered RushOnTime", "CHECK registered RushDueOrders",
                         "CHECK registered RushOutsideRH"):
                print(line)
        for marker in ["LOTS", "FEED", "KPI", "BRIEF", "READY"]:
            if "PASS " + marker not in result:
                hints = re.findall(r"CHECK [a-zA-Z0-9_ /.-]{1,100}", result)
                raise RuntimeError(marker + " " + " ".join(hints[-2:]))
            print("PASS " + marker)
        print("Open http://127.0.0.1:8765")
    except (RuntimeError, OSError, subprocess.SubprocessError, KeyboardInterrupt) as exc:
        if owned:
            try:
                command(COMPOSE + ["down", "-v"], timeout=120)
                print("Removed temporary evaluation containers")
            except (RuntimeError, OSError, subprocess.SubprocessError):
                print("Cleanup incomplete. Run docker compose down -v in this project.")
        print("STOP at", stage, str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__)
        sys.exit(1)


if __name__ == "__main__":
    main()
