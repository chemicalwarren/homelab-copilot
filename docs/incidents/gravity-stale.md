# Gravity list went stale

This is a fictional example for the docs. It is not a report of a real outage, and it does not describe a specific person or network. Addresses below are the project's usual placeholders.

## Summary

Pi-hole on `pi` (`192.168.1.10`) was still blocking, but the blocklist had not been rebuilt for about nine days. Clients kept resolving. Newly published domains in the upstream lists were not blocked. DNS itself was fine.

## Timeline

| When | What |
| --- | --- |
| Day 0 | The weekly `pihole -g` timer did not run. `journalctl -u pihole-FTL` shows the last successful gravity run, then silence. |
| Day 9 | The `pihole_gravity_stale` rule opened. Blocking was still enabled. |
| Day 9 | A person ran `pihole -g` from the Pi-hole host. The age metric dropped and the alert resolved on the next poll. |

## What the agent is allowed to do

It can read the Pi-hole summary and the FTL journal. It must not change blocking, flush logs, or start a gravity rebuild. Those are mutating. The runbook says to run `pihole -g` by hand and to check why the timer stopped (a full disk and a failed DHCP lease are the two usual reasons on a small Pi).

## What would have prevented it

Keep the gravity timer enabled, and alert on age rather than on "is DNS up". DNS can be healthy while the lists are old.
