"""Bootstrap and run the local WorkMithra web app. Requires Python 3.12 and Node 22+."""
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
BACKEND = ROOT / "backend"
VENV = BACKEND / ".venv"
PYTHON = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def available_port(default, demo):
    # Demo mode can coexist with a running development instance.
    for port in range(default, default + (20 if demo else 1)):
        try:
            with socket.socket() as client:
                client.settimeout(0.25)
                if client.connect_ex(("127.0.0.1", port)) == 0:
                    continue
            with socket.socket() as probe:
                # Metro checks the wildcard address. On Windows a bind to a
                # specific address can succeed while a wildcard listener exists.
                if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                    probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                probe.bind(("", port))
                if socket.has_ipv6:
                    with socket.socket(socket.AF_INET6) as probe6:
                        probe6.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
                        probe6.bind(("::", port))
                return port
        except OSError:
            continue
    raise SystemExit(f"No free port starting at {default}.")



def install():
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not npm or not shutil.which("node"):
        raise SystemExit("Install Node.js 22 LTS or newer with npm.")
    if int(subprocess.check_output(["node", "-p", "process.versions.node.split('.')[0]"])) < 22:
        raise SystemExit("Node.js 22 or newer is required.")
    if not PYTHON.exists():
        subprocess.run([sys.executable, "-m", "venv", VENV], check=True)
    requirements = BACKEND / "requirements.txt"
    digest = hashlib.sha256(requirements.read_bytes()).hexdigest()
    stamp = VENV / ".workmithra-requirements"
    if not stamp.exists() or stamp.read_text() != digest:
        subprocess.run([PYTHON, "-m", "pip", "install", "--disable-pip-version-check",
                        "-r", requirements], check=True)
        stamp.write_text(digest)
    modules = ROOT / "node_modules"
    if not modules.exists():
        subprocess.run([npm, "ci", "--no-audit", "--no-fund"], cwd=ROOT, check=True)
    for path in ("expo/bin/cli", "jest/bin/jest.js", "typescript/bin/tsc"):
        if not (modules / path).is_file():
            raise SystemExit(f"Missing {path}. Run npm ci to repair your existing node_modules.")


def stop(process):
    if process.poll() is not None:
        return
    if os.name == "nt":
        # Include the child interpreter of the Windows virtual environment launcher.
        subprocess.run(["taskkill.exe", "/PID", str(process.pid), "/T", "/F"],
                       stdout=subprocess.DEVNULL, check=False)
    else:
        process.terminate()
    try:
        process.wait(timeout=8)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def check_demo(password, api_url, web_url):
    data = json.dumps(dict(identifier="customer@example.com", password=password, role="user"))
    login = Request(api_url + "/login", data.encode(), {"Content-Type": "application/json"})
    with urlopen(login, timeout=10) as response:
        token = json.load(response)["access_token"]
    search = Request(api_url + "/workers/smart-match?q=Plumber",
                     headers={"Authorization": "Bearer " + token})
    with urlopen(search, timeout=10) as response:
        if json.load(response)[0]["full_name"] != "Demo Plumber":
            raise RuntimeError("Demo worker missing")
    with urlopen(web_url, timeout=180) as response:
        if b"<html" not in response.read().lower():
            raise RuntimeError("Expo did not serve HTML")
    print("Demo checks passed: API, customer login, plumber search and Expo HTML.", flush=True)


def run(args):
    install()
    demo = args.demo or args.smoke_test
    if not demo:
        subprocess.run([PYTHON, "-c",
                        "from dotenv import load_dotenv; load_dotenv('.env'); "
                        "import os; import fastapi, sqlalchemy, uvicorn; "
                        "from services.crypto import validate_bank_encryption_key; "
                        "validate_bank_encryption_key(); "
                        "exit(0 if os.getenv('JWT_SECRET') and os.getenv('DATABASE_URL') "
                        "else 'Configure backend/.env or use --demo')"], cwd=BACKEND, check=True)
    if args.check_only:
        print("Dependencies and configuration checked.")
        return
    api_port = available_port(8000, demo)
    web_port = available_port(8081, demo)
    api_url = f"http://127.0.0.1:{api_port}"
    web_url = f"http://127.0.0.1:{web_port}"
    with ExitStack() as stack:
        env = dict(os.environ, EXPO_PUBLIC_API_URL=api_url, BROWSER="none", CI="1")
        api_command = [PYTHON, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8000"]
        if demo:
            folder = stack.enter_context(tempfile.TemporaryDirectory(prefix="wm-demo-"))
            password = secrets.token_hex(9)
            env.update(EXPO_NO_DOTENV="1", EXPO_OFFLINE="1", EXPO_PUBLIC_CARTO_API_KEY="")
            api_env = dict(env, WM_DEMO_DIR=folder, WM_DEMO_PASSWORD=password,
                           WM_API_PORT=str(api_port), WM_WEB_PORT=str(web_port))
            api_command = [PYTHON, "local_demo.py"]
        else:
            api_env = env
        api = subprocess.Popen(api_command, cwd=BACKEND, env=api_env)
        stack.callback(stop, api)
        web = subprocess.Popen(["node", "node_modules/expo/bin/cli", "start", "--web",
                                "--localhost", "--port", str(web_port)], cwd=ROOT, env=env)
        stack.callback(stop, web)
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            if api.poll() is not None or web.poll() is not None:
                raise SystemExit("Startup failed. See service output above.")
            try:
                for url in (api_url + "/openapi.json", web_url + "/status"):
                    with urlopen(url, timeout=3):
                        pass
                break
            except OSError:
                time.sleep(1)
        else:
            raise SystemExit("Timed out waiting for FastAPI and Expo.")
        if demo:
            print(f"Checking {web_url} and {api_url}", flush=True)
            check_demo(password, api_url, web_url)
            if args.smoke_test:
                return
            print("Customer customer@example.com | Worker worker@example.com")
            print("Temporary password for both accounts:", password)
        print(f"Open http://localhost:{web_port} | API {api_url} | Ctrl+C to stop", flush=True)
        while api.poll() is None and web.poll() is None:
            time.sleep(1)
        raise SystemExit("A service exited unexpectedly.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", help="Use a disposable database and sample users")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--smoke-test", action="store_true", help="Start, verify and stop an isolated demo")
    mode.add_argument("--check-only", action="store_true", help="Install and check without starting")
    try:
        run(parser.parse_args())
    except KeyboardInterrupt:
        print("Stopped WorkMithra.")
