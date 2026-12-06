# tracker

The ARMirror tracking service (D-27): opens the camera, runs MediaPipe pose and segmentation,
retargets onto the tracking skeleton `TRYON_RIG_v1`, and streams the result to the running app
(`apps/*`, Unity) over loopback UDP (pose packets) and a file-backed mmap ring (camera frames,
masks, labels).

```sh
uv sync
uv run python tools/fetch_models.py          # models/ (not in git)
uv run arm-tracker stream --source webcam    # then press Play in the app
uv run pytest -q
```

See `../docs/SPEC.md` (architecture) and `../docs/PROTOCOL.md` (packet and ring format).
