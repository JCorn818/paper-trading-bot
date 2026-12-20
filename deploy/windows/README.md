# Running the day trader on a Windows PC (paper money only)

This makes the trader start by itself whenever you sign in to Windows, restart
itself if it ever stops, and keep a log. It trades **simulated money only**:
there are no brokerage passwords or keys anywhere in this project.

The PC needs to stay on and connected to the internet during US market hours
(9:30 a.m. to 4 p.m. Eastern, Monday to Friday).

## One-time setup (about 15 minutes)

1. **Install Python.** Go to https://www.python.org/downloads/ and run the
   Windows installer. On the very first screen, tick **"Add python.exe to
   PATH"**, then click Install. Use version 3.10 or newer.
2. **Install Git** (recommended, it makes updates easy): https://git-scm.com/download/win
   and accept the defaults.
3. **Get the code.** Open **PowerShell** (Start menu, type PowerShell) and run:
   ```
   cd C:\
   git clone https://github.com/JCorn818/paper-trading-bot.git
   cd paper-trading-bot
   ```
   No Git? Download the ZIP from the green **Code** button on GitHub and
   extract it to `C:\paper-trading-bot`. Use a folder path with **no spaces**.
4. **Run the installer** (to preview it first, add `-DryRun` at the end):
   ```
   powershell -ExecutionPolicy Bypass -File deploy\windows\install.ps1
   ```
   It sets up Python, runs the tests, and starts the trader. A minimized window
   called **Paper day trader** appears on your taskbar. Click it to watch live.
5. **Keep the PC awake.** Settings > System > Power & battery > Screen and
   sleep. Set **"When plugged in, put my device to sleep after"** to **Never**.
   Turning the screen off is fine, and so is locking the PC.

Outside market hours the window says "Market closed... Waiting...". That is
normal. After the open, the first scan of the whole market takes a few minutes.

## Everyday use

| What you want | What to do |
| --- | --- |
| Watch it live | Click the **Paper day trader** window on the taskbar |
| See past activity | Open `data\logs\day_trader.log` |
| Open the dashboard | Double-click `deploy\windows\open_dashboard.bat`, then click **Compare Accounts**. It is read-only while the trader runs |
| Change what it runs | Edit `deploy\windows\trader_args.txt` (one line), close the trader window, then run `Start-ScheduledTask -TaskName PaperDayTrader` in PowerShell |
| Stop it | Close the **Paper day trader** window |
| Stop it starting at sign-in | `powershell -ExecutionPolicy Bypass -File deploy\windows\uninstall.ps1` |

Options for `trader_args.txt`:

- `--compare-cap 10` runs two accounts side by side: unlimited trades vs. capped at 10 a day.
- `--compare-strategies` runs one account per strategy.
- Leave the file empty to run a single account.

Any option from `python -m bot.day_trader --help` can go on that one line.

## After a restart or Windows update

The trader starts again when you sign in. If the PC restarts while you are away
and sits at the sign-in screen, the trader will not run until you sign in. For
a PC that runs unattended in a safe place, you can set Windows to sign in
automatically (search "netplwiz"), but only do that if you are comfortable with
anyone at the PC being able to use it. In Windows Update settings, set **Active
hours** to cover the market day so updates do not restart it mid-session.

## Updating the code later

In PowerShell, in the project folder:

```
git pull
.venv\Scripts\pip install -r requirements.txt
```

Then close the trader window and run `Start-ScheduledTask -TaskName PaperDayTrader`.

## Backups

Your paper accounts live in the `data` folder on this PC only (not on GitHub).

```
powershell -ExecutionPolicy Bypass -File deploy\windows\backup.ps1
```

This saves a dated zip in `C:\Users\YOU\paper-trader-backups` and keeps the
newest 14. Copy one somewhere else now and then. To restore, close the trader
window, then extract a backup zip into the project's `data` folder.

## Bringing over results from the Codespace

In the Codespace, stop the trader and run `bash deploy/backup.sh`, then
download the `.tar.gz` it prints. Windows can unpack it with
`tar -xzf data-XXXX.tar.gz -C C:\paper-trading-bot` in PowerShell. Do this
before starting the trader here, and do not run the trader in two places at once.

## If something goes wrong

- **The installer stops with an error:** copy the exact message and ask for help.
- **"Python was not found":** reinstall Python and tick "Add python.exe to PATH", then open a new PowerShell window.
- **Lots of "data problem" lines in the log:** Yahoo is throttling requests. It usually clears by itself.
- **The dashboard says the runner is running but you stopped it:** wait a minute and refresh. If it persists, delete `data\auto_trader.lock` (or the `runner.lock` file in the experiment folder).
