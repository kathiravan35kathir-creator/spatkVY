"""Runs the installed SparkVy (the unzipped package). SparkVy.exe calls this; staff never run it by hand.

    python -I app\\sparkvy_service.py start    prepare everything, then serve until stopped
    python -I app\\sparkvy_service.py stop     stop the database cleanly

Package layout (made by packaging/build.ps1):
    SparkVy.exe              the launcher (tray icon)
    app\\                     the Django project and this file
    runtime\\python\\          Python with every package the app needs
    runtime\\pgsql\\           PostgreSQL 17 (bin, lib, share)
    runtime\\browsers\\        the PDF engine (Chromium headless shell)
    data\\                     made on the first run and never in the zip:
        .env                 random keys and passwords made on this PC
        pgdata\\              the database
        private_media\\, media\\, logs\\, backups\\, run\\

On the first run this creates the database with fresh random passwords. On every start it backs the
database up (once a day, last 14 kept), applies migrations, then serves on 0.0.0.0:<PORT>
so other office PCs can open http://<this PC>:<PORT>/.
"""
import json
import os
import secrets
import socket
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

APP = Path(__file__).resolve().parent
ROOT = APP.parent
RUNTIME = ROOT / "runtime"
PG_BIN = RUNTIME / "pgsql" / "bin"
DATA = Path(os.environ.get("SPARKVY_DATA") or ROOT / "data")
PGDATA = DATA / "pgdata"
LOGS = DATA / "logs"
RUN = DATA / "run"
BACKUPS = DATA / "backups"
ENV_FILE = DATA / ".env"
STATUS = RUN / "status.json"
NO_WINDOW = 0x08000000 if os.name == "nt" else 0
KEEP_BACKUPS = 14


def status(state, **extra):
    RUN.mkdir(parents=True, exist_ok=True)
    tmp = STATUS.with_suffix(".tmp")
    tmp.write_text(json.dumps({"state": state, "pid": os.getpid(), "time": time.time(), **extra}), encoding="utf-8")
    os.replace(tmp, STATUS)


def log(message):
    LOGS.mkdir(parents=True, exist_ok=True)
    with open(LOGS / "service.log", "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}\n")


def read_env():
    values = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8-sig").splitlines():  # Notepad may add a BOM
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip()
    return values


def port_free(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("0.0.0.0", port))
            return True
        except OSError:
            return False


def first_free(start):
    for port in range(start, start + 50):
        if port_free(port):
            return port
    return start


def make_env():
    """First run only: fresh random keys for this PC. The file never leaves this PC."""
    DATA.mkdir(parents=True, exist_ok=True)
    values = {
        "SECRET_KEY": secrets.token_urlsafe(50),
        "JWT_SIGNING_KEY": secrets.token_urlsafe(50),
        "DB_NAME": "labcore",
        "DB_USER": "labcore",
        "DB_PASSWORD": secrets.token_urlsafe(24),
        "PG_SUPERUSER_PASSWORD": secrets.token_urlsafe(24),
        "DB_PORT": str(first_free(5544)),
        "PORT": str(first_free(8000)),
        "TIME_ZONE": "Asia/Kolkata",
    }
    lines = ["# Made by SparkVy on the first run. Keys and passwords for this PC only: do not share or copy this file.",
             "# PORT: the address staff PCs use is http://<this PC>:PORT/ . DB_PORT: the private database port."]
    lines += [f"{k}={v}" for k, v in values.items()]
    ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    log("Created data/.env with new keys")


def this_pc_hosts():
    hosts = {"127.0.0.1", "localhost", socket.gethostname(), socket.gethostname().lower()}
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            hosts.add(info[4][0])
    except OSError:
        pass
    try:  # the address used for the office network, even when the name lookup misses it
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            hosts.add(s.getsockname()[0])
    except OSError:
        pass
    return sorted(h for h in hosts if h and not h.startswith("169.254."))


def setup_environment(cfg):
    for key, value in cfg.items():
        if key != "PG_SUPERUSER_PASSWORD":
            os.environ[key] = value
    for key in ("SPARKVY_PORT", "SPARKVY_DB_PORT"):  # testing a copy next to a running one
        if os.environ.get(key):
            os.environ[key.replace("SPARKVY_", "")] = os.environ[key]
    os.environ.update({
        "DJANGO_SETTINGS_MODULE": "config.settings.desktop",
        "SPARKVY_DATA": str(DATA),
        "DB_HOST": "127.0.0.1",
        "DEBUG": "False",
        "USE_SQLITE": "False",
        "REDIS_URL": "",
        "PRIVATE_MEDIA_ROOT": str(DATA / "private_media"),
        "PLAYWRIGHT_BROWSERS_PATH": str(RUNTIME / "browsers"),
        "SPARKVY_HOSTS": ",".join(this_pc_hosts()),
        "ADMIN_BASE_URL": f"http://127.0.0.1:{os.environ['PORT']}",
    })
    for folder in (LOGS, RUN, BACKUPS, DATA / "private_media", DATA / "media"):
        folder.mkdir(parents=True, exist_ok=True)
    if str(APP) not in sys.path:
        sys.path.insert(0, str(APP))


def pg(tool, *args, check=True, **kw):
    exe = PG_BIN / f"{tool}.exe" if os.name == "nt" else PG_BIN / tool
    result = subprocess.run([str(exe), *map(str, args)], capture_output=True, text=True, creationflags=NO_WINDOW, **kw)
    if check and result.returncode != 0:
        raise RuntimeError(f"{tool} failed: {result.stderr.strip() or result.stdout.strip()}")
    return result


def db_running():
    return PGDATA.joinpath("PG_VERSION").exists() and pg("pg_ctl", "status", "-D", PGDATA, check=False).returncode == 0


def init_database(cfg):
    """First run: a new, empty database cluster that only listens on this PC."""
    status("starting", step="Creating the database (first run, takes a minute)")
    log("initdb")
    pwfile = RUN / "pw.tmp"
    pwfile.write_text(cfg["PG_SUPERUSER_PASSWORD"], encoding="utf-8")
    try:
        pg("initdb", "-D", PGDATA, "-U", "postgres", "-A", "scram-sha-256", f"--pwfile={pwfile}", "-E", "UTF8", "--locale=C")
    finally:
        pwfile.unlink(missing_ok=True)


def check_database_version():
    """A newer SparkVy with a newer PostgreSQL cannot open an older database folder directly."""
    have = PGDATA.joinpath("PG_VERSION").read_text().strip()
    bundled = pg("pg_ctl", "--version").stdout.split()[-1].split(".")[0]
    if have != bundled:
        raise RuntimeError(f"Your data was made with database version {have}, but this SparkVy has version {bundled}. "
                           f"Go back to the previous SparkVy version, or ask support to upgrade the data (a backup is in {BACKUPS}).")


def start_database(port):
    if db_running():
        return
    status("starting", step="Starting the database")
    log(f"Starting PostgreSQL on 127.0.0.1:{port}")
    # No pipes here: the database keeps running after pg_ctl returns and would hold them open forever.
    code = subprocess.call([str(PG_BIN / "pg_ctl.exe"), "start", "-D", str(PGDATA), "-w", "-t", "120", "-l", str(LOGS / "postgres.log"),
                            "-o", f"-p {port} -c listen_addresses=127.0.0.1"],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
    if code != 0:
        raise RuntimeError(f"The database did not start. See {LOGS / 'postgres.log'}")


def ensure_roles(cfg, port):
    import psycopg
    from psycopg import sql
    with psycopg.connect(host="127.0.0.1", port=port, user="postgres", password=cfg["PG_SUPERUSER_PASSWORD"], dbname="postgres", autocommit=True) as conn:
        user, name = cfg["DB_USER"], cfg["DB_NAME"]
        if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", [user]).fetchone():
            conn.execute(f'CREATE ROLE "{user}" LOGIN CREATEDB')
        conn.execute(sql.SQL("ALTER ROLE {} PASSWORD {}").format(sql.Identifier(user), sql.Literal(cfg["DB_PASSWORD"])))
        if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname='app_portal'").fetchone():
            conn.execute("CREATE ROLE app_portal NOLOGIN")  # customer-portal role the row-level-security migrations grant to
        conn.execute(f'GRANT app_portal TO "{user}"')
        if not conn.execute("SELECT 1 FROM pg_database WHERE datname=%s", [name]).fetchone():
            conn.execute(f'CREATE DATABASE "{name}" OWNER "{user}" ENCODING \'UTF8\'')
            return True
    return False


def daily_backup(cfg, port, announce=True):
    target = BACKUPS / f"sparkvy-{date.today():%Y-%m-%d}.dump"
    if target.exists():
        return
    if announce:
        status("starting", step="Backing up the database")
    env = {**os.environ, "PGPASSWORD": cfg["DB_PASSWORD"]}
    result = pg("pg_dump", "-h", "127.0.0.1", "-p", port, "-U", cfg["DB_USER"], "-Fc", "-f", target, cfg["DB_NAME"], check=False, env=env)
    if result.returncode != 0:
        log(f"Backup failed: {result.stderr.strip()}")
        target.unlink(missing_ok=True)
        return
    for old in sorted(BACKUPS.glob("sparkvy-*.dump"))[:-KEEP_BACKUPS]:
        old.unlink(missing_ok=True)
    log(f"Backup written: {target.name}")


def daily_loop(cfg, port):
    """Keeps running while the server runs: today's backup and the daily jobs, checked every hour."""
    import threading
    from django.core.management import call_command
    from django.db import connections

    def run():
        last_jobs = None
        while True:
            try:
                daily_backup(cfg, port, announce=False)
                if last_jobs != date.today():
                    with open(LOGS / "daily.log", "a", encoding="utf-8") as out:
                        out.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} ")
                        call_command("daily_jobs", stdout=out)
                    last_jobs = date.today()
            except Exception as error:  # noqa: BLE001 - logged; the server keeps running
                log(f"Daily jobs failed: {error!r}")
            finally:
                connections.close_all()
            time.sleep(3600)

    threading.Thread(target=run, name="sparkvy-daily", daemon=True).start()


def start():
    if not ENV_FILE.exists():
        make_env()
    cfg = read_env()
    setup_environment(cfg)
    port, db_port = int(os.environ["PORT"]), os.environ["DB_PORT"]
    try:
        if not port_free(port):
            raise RuntimeError(f"Port {port} is already used by another program. Close it, or change PORT in {ENV_FILE}.")
        if not PGDATA.joinpath("PG_VERSION").exists():
            init_database(cfg)
        check_database_version()
        start_database(db_port)
        created = ensure_roles(cfg, db_port)
        if not created:
            daily_backup(cfg, db_port)
        status("starting", step="Preparing the database")
        import django
        django.setup()
        from django.core.management import call_command
        with open(LOGS / "migrate.log", "a", encoding="utf-8") as out:
            call_command("migrate", interactive=False, verbosity=1, stdout=out, stderr=out)
        from django.core.wsgi import get_wsgi_application
        application = get_wsgi_application()
        from apps.core.startup import check_secrets
        check_secrets()
    except Exception as error:  # noqa: BLE001 - shown to the person by the launcher
        log(f"Start failed: {error!r}")
        status("failed", error=str(error))
        raise SystemExit(1)

    import waitress
    hosts = os.environ["SPARKVY_HOSTS"].split(",")
    urls = [f"http://{h}:{port}/" for h in hosts if h not in ("127.0.0.1", "localhost") and h.lower() == h]
    daily_loop(cfg, db_port)
    status("ready", url=f"http://127.0.0.1:{port}/", lan_urls=urls)
    log(f"Serving on 0.0.0.0:{port}")
    waitress.serve(application, listen=f"0.0.0.0:{port}", threads=8, ident="SparkVy", _quiet=True)


def stop():
    if PGDATA.joinpath("PG_VERSION").exists():
        pg("pg_ctl", "stop", "-D", PGDATA, "-m", "fast", "-w", check=False)
    status("stopped")
    log("Stopped")


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else "start"
    {"start": start, "stop": stop}[command]()
