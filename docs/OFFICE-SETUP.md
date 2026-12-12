# SparkVy on the office network

One PC is the **main system**. It holds the database and runs the server. Every staff PC connects to it,
through a browser or through the SparkVy desktop app. All of them read and write the same data. A sample
registered on one PC, or a test moved to the next stage, shows up on every other PC the next time that
screen loads or someone presses Refresh.

```
            Staff PC 1 (desktop app) ─┐
            Staff PC 2 (desktop app) ─┼──►  Main system (this PC, LUCIFER)  ──► PostgreSQL (Docker)
 Owner / accounts (web browser) ──────┘     http://LUCIFER:8000/
```

This setup is for the office Wi-Fi or LAN only. It uses plain HTTP. Before anyone uses it from outside
the office, it needs the HTTPS deploy described in PLAN.md.

## 1. Main system (once)

1. Start Docker Desktop.
2. Open PowerShell in `labcore_django` and run:

   ```powershell
   .\run-office-server.ps1
   ```

   It starts the database if needed, applies any updates and prints the addresses staff PCs use. Keep the
   window open while people work.
3. In `.env`, set `LAN_HOSTS` to this PC's address and computer name, for example
   `LAN_HOSTS=192.168.1.4,Lucifer`. If the router gives this PC a new address, add the new one here. Better
   still, reserve the address in the router.
4. Allow other PCs in through Windows Firewall. Run this once in PowerShell **as administrator**. It opens
   port 8000 on Private networks only:

   ```powershell
   New-NetFirewallRule -DisplayName "SparkVy main system" -Direction Inbound -Protocol TCP -LocalPort 8000 -Profile Private -Action Allow
   ```

   The office Wi-Fi must be set to **Private** in Windows Settings → Network → Wi-Fi → the network.

## 2. Accounts

- Only the Owner creates logins: web → **Users** → **Add staff user**. Choose a role (Owner, Accounts,
  Lab Staff or a custom role) and a temporary password, then give both to the person.
- At their first sign-in on the web, the person:
  1. links an authenticator app (scan the QR code), and
  2. must choose their own password before they can do anything else.

  After that, nobody else knows their password.
- Anyone can change their own password later from the name menu (top right) → **Change password**.
  Changing it signs out that person's desktop app on every PC.
- The desktop app refuses an account until that account's first web sign-in is done.
- **Sign-in PIN.** After a full sign-in (password + authenticator), SparkVy offers a 4–6 digit PIN for that browser or
  computer. For 14 days the PIN alone opens SparkVy on that one machine. The PIN does nothing on another computer.
  - It stops working after 5 wrong PINs, after a password change, or when the device is removed. To remove your own,
    use Settings → Sign-in PIN. The Owner can remove anyone's from Users → that person.
  - Don't set a PIN on a shared computer.

## 3. Staff PCs

1. Copy `desktop/publish/SparkVy-<version>-win-x64.zip` to the PC, unzip it anywhere, and run
   `SparkVy.exe`. No .NET install is needed.
2. Sign in with the person's own username, password and 6-digit authenticator code.
3. If the app cannot reach the server, open `appsettings.json` next to `SparkVy.exe` and set `ServerUrl`
   to the main system's address, for example `http://192.168.1.4:8000/`. Then restart the app.

## What each role sees

| Role | Desktop app | Web |
|---|---|---|
| Lab Staff | Dashboard, samples, tests (start, results, report), scan | same |
| Accounts | Dashboard, samples (view) | billing, payments, reports |
| Owner | everything | everything, plus Users and Roles |

## Problems

- **"Cannot reach the server" on a staff PC.** Check that the main system window is still open. Open
  `http://LUCIFER:8000/` in a browser on that PC. If that fails, try the IP address; if the IP works, use
  it in `appsettings.json`. If neither works, check the firewall rule and that the Wi-Fi is Private.
- **"Bad Request (400)" in the browser.** The address used is not in `LAN_HOSTS`. Add it, then restart
  `run-office-server.ps1`.
- **The main system PC sleeps or shuts down.** Staff PCs go offline until it is back. In Windows power
  settings, set sleep to Never while plugged in.
