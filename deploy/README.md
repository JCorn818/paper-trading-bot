# Running the day trader all day, every day (paper money only)

This sets the trader up on a computer that stays on, so it no longer depends on
a Codespace or your own laptop. It trades **simulated money only**. There are
no brokerage passwords or API keys anywhere in this project.

## What you need

One of these, running Linux with systemd (Ubuntu, Debian or Raspberry Pi OS):

- an old PC, a mini PC, or a Raspberry Pi 4/5 at home that you can leave on, or
- a rented cloud server (any Ubuntu 22.04 or newer will do).

I'd pick 2 GB of memory or more. I have not measured how much it uses.

On Windows or Mac, use `deploy/run_forever.sh` inside `tmux` instead (see the
bottom of this file).

**A warning about Yahoo Finance.** The bot's market data comes from Yahoo's
free service. Yahoo tends to throttle or block traffic from cloud-server
addresses more than from home internet connections. If you see lots of
"data problem" lines in the log, that is why. A home machine is the safer
choice until the bot is connected to a proper data feed.

## Install (about 10 minutes)

1. Get the code onto the machine and go into the folder:
   ```
   git clone https://github.com/JCorn818/paper-trading-bot.git
   cd paper-trading-bot
   ```
2. Run the installer **without sudo** (it asks for your password only when needed):
   ```
   bash deploy/install.sh
   ```
   It sets up Python, runs the tests, and installs two background services:
   the trader and (optionally) a dashboard. To see what it would do without
   changing anything, run `bash deploy/install.sh --dry-run` first.
3. Check that it is running:
   ```
   sudo systemctl status paper-trader
   journalctl -u paper-trader -f
   ```
   (Ctrl+C stops the live view, not the trader.) Outside US market hours
   (9:30 a.m. to 4 p.m. Eastern, weekdays) you will see "Market closed...
   Waiting...". That is normal. After the open, the first scan of the whole
   market takes a few minutes.

From now on it starts when the machine boots and restarts itself 30 seconds
after any crash.

## Everyday commands

| What you want | Command |
| --- | --- |
| Is it running? | `sudo systemctl status paper-trader` |
| Watch what it is doing | `journalctl -u paper-trader -f` |
| Yesterday's activity | `journalctl -u paper-trader --since yesterday` |
| Stop it | `sudo systemctl stop paper-trader` |
| Start it again | `sudo systemctl start paper-trader` |
| Apply new settings | `sudo systemctl restart paper-trader` |

## Changing what it runs

Edit `deploy/trader.env`. The main line is `TRADER_ARGS`:

- `TRADER_ARGS="--compare-cap 10"` runs two accounts side by side: unlimited trades vs. capped at 10 a day.
- `TRADER_ARGS="--compare-strategies"` runs one account per strategy.
- `TRADER_ARGS=""` runs a single account.

Any option from `python -m bot.day_trader --help` can go in that line. Then run
`sudo systemctl restart paper-trader`. The file is never uploaded to GitHub.

## Viewing the dashboard

The dashboard only accepts connections from the machine itself, because it has
no password. **Do not open its port to the internet.** To see it from your own
computer, make a private tunnel:

```
ssh -L 8501:localhost:8501 YOUR_USER@THE_MACHINES_ADDRESS
```

Leave that window open, then browse to http://localhost:8501 and click
**Compare Accounts**. If you are sitting at the machine itself, just open
http://localhost:8501 in its browser. The page is read-only and refreshes
every 15 seconds while the trader is running.

## Updating the code later

```
cd paper-trading-bot
git pull
.venv/bin/pip install -r requirements.txt
sudo systemctl restart paper-trader paper-dashboard
```

## Backups

The paper accounts live in the `data/` folder on this machine only (it is not
on GitHub). Make a backup copy:

```
bash deploy/backup.sh
```

It saves a dated archive in `~/paper-trader-backups` and keeps the newest 14.
To do it automatically once a day on weekdays, run `crontab -e` and add:

```
30 18 * * 1-5 bash /home/YOUR_USER/paper-trading-bot/deploy/backup.sh
```

Copy an archive off the machine now and then, so one broken disk cannot erase
weeks of results.

## Moving the accounts you already have in the Codespace

Only needed if you want to keep results from before. In the Codespace, stop
the trader (Ctrl+C), run `bash deploy/backup.sh`, and download the `.tar.gz`
file it prints. Copy it to the new machine, then:

```
sudo systemctl stop paper-trader
tar -xzf data-XXXXXXXX-XXXX.tar.gz -C ~/paper-trading-bot
sudo systemctl start paper-trader
```

Do not run the trader in the Codespace and on the new machine at the same
time: they would keep two separate sets of accounts and both hit Yahoo.

## Stopping and removing it

```
bash deploy/uninstall.sh
```

This removes the background services. Your `data/` folder is not touched.

## Safety notes

- It is paper trading only. Nothing here can place a real order.
- Keep the machine's system updates on, and use SSH keys instead of a password if it is on the internet.
- If you add an `ANTHROPIC_API_KEY` for the optional AI filter, it goes in `deploy/trader.env`. That file is private to your user (permissions 600) and ignored by git. The AI filter costs money per call and is off unless you add `--ai`.

## Windows PC

See `deploy/windows/README.md`. It has its own installer, which starts the trader at sign-in.

## No systemd? (Mac, or anything with bash)

```
tmux new -s trader
bash deploy/run_forever.sh --compare-cap 10
```

Detach with Ctrl+B then D, and it keeps running. Reattach with
`tmux attach -t trader`. Unlike the service, this does not
start by itself after a reboot.
