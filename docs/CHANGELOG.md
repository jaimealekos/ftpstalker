# Changelog

## 1.1.0 — 2026-12-27

First public version.

- Alerts by email, Telegram, ntfy, webhook or a bell in the panel, with rules per kind of change, name, folder and importance, tried against the stored history.
- Alerts of its own for each server, or none.
- New logo and new look of the panel, in dark and light.
- A folder without read permission no longer blocks every scan after the first one.
- File names with invalid characters no longer make a server fail.
- A new link to a folder no longer records false additions and deletions.
- Deleting a server during a scan no longer mixes its data with those of another.
- Changing the host or the path of a server starts a new reference snapshot instead of recording false changes.
- The installer updates piece by piece and never moves the data folder.

## 1.0.0 — 2026-08-25

- Scheduled scans over FTP and FTPS, change history, explorer and comparison of snapshots in a web panel.
