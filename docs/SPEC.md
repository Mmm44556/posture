# 技術規格（SPEC）

## 1. 架構

```
 ┌──────────────── tracker（Python，arm-tracker stream） ────────────────┐
 │ 相機/影片/圖片 ─▶ MediaPipe 姿態 ─▶ One Euro ─▶ retarget ─▶ placement   │
 │        │            └─▶ 體型貼合（長度、寬度）、站位、手勢               │
 │        └──▶ MediaPipe 分割（與姿態重疊執行）─▶ 遮擋遮罩、label、光線    │
 └───────────────┬──────────────────────────────────┬────────────────────┘
       UDP JSON 姿勢封包（127.0.0.1:50555）       mmap ring（本機檔案，D-29）
                 ▼                                  ▼
 ┌──────── app（Unity 6 + URP，packages/com.armirror.tracking + Assets/） ─┐
 │ PoseReceiver ─▶ PoseApplier（隱藏的追蹤骨架）─▶ AvatarDriver（Humanoid）│
 │ FrameRingReader ─▶ CameraBackground（背景、前景遮擋、背景 plate）       │
 │ CameraLight、MirrorDisplay（唯一一次鏡像）、app 自己的內容與 UI          │
 └────────────────────────────────────────────────────────────────────────┘
```

- 格式細節在 `docs/PROTOCOL.md`。畫面 ring 預設：macOS `/tmp/armirror.ring`；Windows `%LOCALAPPDATA%\armirror\armirror.ring`（D-29）。
- tracker 不知道有哪個 app，也不等 app；app 不知道 tracker 怎麼算，只讀協定。
- 一次只跑一個 app（共用 port 與 ring 檔）。

### 效能預算（Mac M4，1080p 相機）
| 階段 | 預算 |
|---|---|
| tracker 每幀（姿態 + 分割重疊 + 其他） | ≤ 33 ms（≥ 30 fps） |
| 相機到畫面總延遲 | < 100 ms |
| app 輸出 | ≥ 30 fps（目標 60） |

## 2. tracker（`tracker/src/arm/`）

### 2.1 資料流（`service/stream.py`，`run_stream`）
每幀：讀來源 → `vision_step`（姿態，分割在另一個執行緒跟它重疊）→ One Euro 平滑 → retarget → placement → 體型貼合、光線、手勢、站位 → 寫 ring（畫面、遮罩、label）→ 送封包。來源是影片時依 PTS 控速（`--fast` 不控速），`--loop` 重播。

CLI：
```
arm-tracker [--config config.toml] [--set key=value ...] stream
    --source webcam[:N] | 影片 | 圖片資料夾   [--loop] [--fast] [--max-frames N]
    [--no-frames] [--no-mask] [--no-light] [--no-body-fit]
```
設定在 `config.py`：`camera`、`pose`、`filter`、`bridge`（port、ring、遮罩、光線、體型貼合、label 的開關）、`assets_dir`、`models_dir`。路徑相對於 `tracker/`。

### 2.2 `core` 模組
| 模組 | 做什麼 |
|---|---|
| `capture.py` | `WebcamSource`、`VideoSource`（時間戳用 PTS）、`ImageSequenceSource`；`CameraIntrinsics`，沒有校正時用水平 FOV（預設 60°）估 |
| `calibration.py` | 棋盤格相機校正（`tools/calibrate_camera.py`） |
| `pose.py` | MediaPipe `PoseLandmarker`（VIDEO 模式，`num_poses=2`），主角鎖定：軀幹框面積 × 靠近中央，連續 N 幀被超越才換人 |
| `landmarks.py` | 33 點的索引與名稱、world 座標軸向（以 fixture 驗證後寫在註解）、轉 glTF 慣例 |
| `segment.py` | MediaPipe `selfie_multiclass_256x256`；遮擋遮罩 = 頭髮 + 臉 + 手部圓形內的皮膚；`occluder_alpha` 羽化；person / clothes 機率給 label |
| `vision.py` | `vision_step`：姿態與分割重疊執行 |
| `filters.py` | One Euro（world 與 image landmark），低 visibility 沿用上一幀 |
| `rig.py`、`rig_gltf.py` | 追蹤骨架 `Rig`（關節、父、靜止 TRS、IBM）、FK、`rom_poses`；從 glb 讀骨架 |
| `retarget.py` | landmark → 22 關節相對靜止姿勢的局部旋轉（2.3） |
| `placement.py` | 骨架在相機空間的位置與朝向（2.4），`matrix_gl` |
| `bodyfit.py` | 七段長度、七個正面寬度、MediaPipe 偏差修正、`fit_rig`（D-26） |
| `lighting.py` | 從畫面估環境光顏色與強度（D-23） |
| `gestures.py` | 是否面向相機、手部中心（D-24） |
| `guidance.py` | 站位提示代碼（D-24） |
| `bridge.py` | 封包、UDP 送出、Unity 座標換算參考實作 |
| `frame_mmap.py` | 畫面 ring 的寫入與讀取 |
| `face.py` | MediaPipe FaceLandmarker（478 點，`--face` 才載入）、臉部封包（D-28） |
| `quat.py` | `[w,x,y,z]` 四元數工具 |
| `synthetic.py` | 合成 landmark：FK 擺姿勢 → 33 點，可加雜訊；測試與 fixture 用 |

### 2.3 Retarget
輸入相機座標的 world landmark；輸出每個關節相對靜止姿勢的局部旋轉（同 `rom_poses.json` 的定義）。

| 骨頭 | 目標方向（MediaPipe 索引） |
|---|---|
| pelvis | 左右髖（23, 24）連線 + 髖中點到肩中點 |
| spine_01..03 | 髖中點 → 肩中點，旋轉平均分到三節（D-14） |
| neck_01、head | 肩中點 → 兩耳中點（7, 8）；頭的朝向用鼻（0）與兩耳 |
| clavicle_* | 依肩點抬升量，限制 ±15° |
| upperarm_* / lowerarm_* | 肩（11/12）→ 肘（13/14）/ 肘 → 腕（15/16） |
| hand_* | 腕 → 食指根與小指根中點 |
| thigh_* / calf_* | 髖 → 膝（25/26）/ 膝 → 踝（27/28） |
| foot_* | 踝 → 腳尖（31/32），腳跟（29/30）輔助 |
| ball_* | 固定靜止姿勢 |

做法：轉到 glTF 慣例後從根往下走，每根骨頭算從靜止方向到目標方向的 swing；有第二參考軸的（pelvis、spine_03、head、hand）再加 twist；手肘、膝蓋是單軸鉸鏈（0–150°），上臂、大腿的 twist 用封閉解（`hinge_twist`，D-14）。前臂 roll 不估（沒有 twist 骨）。

### 2.4 Placement
`cv2.solvePnP`：3D 點 = 目前姿勢下骨架的肩、髖、膝、踝（已依體型貼合的比例），2D 點 = 對應的 image landmark。解平移與整體旋轉，旋轉和 retarget 的 pelvis 朝向加權融合，再用 One Euro 平滑。

### 2.5 測試
- 合成 fixture（`fixtures/synthetic/`）：骨架 FK 擺出 `rom_poses` 與隨機動作，轉成 33 點，加可控雜訊。測 retarget 往返、濾波、placement、體型貼合。
- 渲染 fixture（`fixtures/rendered/`）：CC0 身體的渲染圖（含兩人同框），給 MediaPipe 實際跑。
- 真人錄影（`fixtures/real/`，`[HUMAN]` 用 `tools/record_fixture.py` 錄）。
- 協定：`test_bridge.py`（封包、往返 FK、fixture 過期檢查）、`test_frame_mmap.py`（ring 格式、跨行程）、`test_service_stream.py`（整條串流）。
- `test_core_isolation.py`：`arm.core` 不 import `arm.service`。
- `test_check_licenses.py`：runtime 依賴的授權。
- 標記：`slow`（`make test-fast` 跳過）、`m4`（數字只在 M4 有意義）。

### 2.6 效能量測（`tools/bench.py`，`make bench`）
`run_stream(on_frame=...)` 每幀回報各階段耗時（`stream.STAGES`）：`read`、`pose`、`segment`、`vision`（姿態與分割重疊的牆鐘時間，`pose`、`segment` 都在它裡面）、`mask`（遮罩羽化與 label）、`widths`、`bodyfit`、`filter`、`retarget`、`placement`、`packet`、`light`、`ring`、`send`、`total`。bench 用不控速的影片跑，前 30 幀不算，輸出每個階段的 p50/p95/max。用自己的 ring 檔和 UDP port，不會干擾正在跑的 app。

## 3. 共用 Unity 套件（`packages/com.armirror.tracking`）

asmdef `ArmMirror.Tracking`（namespace `ArmMirror`），依賴 glTFast、Input System、URP、uGUI。

| 元件 | 做什麼 |
|---|---|
| `PosePacket` | 封包的 C# 型別（`JsonUtility`） |
| `PoseReceiver` | 背景執行緒收 UDP，只留最新 `seq`，偵測 tracker 重啟 |
| `PoseConvert` | glTF → Unity 座標（唯一的換算點） |
| `PoseApplier` | 把封包套到隱藏的追蹤骨架（`Runtime/Models/Body/tryon_body_v1.glb`）；設定場景相機的位置與投影；沒人時隱藏 |
| `AvatarDriver` | 追蹤骨架 → 任意 Humanoid 角色，22 根骨頭 1:1，初始化時對齊靜止方向（D-21）；可選把 Hips 對齊 pelvis |
| `FrameRingReader` | 讀 ring（seqlock），依 `seq` 取畫面、遮罩、label |
| `CameraBackground` | 背景四邊形（放在相機前 18 m，四角落在影像四角的視線上，和 3D 投影同一套幾何）；前景遮擋層（`CameraForeground`）；從沒有人的像素累積背景 plate（`PlateUpdate`）並在露邊處補（`LeakFill`，D-26） |
| `CameraLight` | 依封包 `light` 調平行光與環境光（D-23） |
| `MirrorDisplay` | 場景未鏡像地畫進 RenderTexture，全螢幕 RawImage 用 `uvRect=(1,0,-1,1)` 翻轉（唯一一次鏡像） |
| `DwellSelector` | 停留觸發（手停在目標上 1 秒才算），給手勢選單用 |
| `FacePacket`、`FaceReceiver` | 臉部封包的型別與接收（port 50556，只留最新的，D-28） |
| shader | `CameraBackground`（寫深度，否則天空盒會蓋過）、`CameraForeground`、`DepthOnly`（只寫深度的遮擋體）、`PlateUpdate`、`LeakFill` |

測試 `ArmMirror.Tracking.Tests`：`PoseRoundTripTests`（讀 `pose_roundtrip.json`，關節位置與 Python FK 一致）、`FrameRingTests`（讀 `ring_fixture.bytes`）、`FacePacketTests`（讀 `face_packet.json`）、`CameraLightTests`、`LeakFillTests`。

## 4. apps/dressing（AR 試穿鏡）

asmdef `ArmMirror.Dressing`，場景 `Assets/Scenes/ArmMirror.unity`。

| 元件 | 做什麼 |
|---|---|
| `DressingRoom` | 15 套 MakeHuman FBX 的 SMR 依骨頭名稱重綁到每個性別一副 host 骨架（m01 / f01，各帶 `AvatarDriver`）；身體遮擋體 = 所有穿著件共同保留的身體三角形 − 手（只寫深度、內縮 4 mm）（D-25） |
| `Dressing` | 分槽（上衣、下身、連身、鞋）與造型切換 |
| `BodyFit` | 依封包 `fit` 調 host 子關節位置（長度），依 `girth` 改每個 SMR 的 bindpose（寬度，只作用在被衣服蓋住的部位；手臂上限 `armGirthMax`）（D-26） |
| `ClothSolver`、`GarmentCloth` | Burst PBD 布料（D-22），粒子是焊接過的頂點，權重從開口推 |
| `MirrorUI` | 造型與部位縮圖欄、停留觸發、手部游標、站位提示、HUD、2D landmark 疊圖、按鍵說明 |
| `ArmWaveTest` | 沒有 tracker 時讓角色揮手的測試元件 |

按鍵：←/→ 造型、T 上衣、B 下身、S 鞋、G 性別、A 配件、P 疊圖、H HUD、M 鏡像、X 前景遮擋、L 光線、K 露邊補丁、W 手臂寬度上限、F 全螢幕、Q 離開。

素材：`Assets/Characters/`（`docs/ASSETS.md` §3）。

測試 `ArmMirror.Dressing.Tests`：`DressingTests`、`BodyFitTests`、`AvatarRetargetTests`、`ClothSolverTests`（凍結的 `cloth_fixture.json`）、`GarmentClothTests`。

## 4b. apps/face_tracking（臉部追蹤，基礎版）

asmdef `ArmMirror.FaceTracking`，場景 `Assets/Scenes/FaceTracking.unity`（由 `ArmMirror/Build Face Tracking Scene` 選單或 batch mode 的 `FaceSceneBuilder.Build` 產生）。

| 元件 | 做什麼 |
|---|---|
| `FaceTrackingView` | 自己建 UI：從 ring 讀相機畫面顯示成全螢幕（鏡像、維持比例），疊上 `FaceReceiver` 收到的 478 點，左上角狀態列（相機、fps、臉部封包、按鍵） |
| `FaceLandmarkGraphic` | uGUI Graphic，把正規化座標畫成小方塊（`MapPoint`：未鏡像、y 向下 → 畫面位置） |

執行：`cd tracker && uv run arm-tracker stream --source webcam --face --no-mask`（`--no-mask` 可省下分割的時間給臉部模型；不加也能顯示，畫面一律不透明）。按鍵：M 鏡像、H 狀態列。

測試 `ArmMirror.FaceTracking.Tests`：`FaceLandmarkGraphicTests`（座標對應與鏡像）。

## 5. 加一個新 app
1. 用 Unity Hub 在 `apps/<name>` 建 Unity 6000.6.12f1 的 URP 專案。把 `apps/dressing/.gitignore` 複製過去（有 LFS 素材的話也複製 `.gitattributes`）。
2. `Packages/manifest.json` 加：
   ```json
   "com.armirror.tracking": "file:../../../packages/com.armirror.tracking"
   ```
   以及 `"testables": ["com.armirror.tracking"]`。
3. 場景最少要有：
   - `PoseReceiver`、`PoseApplier`（指到套件裡的追蹤骨架 glb）、場景相機；
   - 要相機畫面時加 `FrameRingReader` + `CameraBackground`，要鏡像時加 `MirrorDisplay`，要配合環境光時加 `CameraLight`；
   - 要驅動自己的角色時加 `AvatarDriver`（角色要匯入成 Humanoid）。
4. app 自己的程式放 `Assets/<Name>/Scripts`，asmdef `ArmMirror.<Name>`，引用 `ArmMirror.Tracking`；測試 asmdef `ArmMirror.<Name>.Tests`。
5. 需要新的追蹤資料時，在 tracker 加可選欄位（`docs/PROTOCOL.md` 開頭的規則）。
6. 在 `docs/DECISIONS.md` 記一筆，在 `docs/PLAN.md` 開任務。
