# tracker → app 協定（v1）

`tracker` 每一幀送出兩樣東西，都只在本機：

1. **姿勢封包**：一個 UDP datagram（JSON），送到 `bridge.host:bridge.port`（預設 `127.0.0.1:50555`）。
2. **畫面 ring**：一個檔案型 mmap，存相機畫面、遮擋遮罩和 label。預設路徑 macOS 是 `/tmp/armirror.ring`（權限 0600），Windows 是 `%LOCALAPPDATA%\armirror\armirror.ring`（使用者目錄；Windows 沒有 Unix 權限位）。Unity 看到空字串或 macOS 那條預設路徑時，會換成自己平台的預設。自訂路徑時，`bridge.ring_path` 和 Unity 的 `ringPath` 要填同一個檔（D-29）。
3. **臉部封包**（只有 `--face` 時，D-28）：另一個 UDP datagram，送到 `bridge.face_port`（預設 `127.0.0.1:50556`），見 §5。

同一幀的兩者用 `seq` 對應。tracker **先寫畫面、再送封包**，所以 app 收到封包時，對應的畫面已經在 ring 裡。tracker 不等 app：送不出去就丟，ring 只保留最新幾格。

**改協定等於改所有 app。** 要加欄位時：
- 加成**可選欄位**（空陣列或空字串代表沒有），舊的 app 忽略它；只有不相容的修改才升 `v`。
- 同時改 `tracker/src/arm/core/bridge.py`（或 `frame_mmap.py`）、共用套件的 `PosePacket.cs`（或 `FrameRingReader.cs`），以及這份文件。
- 重新產生協定 fixture：`make fixtures`。
- 在 `docs/DECISIONS.md` 記一筆。

參考實作：Python `arm.core.bridge`、`arm.core.frame_mmap`；Unity `PosePacket`、`PoseReceiver`、`PoseConvert`、`FrameRingReader`（`packages/com.armirror.tracking/Runtime/Scripts`）。

## 1. 座標慣例

封包裡的 3D 資料一律是 **glTF 慣例**：右手、Y 上、公尺、角色面向 +Z、角色左側在 +X；四元數 `[w, x, y, z]`。

Unity（glTFast 匯入時把 X 取反）只在 `PoseConvert` 換一次：
- 位置 `(x, y, z) → (-x, y, z)`
- 旋轉 `[w, x, y, z] → new Quaternion(x, -y, -z, w)`

Python 的 `bridge.to_unity_pos` / `to_unity_quat` 是同一套換算，往返測試用它驗證。

2D 資料（`hands`、`lm2d`、`hint`）是**未鏡像**的正規化畫面座標：x 向右、y 向下，0..1。要鏡像顯示的 app 自己翻轉；鏡像的畫面裡 `move_left` 和 `move_right` 要互換。

## 2. 姿勢封包

JSON 物件，只有扁平陣列（Unity `JsonUtility` 可以直接解析），大小上限 8192 bytes（22 關節完整封包約 1.6 kB）。

| 欄位 | 型別 | 說明 |
|---|---|---|
| `v` | int | 協定版本，目前 1 |
| `seq` | int | 來源 frame id；同一幀畫面 ring 的 `seq` 相同 |
| `t` | float | 時間戳（秒）；影片來源用影片 PTS |
| `person` | bool | 有沒有追蹤到人。`false` 時 `names`、`rot`、`root_*` 是空的 |
| `names` | string[J] | 關節名，追蹤骨架 `TRYON_RIG_v1` 的 22 個（`docs/ASSETS.md`），**用名稱對應，不要用索引** |
| `rot` | float[J×4] | 每個關節相對自己靜止姿勢的局部旋轉 `[w,x,y,z]`：節點旋轉 = `rest × q` |
| `root_p` | float[3] | 骨架模型 → 渲染相機空間的平移（公尺） |
| `root_q` | float[4] | 同上的旋轉。渲染相機在原點、看向 −Z、Y 上、X 右（`Placement.matrix_gl`） |
| `cam` | float[6] | `[width, height, fx, fy, cx, cy]`，像素，未鏡像的相機內參 |
| `light` | float[4] | 可選（D-23）：`[r, g, b, intensity]`，從畫面估的環境光；顏色線性、最大通道 1，強度相對 `ref_luma` |
| `hands` | float[2n] | 可選（D-24）：可見的手部中心 `[x, y, ...]`，0–2 隻手，未鏡像正規化座標 |
| `facing` | bool | 可選（D-24）：人是否面向相機（手勢只在面向時算） |
| `hint` | string | 可選（D-24）：站位提示代碼，`""` 表示沒問題。代碼見 `arm.core.guidance.MESSAGES` |
| `lm2d` | float[33×3] | 可選（D-25）：MediaPipe 33 點 2D landmark `[x, y, visibility]`，未鏡像正規化座標 |
| `fit` | float[7] | 可選（D-26）：七段長度（公尺，骨架尺度），順序 `bodyfit.SEGMENTS`；估計出來之前是空的 |
| `girth` | float[7] | 可選（D-26）：七個正面寬度（公尺，含真人衣服），順序 `bodyfit.WIDTHS`；0 = 還沒量到 |

接收規則（`PoseReceiver`）：背景執行緒收，只保留最新的 `seq`；亂序的舊封包丟掉；`seq` 大幅倒退，或停 1 秒以上，視為 tracker 重新啟動。

用法（`PoseApplier`）：把 `rot` 套到隱藏的追蹤骨架（`bone.localRotation = rest × Conv(q)`），骨架根節點 = `Conv(root_p, root_q)`；場景相機放原點、旋轉 (0,180,0)，投影矩陣由 `cam` 算，viewport 依影像比例加黑邊。超過 0.5 秒沒有人就隱藏。要驅動其他角色時，`AvatarDriver` 再把追蹤骨架的姿勢轉到 Humanoid 角色（D-21）。

## 3. 畫面 ring

Little-endian。檔案標頭 256 bytes：

| offset | 欄位 | 型別 | 說明 |
|---|---|---|---|
| 0 | magic | 8s | `ARMRING\0` |
| 8 | version | u32 | 1 |
| 12 | slots | u32 | slot 數（`bridge.ring_slots`，預設 4） |
| 16 | width | u32 | 畫面寬 |
| 20 | height | u32 | 畫面高 |
| 24 | channels | u32 | 4（RGBA） |
| 28 | header_bytes | u32 | 256 |
| 32 | slot_bytes | u64 | slot 之間的間距（讀取端只用這個當 stride） |
| 40 | frame_bytes | u64 | width × height × 4 |
| 48 | latest_seq | i64 | 參考用 |
| 56 | latest_slot | u32 | 參考用 |
| 60 | writer_pid | u32 | |
| 64 | label_w | u32 | label 平面寬，0 = 沒有 label（D-26） |
| 68 | label_h | u32 | label 平面高 |

第 i 個 slot 從 `256 + i × slot_bytes` 開始：

| offset | 欄位 | 型別 | 說明 |
|---|---|---|---|
| 0 | gen | u64 | 偶數 = 穩定，奇數 = 寫入中 |
| 8 | seq | i64 | 來源 frame id（= 封包 `seq`） |
| 16 | t | f64 | 秒 |
| 24 | flags | u32 | bit 0 `FLAG_MASK`：alpha 是遮擋遮罩；bit 1 `FLAG_LABELS`：label 有效 |
| 64 | 像素 | u8[frame_bytes] | RGBA，第 0 列 = 影像最上方，**未鏡像**。alpha 預設 255；`FLAG_MASK` 時 = 同一幀的遮擋遮罩（頭髮 + 臉 + 手，已羽化） |
| 64 + frame_bytes | label | u8[label_w×label_h×2] | 有 label 平面時才有：分割工作解析度、方向同畫面；通道 0 = person 機率、1 = clothes 機率，×255 |

同步（seqlock）：寫入端把 `gen` 改成奇數、寫完再改成偶數；讀取端只在 `gen` 是偶數、而且複製前後相同時採用。寫入端循環使用 slot，所以只有在讀取端複製一格的時間超過 `slots − 1` 幀時才會撞到，計數器會擋下這種情況。

配對：app 用最新封包的 `seq` 在 ring 裡找同一幀；找不到才用最新的一格（`CameraBackground`）。

## 4. 協定 fixture

`packages/com.armirror.tracking/Tests/Editor/Fixtures/` 是正本，由 `tracker/tools/export_protocol_fixtures.py` 產生：
- `pose_roundtrip.json`：追蹤骨架的隨機姿勢、Python FK 算出的關節位置、對應的封包。Unity 測試套用封包後比較關節位置。
- `ring_fixture.bytes`：一個小的 ring 檔（含遮罩與 label）。Unity 測試讀出來比對像素。
- `face_packet.json`：兩個臉部封包的原始文字（有臉、沒臉）與預期的點。Unity 測試用 `JsonUtility` 解析後比對。

Python 測試（`tests/test_bridge.py`）會重新產生並比對，fixture 過期就失敗，提醒執行 `make fixtures`。

## 5. 臉部封包（可選，D-28）

tracker 用 `--face`（`bridge.face = true`）時，每幀在姿勢封包之後多送一個臉部封包到 `bridge.face_port`。它和姿勢封包分開：478 個點放進姿勢封包會超過 datagram 上限，而且不需要臉的 app 不必付出臉部模型的時間。

| 欄位 | 型別 | 說明 |
|---|---|---|
| `v` | int | 1 |
| `kind` | string | `"face"`（和姿勢封包區分） |
| `seq` | int | 同一幀的 frame id（= 姿勢封包、ring 的 `seq`） |
| `t` | float | 時間戳（秒） |
| `face` | bool | 有沒有偵測到臉。`false` 時 `lm` 是空的 |
| `lm` | float[478×2] | MediaPipe Face Mesh 順序的 `[x, y]`，未鏡像正規化座標（x 向右、y 向下，0..1，臉靠近邊緣時可能略超出），4 位小數 |

最長的情況（每個值都是 `-0.xxxx`）約 7.7 kB，仍在 8192 bytes 內。參考實作：Python `arm.core.face`；Unity `FacePacket`、`FaceReceiver`。
