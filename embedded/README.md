# Embedded Workspace

This directory is the team-owned execution layer for embedded work.

- Keep project code, scripts, configs, and shared calibration here.
- Keep LeRobot itself as an external dependency, not as a copied source tree.
- Keep raw data, rosbags, checkpoints, and local-only calibration out of git.
- Keep long-form team documents in `/home/gunho/project/docs`, not inside this repo tree.

## Layout

```text
embedded/
  src/embedded/
    lerobot_bridge/
    ros2_bridge/
    teleop/
  scripts/
  config/
    robots/
    cameras/
    teleop/
  calibration/
    shared/
    local/
```

## Notes

- `calibration/shared/` is for team-approved values.
- `calibration/local/` is for per-device temporary values and stays untracked.
- Team setup and execution steps should be documented under `/home/gunho/project/docs`.
