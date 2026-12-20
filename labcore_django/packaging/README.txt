SparkVy - lab management (samples, tests, reports, billing)
===========================================================

INSTALL
  1. Right-click the SparkVy zip and choose "Extract All...".
     Extract it to a folder of its own, for example C:\SparkVy.
     Not in "Program Files", not in OneDrive/Dropbox/Google Drive, and not inside the zip.
  2. Open the extracted SparkVy folder and double-click SparkVy.exe.

  The first time, Windows may show:
   - "Windows protected your PC": click "More info", then "Run anyway".
   - A Windows Firewall question for "python": tick "Private networks" and click Allow,
     so other office PCs can connect. (Not needed if only this PC uses SparkVy.)

FIRST START
  The first start takes a minute or two while SparkVy creates its database.
  The SparkVy window opens by itself (its own window, not a browser) with the "Set up SparkVy" page:
   - enter the lab name, your name, an owner username and a password;
   - sign in, and link an authenticator app on your phone
     (Google Authenticator or Microsoft Authenticator). Keep the backup codes safe.
  Then add logins for your staff in Settings > Users:
   - Reception  : enters arriving samples (New sample entry, Inward register)
   - Lab Staff  : testers (My work, Take tests, enter results)
   - Accounts   : billing and payments

EVERY DAY
  Double-click SparkVy.exe. The SparkVy window opens. (Tip: right-click SparkVy.exe >
  Show more options > Send to > Desktop (create shortcut), and pin it to the taskbar.)
  Closing the window asks: stop SparkVy, or keep it running for the other office PCs.
  While it runs, a SparkVy icon sits near the clock (bottom right). Right-click it to:
   - Open SparkVy
   - see the address other office PCs use (e.g. http://192.168.1.4:8000/)
   - open the data folder (backups) or logs
   - Stop SparkVy (do this before shutting down, if you can)

OTHER PCs IN THE OFFICE
  Keep this PC on with SparkVy running. On each other PC, extract the small
  SparkVy-Connect zip and run its SparkVy.exe: it asks once for the address shown in
  "Addresses for other office PCs" and opens SparkVy in its own window.
  Nothing is installed and no data is kept on those PCs. (A browser at that address also works.)

YOUR DATA AND BACKUPS
  Everything is saved in the "data" folder inside the SparkVy folder:
    data\pgdata          the database
    data\private_media   uploaded files and reports
    data\backups         a database backup made automatically once a day (last 14 kept)
    data\.env            this PC's private keys - never share this file
  Copy the "data\backups" folder to a USB drive or cloud drive regularly
  (copy the backups, never sync the live data folder itself).

UPDATING TO A NEW VERSION
  1. Right-click the SparkVy icon > Stop SparkVy.
  2. In the SparkVy folder, delete the "app", "runtime" and "WebView2" folders, SparkVy.exe
     and the three Microsoft.Web.WebView2 / WebView2Loader .dll files.
     KEEP the "data" folder - it is your database and backups.
  3. Extract the new zip into the same place (the new zip has no "data" folder,
     so your data is untouched).
  4. Start SparkVy.exe. It updates the database by itself.

MOVING TO ANOTHER PC
  Stop SparkVy, then copy the whole SparkVy folder (including "data") to the new PC.

PROBLEMS
  - "Port 8000 is already used": another program uses that port. Close it, or open
    data\.env in Notepad, change PORT=8000 to PORT=8010, save, and start SparkVy again.
  - "This PC needs the Microsoft WebView2 Runtime": install Microsoft's free WebView2
    Runtime (the window offers the link), or use the "Open in browser" button meanwhile.
  - Anything else: right-click the icon > Open logs, and send the files in that folder
    to your support person.
