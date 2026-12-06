# face_tracking（基礎版）

用 tracker 的臉部追蹤（MediaPipe FaceLandmarker，478 點）在鏡像的相機畫面上畫出 2D landmark。之後的臉部功能從這裡往上做。

## 執行
1. 啟動 tracker（要加 `--face`；這個 app 不需要遮擋遮罩，可加 `--no-mask` 省時間；不加也能正常顯示）：
   ```sh
   cd tracker
   uv run python tools/fetch_models.py      # 第一次，或還沒有 face_landmarker.task 時
   uv run arm-tracker stream --source webcam --face --no-mask
   ```
2. Unity Hub 加入並打開 `apps/face_tracking`，開 `Assets/Scenes/FaceTracking`，按 Play。
3. 按鍵：M 鏡像、H 隱藏狀態列。

場景不見或要重建：選單 **ArmMirror → Build Face Tracking Scene**。

## 結構
- `Assets/FaceTracking/Scripts/FaceTrackingView.cs`：讀 ring 的相機畫面、收臉部封包、建 UI。
- `Assets/FaceTracking/Scripts/FaceLandmarkGraphic.cs`：把點畫成小方塊。
- 共用套件提供 `FaceReceiver`、`FacePacket`、`FrameRingReader`。
- 封包格式：`docs/PROTOCOL.md` §5。要加 blendshape、3D 點等資料時，在封包加可選欄位（同時改 `tracker/src/arm/core/face.py`、`FacePacket.cs`、協定文件與 fixture）。
