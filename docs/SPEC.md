# 技術規格（SPEC）

## 1. 目標與範圍

### v1 要做到
- 單人站在鏡子前，畫面即時顯示他穿上選定的上衣、外套、褲子、鞋子（可組合）。
- 衣服跟著身體動作，延遲低、不抖；手、頭髮、臉在衣服前面時正確遮擋。
- 依使用者體型自動調整衣服大小（8 個體型參數中的 6 個）。
- 可在 Mac M4 上以 1080p、≥ 30 fps 執行；所有功能都能 headless 用影片檔測試。

### v1 不做
- 多人同時試穿（只鎖定一位主角）。
- 尺寸推薦（「你穿 M 還是 L」）。
- 拍照生成（M9 只做關閉狀態的接口）。
- 臉部配件、手指追蹤。

### 效能預算（Mac M4，1080p）
| 階段 | 預算 |
|---|---|
| 相機 + 姿態 + 分割（視覺程序） | ≤ 33 ms / 幀（≥ 30 fps） |
| retarget + 蒙皮 + 碰撞（主程序） | ≤ 5 ms |
| 布料（有 sim 的衣服） | ≤ 4 ms |
| 渲染 + 合成 | ≤ 10 ms |
| 相機到畫面總延遲 | < 100 ms（含預測補償後） |
| 輸出幀率 | ≥ 30 fps（目標 60 fps，追蹤 30 fps + 插值） |

## 2. 架構

```
 ┌──────────── 程序 A：vision（src/arm/core） ────────────┐
 │ FrameSource ─▶ PoseBackend ─▶ Segmenter                 │
 │ (webcam/影片/圖片序列)  (MediaPipe｜rtmlib)  (MediaPipe)    │
 │        └──────▶ 寫入 SharedMemory ring buffer ◀──────┘   │
 └──────────────────────────────────────────────────────────┘
                 │ FramePacket（影格、landmarks、遮罩、時間戳）
                 ▼
 ┌──────────── 程序 B：app（src/arm/tryon） ──────────────┐
 │ 讀最新 FramePacket → OneEuro 平滑 → 預測補償            │
 │ → Retarget（landmarks → 22 關節旋轉 + 根位置）          │
 │ → BodyShape（量測 → 體型參數，只在校正時更新）           │
 │ → Skinning（LBS，Taichi/numpy）                          │
 │ → Collision（衣服推出身體外）                            │
 │ → Cloth（PBD，只對 _SIM_WEIGHT>0 的頂點）                 │
 │ → Renderer（pygfx，身體只寫深度當遮擋體）                 │
 │ → Compositor（衣服 RGBA + 相機畫面 + 前景遮罩）→ 鏡像輸出  │
 └──────────────────────────────────────────────────────────┘
```

- 兩個程序以 `multiprocessing.shared_memory` 傳資料，**不用 Queue pickle 影像**。
- 程序 A 掛掉時程序 B 顯示「重新連線中」並重啟 A（watchdog）。
- headless 模式：同一套管線，FrameSource 讀影片、Renderer 用離屏畫布、輸出 MP4/PNG。為了測試可重現，headless 模式可選擇單程序同步執行（`--sync`）。

## 3. 資料結構（`src/arm/core/types.py`）

```python
@dataclass
class Landmarks:
    image_xy: np.ndarray  # (33, 2) 像素座標，未鏡像
    world_xyz: np.ndarray  # (33, 3) 公尺，MediaPipe world 座標（軸向見 landmarks.py）
    visibility: np.ndarray  # (33,)  0..1
    timestamp_ms: int


@dataclass
class FramePacket:
    frame_id: int
    timestamp_ms: int
    image: np.ndarray  # (H, W, 3) uint8 RGB，未鏡像
    landmarks: Landmarks | None
    seg_classes: np.ndarray | None  # (h, w) uint8 類別圖（MediaPipe multiclass）
    timings_ms: dict[str, float]


@dataclass
class RigPose:
    rotations: dict[
        str, np.ndarray
    ]  # 關節名 -> [w,x,y,z]，相對於靜止姿勢、局部座標（同 rom_poses.json 定義）
    root_translation: np.ndarray  # (3,) 公尺，pelvis 在相機座標中的位置
    root_rotation: np.ndarray  # [w,x,y,z]
    confidence: dict[str, float]


@dataclass
class BodyShape:
    weights: dict[str, float]  # BS_* -> [-1, 1]
```

姿態後端統一輸出 MediaPipe 33 點格式；rtmlib 後端（選配）要轉換成同一格式，缺的點填 NaN、visibility 0。

## 4. 模組規格

### 4.1 FrameSource（`core/capture.py`）
- `WebcamSource(index, width, height, fps)`、`VideoSource(path, loop=False, realtime=False)`、`ImageSequenceSource(dir)`。
- 統一介面：`read() -> (frame_id, timestamp_ms, rgb) | None`。
- 影片來源的時間戳用影片 PTS，不用系統時間，讓測試可重現。
- 相機內參：`CameraIntrinsics(fx, fy, cx, cy, width, height)`。沒有校正資料時，用水平 FOV（預設 60°）估算；提供 `tools/calibrate_camera.py`（棋盤格，OpenCV）。

### 4.2 PoseBackend（`core/pose.py`）
- 介面：`process(rgb, timestamp_ms) -> Landmarks | None`。
- `MediaPipePose`：MediaPipe Tasks `PoseLandmarker`，`running_mode=VIDEO`，模型 `pose_landmarker_full.task`（可設定 `heavy`/`lite`），`num_poses=2`，回傳主角那一位。
- 主角鎖定：選「軀幹框面積 × 靠近畫面中央」分數最高者；已鎖定的人在連續 N 幀（預設 15）消失或分數被持續超越才換人。
- `RtmlibPose`（選配，T-34）：rtmlib + onnxruntime（Mac 上優先 CoreML execution provider），輸出轉 33 點格式；只提供 2D，world_xyz 由 MediaPipe 補或另做 lifting，v1 可只用在比較實驗。

### 4.3 Segmenter（`core/segment.py`）
- MediaPipe `ImageSegmenter`，模型 `selfie_multiclass_256x256`。類別：0 背景、1 頭髮、2 身體皮膚、3 臉部皮膚、4 衣服、5 其他（實際編號以模型 metadata 為準，寫進常數並加測試）。
- 只需要「前景遮擋」：頭髮、臉、手。手不能直接用「身體皮膚」類別（會把手臂也算進去而切掉袖子），而是用**手部區域遮罩**＝身體皮膚類別 ∩ 以手腕/手指 landmark 為中心的圓形區域（半徑依手掌大小）。
- 可降頻執行（例如每 2 幀一次），結果以時間平滑。

### 4.4 濾波與預測（`core/filters.py`）
- One Euro Filter（參數 `min_cutoff`, `beta`, `d_cutoff`），套在 world 與 image landmarks 上。
- 預測：依濾波後速度外推 `predict_ms`（預設 = 量測到的管線延遲，上限 60 ms）。
- 低 visibility（< 0.5）的點沿用上一幀並加大平滑。

### 4.5 Retarget（`core/retarget.py`）：landmarks → RigPose
輸入是相機座標的 world landmarks；輸出相對於靜止姿勢的局部旋轉（同 `rom_poses.json` 定義）。

**骨頭對應**（MediaPipe 索引）：
| 骨頭（父→子關節） | 目標方向 |
|---|---|
| pelvis 朝向 | 左右髖（23, 24）連線 + 髖中點到肩中點 |
| spine_01..03 | 髖中點 → 肩中點的方向，依比例分配到三節（扭轉也分配） |
| neck_01, head | 肩中點 → 兩耳中點（7, 8）；頭的朝向用鼻（0）與兩耳 |
| clavicle_* | 小幅：依肩點相對胸腔的抬升量，限制 ±15° |
| upperarm_* | 肩（11/12）→ 肘（13/14） |
| lowerarm_* | 肘 → 腕（15/16） |
| hand_* | 腕 → 食指根與小指根中點（19/20, 17/18） |
| thigh_* | 髖（23/24）→ 膝（25/26） |
| calf_* | 膝 → 踝（27/28） |
| foot_* | 踝 → 腳尖（31/32），以腳跟（29/30）輔助 |
| ball_* | 固定靜止姿勢（不估） |

**演算法**：
1. 把 landmarks 轉到 glTF 座標慣例（Y 上、公尺、角色面向相機時面向 +Z）。轉換矩陣寫成常數並用 fixture 驗證。
2. 從根開始依階層走：對每根骨頭，取得靜止姿勢的骨頭方向（`joints_v1.json`：子 − 父），轉到目前父關節的世界座標；計算從該方向到目標方向的最短弧旋轉（swing）。
3. 有第二參考軸的骨頭（pelvis、spine_03、head、hand）再加 twist：讓骨頭的側向軸對齊參考向量（例如肩線）。沒有參考軸的骨頭 twist = 0（包括前臂，見 ASSETS A9）。
4. 換算成相對於靜止姿勢的局部旋轉 `q = rest_local⁻¹ · (parent_world⁻¹ · bone_world)`，輸出 `[w,x,y,z]`。
5. 關節限制：手肘、膝蓋限制在單軸屈曲 0–150°；其他關節做角度上限夾制。
6. 根位置：見 4.8。

**體型縮放**：骨頭長度不從 landmarks 硬套。體型參數決定靜止骨架（含 `joint_delta_gltf`），retarget 只算方向。

### 4.6 BodyShape（`core/bodyshape.py`）
- 校正時機：使用者站定、正面、雙手微張（偵測到穩定 1 秒）時，收集 30 幀量測取中位數。
- 從 world landmarks 算：`shoulder_width`（兩肩距離換算到骨架定義：upperarm 關節間距）、`hip_width`、`leg_length`（髖→踝）、`arm_length`（肩→腕）；`chest_width`、`waist_width` 從分割遮罩的軀幹剪影寬度換算（需要相機內參與深度，深度用 pelvis 的 z）。
- 求解：`base + Δ·w ≈ measured`，對 `BS_shoulder_width, BS_chest, BS_waist, BS_hip, BS_thigh_girth, BS_leg_length` 做有界最小平方（`scipy.optimize.lsq_linear`，bounds [−1, 1]），加小的 L2 正則讓沒量到的參數趨近 0。`BS_belly`、`BS_arm_girth` 固定 0。
- 身高差異：整體縮放 `scale = 使用者身高估計 / 1.75`（從頭頂到腳估身高；腳不在畫面內時保留上一位使用者或 1.0），套用在整個骨架與網格。
- 輸出 `BodyShape` + `global_scale`。不要每幀更新（避免衣服忽大忽小）；使用者換人時重新校正。

### 4.7 素材載入（`tryon/assets.py`）
- 用 `pygltflib` 讀 glb，自行解析 accessor（**支援 sparse accessor**、normalized、byteStride）。
- 輸出：
  - `Rig`：關節名、父索引、靜止局部 TRS、inverse bind matrices。
  - `SkinnedMesh`：positions (V,3)、normals、uv、faces (F,3)、joints (V,4)、weights (V,4)（重新正規化）、morph deltas {name: (V,3)}、`region` (V,) int、`sim_weight` (V,)、材質（三張貼圖 + factor）。
  - `Garment`：上述 + `garment.json` 的描述。
- 檢查：rig 名稱必須是 `TRYON_RIG_v1`、關節順序與人體一致、inverse bind matrix 一致；不一致就拒絕載入並給清楚錯誤訊息。
- 快取：第一次載入後存成 `~/.cache/armirror/<sha1>.npz`，之後直接讀。

### 4.8 擺放與相機
- 渲染相機 = 實體相機內參（4.1），世界座標 = 相機座標（OpenCV 慣例轉成渲染器慣例要明確寫一個轉換函式並測試）。
- 根位置：用 `cv2.solvePnP` 求人體在相機座標中的位置，3D 點 = 目前姿勢下骨架關節（肩、髖、膝、踝）的位置（已含體型縮放），2D 點 = 對應的 image landmarks。只解平移 + 整體旋轉，旋轉與 retarget 的 pelvis 朝向做加權融合。
- 時間平滑根位置（One Euro）。

### 4.9 蒙皮（`tryon/skinning.py`）
- 每幀：FK 算 22 個關節世界矩陣 → `skin_mat[j] = world[j] @ ibm[j]` → 對身體與每件衣服做 LBS。
- 體型：`v_rest = v_base + Σ w_i · Δ_i`；關節靜止位置也加上 `Σ w_i · joint_delta_i`，並據此重算 inverse bind matrices。體型改變時才重算 `v_rest`，不是每幀。
- 實作：先寫 numpy 版本當參考（測試的真值），再寫 Taichi 版本（`ti.metal`），兩者輸出差異 < 1e-5 m。
- 法線用同樣的矩陣（3×3 部分）轉換後正規化。

### 4.10 碰撞推出（`tryon/collision.py`）
目的：消除 ASSETS A1–A4 那類穿模，成本要低。
- 預處理（載入時）：每個衣服頂點在靜止姿勢下找身體上最近的點，記錄身體三角形索引 + 重心座標 + 靜止間距 `d0`。
- 每幀：用蒙皮後的身體算出該點的位置 `p` 與法線 `n`；若 `dot(v − p, n) < d_min`（預設 `d_min = clamp(0.5·d0, 2 mm, 8 mm)`），把 `v` 沿 `n` 推到 `p + d_min·n`。
- 疊穿：外層衣服的 `d_min` 要加上內層衣服的 `ease`，確保外層在內層之外。
- 鞋子只對腳、小腿區域做。
- 驗收用 `rom_poses.json` 全部動作，見 PLAN T-22。

### 4.11 布料（`tryon/cloth.py`）
- 只對 `garment.json` 中 `sim.enabled=true` 的衣服、`_SIM_WEIGHT > 0` 的頂點。
- Taichi PBD：粒子 = 這些頂點；約束 = 網格邊的距離約束（stiffness 來自 `sim.stiffness`）+ 對蒙皮目標位置的軟約束（權重 = `1 − _SIM_WEIGHT`）；`_SIM_WEIGHT = 0` 的頂點固定在蒙皮位置。
- 固定時間步長（預設 1/120 s，每幀 2–4 子步）、重力、阻尼（`sim.damping`）、最大速度夾制。
- 碰撞：同 4.10 的推出，在每個子步之後做。
- 使用者瞬移（追蹤跳動、換人）時重設布料到蒙皮位置。

### 4.12 渲染（`tryon/render.py`）
- pygfx（wgpu → Metal）。支援視窗模式與離屏模式（headless 測試用）；實際 API 以安裝版本為準。
- 每件衣服一個 mesh，頂點緩衝每幀更新（不使用渲染器內建骨架蒙皮，蒙皮在 4.9 做完）。
- 身體 mesh：**只寫深度、不寫顏色**（遮擋體），讓衣服在身體後面的部分（例如背面）被擋掉。
- 材質：PBR（baseColor、ORM、normal）。燈光：一盞方向光 + 環境光；環境光顏色與亮度從相機畫面估計（人周圍區域的平均亮度與色溫，時間平滑）。
- 輸出：RGBA 衣服層（alpha = 有衣服的像素），與相機同解析度。

### 4.13 合成（`tryon/compositor.py`）
- `out = camera * (1 − α') + garment_rgb * α'`，其中 `α' = α_garment × (1 − foreground_mask)`。
- `foreground_mask` = 頭髮 ∪ 臉 ∪ 手部區域（4.3），羽化 3–5 px，時間平滑（指數平均）。
- 衣服邊緣加 1–2 px 羽化與輕微陰影（衣服在身上的接觸陰影，用 alpha 模糊做）。
- 最後一步才做鏡像（水平翻轉），以及縮放到輸出螢幕解析度。

### 4.14 App（`tryon/app.py`、CLI `arm-tryon`）
```
arm-tryon --source 0|path.mp4|dir/ \
          --outfit top_tee_white_01,bottom_jeans_blue_01,shoe_sneaker_white_01 \
          [--headless --out out.mp4] [--sync] [--no-mirror] \
          [--pose mediapipe|rtmlib] [--config config.toml] [--hud]
```
- 鍵盤：←/→ 換上衣，↑/↓ 換褲子，S 換鞋，O 開關外套，C 重新校正體型，H 顯示 HUD，F 全螢幕，Q 離開。
- 手勢選單（T-62）：畫面兩側有衣服縮圖；手停在縮圖上 1 秒（停留確認）才切換，避免誤觸。
- HUD：每個階段耗時、fps、總延遲、追蹤信心、目前體型參數。
- 站位引導：沒有偵測到人、或人太近/太遠/不在中央時顯示提示。

### 4.15 拍照（M9，預設關閉）
- `PhotoClient` 介面：送出「使用者照片 + 衣服商品圖」到可設定的 HTTP 端點（例如自架的 FASHN VTON v1.5，Apache-2.0），回傳圖片。
- 預設 `enabled=false`。開啟時必須顯示告知同意畫面；照片不落地保存（或設定保存期限）。

### 4.16 Unity 前端橋接（D-19，`core/bridge.py`、`core/frame_mmap.py`、`unity/`、CLI `arm-unity`）
- **姿勢（M3）**：`arm-unity stream --source <webcam|影片|圖片資料夾>`。每幀：pose → One Euro → retarget → placement → 一個 UDP datagram 送到 `bridge.host:bridge.port`（預設 `127.0.0.1:50555`，只走 loopback）。送不出去就丟（`dropped` 計數），管線不等 Unity。
- **封包 v1**（JSON，扁平陣列，Unity `JsonUtility` 可直接解析）：`v`、`seq`（來源 frame id）、`t`（秒）、`person`、`names`（J）、`rot`（J×4，相對靜止姿勢的局部旋轉 `[w,x,y,z]`）、`root_p`（3）/`root_q`（4）：模型 → renderer 相機空間（`Placement.matrix_gl`：相機在原點看 −Z、Y 上、X 右）、`cam`（`[w,h,fx,fy,cx,cy]`，未鏡像）、`light`（可選，D-23）、`hands`／`facing`／`hint`（可選，D-24）、`lm2d`（可選，33×[x,y,visibility]，D-25）、`fit`／`girth`（可選，各 7 個，D-26）。`person=false` 時 `names/rot/root_*` 為空。全部是 glTF 座標。
- **Unity 端**（`Assets/ArmMirror/Scripts`）：`PoseReceiver` 背景執行緒收 UDP、只留最新的 `seq`（亂序丟棄；`seq` 大幅倒退或停 1 秒視為 Python 重啟）；`PoseApplier` 在 LateUpdate 套用：`bone.localRotation = rest × Conv(q)`、Body 根節點 = `Conv(root)`；相機放原點、旋轉 (0,180,0)，投影矩陣由 `cam` 算（等同 `gl_projection`），viewport 依影像比例加黑邊。超過 0.5 秒沒有人就隱藏身體。
- **相機畫面（M4，`core/frame_mmap.py`）**：檔案型 mmap `bridge.ring_path`（預設 `/tmp/armirror.ring`，權限 0600），`bridge.ring_slots` 個 slot。每個 slot = 64 bytes 標頭（`gen` u64、`seq` i64、`t` f64 秒、`flags` u32）+ RGBA 像素（第 0 列 = 影像最上方，未鏡像；alpha 預設 255，`flags & 1` 時 alpha = 同一幀的遮擋遮罩，留給 M5）。同步用每個 slot 的世代計數器（寫入中為奇數）；讀取端只在計數器為偶數且複製前後相同時採用。Python 每幀**先寫畫面、再送姿勢**，Unity 的 `CameraBackground` 以最新姿勢封包的 `seq` 找同一幀，找不到才用最新的。`--no-frames` 只送姿勢。
- **背景與鏡像（M4）**：背景畫在相機前 18 m 的四邊形上，四角落在影像四角的視線上（由內參算），所以背景像素與 3D 身體的投影是同一套幾何。場景相機**未鏡像**地畫進與影像同尺寸的 RenderTexture；`MirrorDisplay` 用全螢幕 RawImage 顯示，`uvRect = (1,0,-1,1)` 水平翻轉，這是唯一一次鏡像（M 鍵切換）。背景 shader 會寫深度，否則 URP 的天空盒會蓋過它。
- **遮擋（M5）**：Python 在串流時跑分割（`vision_step`，與姿態重疊），遮擋遮罩 = 頭髮 + 臉 + 手部圓形內的皮膚（`Segmenter.assemble`，同 4.3），用 `occluder_alpha` 羽化（σ = `bridge.mask_feather_px`/2）後寫進同一幀的 alpha（`flags & 1`）。Unity：衣服蒙皮綁到人體骨架（`OutfitBinder`，骨架相同）；人體改成只寫深度的遮擋體（`ArmMirror/DepthOnly`），被身體擋住的衣服看不到，人體本身透明；最後用 `ArmMirror/CameraForeground` 把相機畫面以遮罩為 alpha 疊在最上層（同一個四邊形，像素對齊），等於 Python 合成器的 `cam·(1−a') + 衣服·a'`、`a' = a_衣服·(1−fg)`。沒有遮罩的幀不畫前景層（否則 alpha=255 會蓋掉衣服）。X 鍵切換（D-24 前是 O）、`--no-mask` 關閉。
- **換角色（D-21）**：`AvatarDriver` 把隱藏 CC0 骨架的姿勢逐骨轉到 Humanoid 角色（22 根骨頭 1:1 對應，初始化時把角色的骨頭方向對齊 CC0 靜止姿勢，每幀 `target = (source·source_rest⁻¹)·target_aligned_rest`）。角色的身體和眼睛改成只寫深度。
- **布料（D-22）**：`ClothSolver` 是 Python `ClothSim`（D-16）的 Burst 移植：同樣的 edge 順序與著色、子步、stiffness 換算、阻尼、限速、軟啟動、teleport 重設。`GarmentCloth` 每幀用 BakeMesh 取得衣服的蒙皮目標（SMR 局部空間），解算後寫進 MeshRenderer（SMR 繼續蒙皮但不畫）。粒子是依位置焊接過的頂點，UV 接縫不會裂開；法線沿用蒙皮後的法線。權重沒有 `_SIM_WEIGHT` 時從開口推：除了最高的開口（領口），每個開口往內 `freeRings` 圈的權重從 0.6 線性降到 0。碰撞可選：人體綁定在靜止姿勢時最近的三角形，`d_min` 同 Python。只有衣服底下的人體是完整的才能開。
- **環境光（D-23）**：封包的可選欄位 `light = [r,g,b,intensity]` 由 `core.lighting.LightEstimator` 從整張畫面估計（同 4.12）。Unity `CameraLight` 依它設定平行光的顏色與強度（`baseSun × intensity`），以及 Flat 環境光（`baseAmbient × 色 × intensity`）。L 鍵切換，`--no-light` 關閉。
- **選單、引導、HUD（D-24，T-62）**：封包的可選欄位 `hands`（可見手部中心，未鏡像的正規化畫面座標，y 向下）、`facing`、`hint`（未鏡像畫面的站位提示代碼）。Unity `OutfitMenu`：兩側衣服縮圖（左：上衣、外套；右：褲子、鞋），`DwellSelector`（Python 移植）停留 1 秒觸發；`Wardrobe`（Python 移植）；角色模式 / 衣櫃模式（A 鍵）；底部提示文字；H 鍵 HUD（fps、封包率、配對、面向、手、光線、模式、布料耗時）。按鍵同 4.14。
- **衣櫃、遮擋體、配件、UI（D-25）**：`DressingRoom` 把 15 套 FBX 的 SMR 依骨頭名稱重綁到每個性別一副的 host 骨架（m01 / f01 實例，各帶 `AvatarDriver`，Build 時做 rest 對齊與身高縮放）。`Dressing` 管分槽（上衣／下身／連身／鞋）。身體遮擋體 = 所有穿著件的 body 共同保留的三角形 − 手部三角形，只寫深度並往內縮 `_Inset` 4 mm。配件材質 renderQueue 4001（在相機前景層之後）。`MirrorUI`：造型縮圖欄、部位欄、停留觸發、手部游標、提示、HUD（H）、2D landmark 與骨架疊圖（P，封包可選欄位 `lm2d`），左下角常駐按鍵說明。按鍵：←/→ 造型、T 上衣、B 下身、S 鞋、G 性別、A 配件、P 疊圖、H、M、X、L、F、Q。
- **體型貼合（D-26，`core/bodyfit.py`、Unity `BodyFit`）**：Python 從 3D landmark 估計七段長度（已除以 MediaPipe 對 CC0 身體的偏差 `MP_BIAS`，再依軀幹＋腿的總長換成骨架尺度），從 person 遮罩量七個正面寬度（公尺，含真人衣服），都取滑動中位數，放在封包的 `fit` / `girth`。placement 骨架同步換成這個比例（`fit_rig`、`fitted_model`）。Unity 依此調整 host 的子關節位置（長度），並對每個 SMR 的 bindpose 套上 `M = G·I + (L−G)·a·aᵀ`（寬度只作用在被穿著衣服蓋住的部位）。Hips 對齊 CC0 pelvis。
- **露邊處理（D-26）**：ring 每格可帶 label 平面（person、clothes，分割工作解析度，標頭 64/68 = label_w/label_h，flag 2）。Unity 從沒有人的像素累積背景 plate；`ArmMirror/LeakFill` 在角色前面沒有東西、相機看到衣服、40 px 內有角色深度的地方畫 plate。K 鍵切換。
- **座標轉換**（唯一規則）：位置 `(x,y,z) → (-x,y,z)`、旋轉 `[w,x,y,z] → new Quaternion(x,-y,-z,w)`。Python 參考實作 `bridge.to_unity_pos/to_unity_quat`。
- **驗證**：Python `tests/test_bridge.py`（往返 FK）、`tests/test_frame_mmap.py`（ring 格式、跨行程）；Unity EditMode `ArmMirror.Tests.Editor`（讀 `fixtures/unity/pose_roundtrip.json`、`ring_fixture.bytes` 與 `cloth_fixture.json`（Python `ClothSim` cpu f64 的逐幀結果），由 `tools/export_unity_fixture.py --dir fixtures/unity --dir <Unity>/Assets/ArmMirror/Tests/Editor` 產生；Python 測試會檢查 fixture 是否過期）。

## 5. 測試策略
- **合成 landmark fixtures**（自動產生，不需真人）：用骨架 FK 擺出 `rom_poses.json` 的動作與隨機動作，把關節位置轉成 MediaPipe 33 點格式（關節 → 對應 landmark；臉部、手指點用骨架推估），加上可控雜訊。用來測 retarget 往返、濾波、體型求解。
- **真人錄影 fixtures**（`[HUMAN]` 錄製，`tools/record_fixture.py`）：至少 3 段，各 20–30 秒：正面慢動作、轉身與側身、快速動作與舉手。之後所有管線測試都可用影片重播。
- **蒙皮/碰撞回歸**：`rom_poses.json` 全部動作 × 全部衣服，算穿模比例與深度。
- **golden image**：固定相機、固定姿勢渲染，與 `tests/golden/*.png` 比較（平均絕對誤差門檻）；第一次產生的 golden 需 `[HUMAN]` 目視確認。
- **效能**：`make bench` 用影片 fixture 跑 600 幀，輸出各階段 p50/p95 到 `reports/bench.json`。
- 測試分級：一般測試要能在 Linux CI 跑（無 GPU 時 Taichi 用 CPU、渲染用離屏或跳過並標記 `gpu`）；`slow`、`gpu`、`m4` 標記分開。
