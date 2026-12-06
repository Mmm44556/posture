# face_tracking（尚未開始）

臉部追蹤 app 的位置。建立方式見 `docs/SPEC.md` §5「加一個新 app」。

目前的封包沒有臉部資料（只有 MediaPipe 33 點身體 landmark 中的鼻、眼、耳、嘴角，在 `lm2d`）。要做臉部表情或頭部姿態，需要先在 tracker 加一個可選欄位（例如 MediaPipe Face Landmarker 的 blendshape），並在 `docs/PROTOCOL.md` 和 `docs/DECISIONS.md` 記錄。
