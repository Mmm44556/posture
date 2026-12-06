# Real-person recordings (T-36, [HUMAN])

Record with `uv run python tools/record_fixture.py --name <take>`. The camera must be in place; press q/Esc to stop early. Each take writes `<take>.mp4` (unmirrored) and `<take>.landmarks.json` (MediaPipe results per frame).

| Take | Content (SPEC 5) | Length |
|---|---|---|
| `front_slow` | facing the camera, slow movements of arms, legs and torso | 20–30 s |
| `turn_side` | turning around and standing side-on | 20–30 s |
| `fast_raise` | fast movements, raising the hands | 20–30 s |

Note the conditions of each take here (camera model, resolution, distance, lighting, clothing, background).

Files over 20 MB go in Git LFS or external storage, and their location goes in this README (CLAUDE.md).
