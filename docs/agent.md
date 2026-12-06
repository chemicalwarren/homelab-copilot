# Agent mode

`homelab-copilot agent` asks Grok to investigate one alert. The model may call only these tools:

- `snapshot`
- `alerts`
- `journal_tail`
- `service_status`
- `apt_policy`

Unit names and package names are checked against a strict pattern before any command runs. A tool name outside that list, including anything that would restart a service or install a package, returns `refused` and is written to the audit log as `tool.refused`.

The final answer is a JSON runbook: summary, risk (`low`, `medium`, `high`), steps, and rollback. A step with `effect: mutating` is rendered with an approval button. Approving writes a row to the audit log and does not run the command. You run it yourself, if you still want to, after reading the rollback line.

Demo mode scripts the same loop with the mock provider so you can see the tool trace and the approval gate with no API key.

```bash
homelab-copilot agent --demo --rule homebridge_node_upgrade
```

The dashboard button is **Investigate**.
