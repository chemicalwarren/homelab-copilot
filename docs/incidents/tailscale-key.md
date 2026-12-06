# Tailscale node key near expiry

This is a fictional example for the docs. It is not a report of a real outage. The tailnet name `example-tailnet.ts.net` and the address `100.64.0.1` are placeholders.

## Summary

`tailscale status --json` reported the node key on `pi` would expire in six days. Peers could still connect. If the key had lapsed, the Pi would have dropped off the tailnet and the dashboard, which is bound to localhost, would only have been reachable on the LAN.

## Timeline

| When | What |
| --- | --- |
| Day 0 | The key-expiry rule opened. No peer was offline because of this. |
| Day 1 | An admin re-authenticated the node with `tailscale up` from the LAN. The expiry moved out. The alert resolved. |

## What the agent is allowed to do

It can read `tailscale status --json`. It must not run `tailscale up`, change routes, or expire a key. Re-authentication needs a person at the machine or an existing admin console.

## What would have prevented it

Disable key expiry for a headless Pi that is already locked down, or calendar the renewal before the rule's warning window. A key expiry is not an outage yet. It is the week you still have to fix it.
