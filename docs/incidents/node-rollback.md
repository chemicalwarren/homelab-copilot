# Node.js rollback

This is the reference incident that ships with the demo. Hostnames and addresses are placeholders (`pi`, `192.168.1.10`, `pi.example-tailnet.ts.net`). It is not a report from a specific person's network.

## Summary

On a Raspberry Pi 5 running Debian 12, apt upgraded `nodejs` from 20.18.1 to 22.21.0. Homebridge then failed to load `homebridge-camera-ffmpeg` because the native addon was built for a different `NODE_MODULE_VERSION`. The package was rolled back to 20.18.1 and held with `apt-mark hold nodejs`. The bridge came back. The hold is still an open alert so the next unattended upgrade does not repeat the jump.

## Timeline

| When | What |
| --- | --- |
| T+0 | `apt` installed Node.js 22.21.0. The previous version was 20.18.1. |
| T+1 min | `homebridge.service` logged `NODE_MODULE_VERSION` mismatch in `homebridge-camera-ffmpeg` and failed to load the plugin. |
| T+24 min | Node was reinstalled at 20.18.1 and marked held. The bridge started. |
| Later | Gravity on Pi-hole was already stale, and one Tailscale peer (`phone`) was offline. Those are separate alerts in the same demo snapshot. |

## What the agent is allowed to do

`homelab-copilot agent` may read the journal, `systemctl show`, and `apt-cache policy`. The runbook includes one mutating step, reinstalling the held Node package. That step is labeled so a person has to approve it. Approval writes an audit row. The process does not run the command.

## What would have prevented it

Pin Node to the major version the native plugins were built for, and let the plugin update before the runtime does. A hold is a brake, not a plan: revisit it when `homebridge-camera-ffmpeg` publishes a build for the newer `NODE_MODULE_VERSION`.
