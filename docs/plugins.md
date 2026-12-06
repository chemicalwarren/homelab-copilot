# Collector plugins

Third-party collectors are discovered with the entry-point group `homelab_copilot.collectors`.

```toml
[project.entry-points."homelab_copilot.collectors"]
room_sensor = "room_sensor:RoomSensorCollector"
```

The object may be a `Collector` subclass, an instance, or a zero-argument factory. Set `plugins.enabled: false` to ignore them, or `plugins.allow: [room_sensor]` to load one by entry-point name.

The example in [examples/room_sensor](https://github.com/chemicalwarren/homelab-copilot/tree/main/examples/room_sensor) skips when no sensor is configured, which is the same contract as the built-in collectors.

```bash
pip install -e examples/room_sensor
homelab-copilot check
```
