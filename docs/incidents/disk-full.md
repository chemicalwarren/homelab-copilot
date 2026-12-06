# Root filesystem filled up

This is a fictional example for the docs. It is not a report of a real outage. The host in the story is `pi` at `192.168.1.10`.

## Summary

`/` reached 96% full. Journald was the largest new consumer: a Homebridge plugin had been logging a reconnect loop for two days. Apt could not unpack a security update. The box stayed up. SSH still worked.

## Timeline

| When | What |
| --- | --- |
| Day 0 | A camera plugin started logging one line per second. |
| Day 2 | The disk rule crossed its threshold. Pending apt upgrades sat uninstalled. |
| Day 2 | `journalctl --vacuum-size=200M` freed enough space to install the update. The plugin's log level was lowered. The alert cleared on the next poll. |

## What the agent is allowed to do

It can read `df`, the largest directories if a collector exposes them, and the journal tail. Vacuuming the journal and deleting files are mutating. The runbook lists them as approval steps and does not run them.

## What would have prevented it

A journald `SystemMaxUse` cap, and a rule that fires while there is still room to install packages. Waiting until apt fails is later than it needs to be.
