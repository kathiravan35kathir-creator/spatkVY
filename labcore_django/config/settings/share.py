"""Sharing the staff site over the internet through a tunnel: Cloudflare Tunnel (run-cloudflare-tunnel.ps1)
or ngrok (run-share-server.ps1).

Runs as its own process on port 8002, so the office-network server on 8000 is untouched. The tunnel gives HTTPS and
forwards to this process, which listens only on this PC and treats every request as HTTPS (--url-scheme=https).
SHARE_HOST is the tunnel's public address (set by the script). Only that address is allowed, and cookies are
HTTPS-only with their own names.
"""
from .lan import *  # noqa: F401,F403
from .common import env

SHARE_HOST = env("SHARE_HOST", default="") or env("NGROK_HOST", default="")
ALLOWED_HOSTS = [SHARE_HOST, "127.0.0.1", "localhost"] if SHARE_HOST else ["127.0.0.1", "localhost"]
CSRF_TRUSTED_ORIGINS = [f"https://{SHARE_HOST}"] if SHARE_HOST else []
ADMIN_BASE_URL = f"https://{SHARE_HOST}" if SHARE_HOST else ADMIN_BASE_URL  # noqa: F405
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SESSION_COOKIE_NAME = "svy_share_session"  # never mixes with the office server's login
CSRF_COOKIE_NAME = "svy_share_csrf"
