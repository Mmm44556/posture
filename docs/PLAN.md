# 開發計畫（PLAN）

狀態：`[ ]` 未做、`[x]` 完成、`[~]` 自動化部分完成但有 `[HUMAN]` 待確認、`[!]` BLOCKED。
標記：`[HUMAN]` 需要人工操作或目視確認，loop 不能自行勾選；`[M4]` 數字只在 Mac M4 上量測才有效。
每個任務的「驗收」就是完成定義，不得修改（見 LOOP_PROMPT 規則）。

---

## M0 專案骨架

### [x] T-01 建立專案
- deps：無
- 做什麼：`pyproject.toml`（uv、Python 3.11、套件 `arm`，`src/` 佈局）、`Makefile`（check / test-fast / bench）、ruff 設定、pytest 設定（marker：slow、gpu、m4）、`.gitignore`、`src/arm/config.py`（dataclass + toml 覆寫）、CLI 入口 `arm-tryon --help`。
- 驗收：`make check` 通過；`uv run arm-tryon --help` 回傳 0；`core/` 不 import `tryon/` 的測試（掃 import）通過。

### [x] T-02 素材就位與驗證
- deps：T-01
- 做什麼：素材放在 `assets/`（若尚未放入，在 PROGRESS 請人工把 `封存.zip` 解壓到 `assets/`，標 `[HUMAN]`）。寫 `tests/test_assets_present.py` 檢查 ASSETS.md 描述的檔案都在。
- 驗收：測試通過；缺檔時錯誤訊息列出缺哪些。

### [x] T-03 模型下載工具
- deps：T-01
- 做什麼：`tools/fetch_models.py` 下載 MediaPipe `pose_landmarker_full.task`（另含 lite/heavy 選項）與 `selfie_multiclass_256x256.tflite` 到 `models/`，驗證檔案大小與 sha256（第一次下載後把 hash 寫進腳本）。網址以 Google 官方 MediaPipe 模型頁為準，實際確認可下載。
- 驗收：重複執行不重複下載；hash 不符時報錯。授權記錄到 DECISIONS 依賴表。

### [x] T-04 依賴授權表
- deps：T-01
- 做什麼：在 `DECISIONS.md` 依賴表填入所有 runtime 依賴的名稱、版本、授權、來源連結。寫 `tools/check_licenses.py` 讀取已安裝套件的授權欄位，遇到 GPL/AGPL/NC 或未知授權就失敗。
- 驗收：`uv run python tools/check_licenses.py` 通過，並加入 `make check`。

## M1 素材載入、骨架與蒙皮

### [x] T-10 glTF 解析器
- deps：T-02
- 做什麼：`tryon/assets.py` 的 accessor 解析（含 sparse、normalized、byteStride）、讀取 mesh/skin/node/material/image。
- 驗收：人體讀到 6,183 頂點、10,920 三角面、8 個 morph target 且非全零；T 恤 morph target 至少一個非零（證明 sparse 有讀到）；每件衣服權重總和誤差 < 1e-4；`_REGION` 四捨五入後為整數。

### [x] T-11 Rig 與 FK
- deps：T-10
- 做什麼：`Rig` 類別（名稱→索引、父關係、靜止局部 TRS、IBM）；`fk(rotations: dict) -> (22,4,4)`；名稱對應處理兩種關節順序（ASSETS.md）。四元數工具 `core/quat.py`（`[w,x,y,z]`，乘法、轉矩陣、slerp、最短弧、swing-twist 分解）。
- 驗收：靜止姿勢下 `world[j] @ ibm[j]` 為單位矩陣（誤差 < 1e-5）；FK 的關節世界位置與 `joints_v1.json` 的 `gltf` 欄位一致（< 1 mm）；所有衣服 glb 的 rig 與人體逐項一致；quat 工具有往返測試。

### [x] T-12 LBS 蒙皮（numpy 參考版）
- deps：T-11
- 做什麼：`tryon/skinning.py` numpy 版 LBS（位置 + 法線）。
- 驗收：靜止姿勢輸出 = 輸入（< 1e-6）；`rom_poses.json` 全部動作可執行；`arms_up_160` 時手腕 y 高於頭頂；身體在 `rest` 的穿模測試（4.10 方法）衣服穿模數字與 ASSETS.md「已知瑕疵」表一致（±0.5 個百分點），證明實作與檢測工具一致。

### [~] T-13 區域編號對照表
- deps：T-10
- 做什麼：依人體 `_REGION` 每個編號的頂點所屬主要關節與位置，推斷名稱（對應 `garment.json` 的 coverage 名稱：torso_upper、torso_lower、upperarm_l…、neck、thigh_l、calf_l、foot_l…），輸出 `assets_meta/region_map.json`（不放進 `assets/`）。
- 驗收：16 個編號都有名稱；每件衣服 coverage 中的名稱都能在對照表找到；產出一張 PNG 把各區域上色以便人工確認 `[HUMAN]`。

### [~] T-14 體型參數套用（已拆成 T-14.a / b / c，原驗收條件不變）
- deps：T-12
- 做什麼：`apply_shape(weights)`：頂點 morph + 關節 `joint_delta_gltf` + 重算 IBM；可選整體縮放 `global_scale`。
- 驗收：對每個參數 ±1，量測值（依 `measure_definitions` 自行實作量測）與 `body_shape_basis.json` 的 `raw` 一致（誤差 < 3 mm）；套用體型後擺 `rom_poses` 各動作，衣服穿模比例不超過該動作中性體型時的 1.5 倍 + 0.5 個百分點。

#### [x] T-14.a 套用與量測（自動化部分）
- deps：T-12
- 做什麼：`apply_shape`、6 個量測函式、穿模報表工具 `tools/shape_penetration_report.py`。
- 驗收：原 T-14 驗收第一句中 shoulder/waist/hip/leg/arm 這 5 個量測，±1 時與 `raw` 一致（< 3 mm）。

#### [!] T-14.b 胸圍量測定義
- deps：T-14.a
- 做什麼：讓 `chest_width` 也符合原 T-14 驗收（±1 時 < 3 mm）。
- 驗收：同原 T-14 驗收第一句（chest_width）。BLOCKED：見 PROGRESS「待人工決定」。

#### [x] T-14.c 套用體型後的穿模
- deps：T-14.a, T-21
- 做什麼：碰撞推出完成後，重新跑 `tools/shape_penetration_report.py`，並把它寫成測試。
- 驗收：同原 T-14 驗收第二句（衣服穿模比例不超過該動作中性體型時的 1.5 倍 + 0.5 個百分點）。

### [~] T-15 素材快取與焊接（已拆成 T-15.a / b，原驗收條件不變）
- deps：T-10
- 做什麼：載入結果存 `.npz` 快取（以檔案 sha1 為 key）；可選的頂點焊接（位置、法線、UV、權重皆相同才合併）。
- 驗收：第二次載入比第一次快 5 倍以上；焊接後鞋子頂點數下降且渲染結果的 golden 差異在門檻內（golden 完成後補測）。

#### [x] T-15.a 快取與焊接
- deps：T-10
- 驗收：原驗收的「第二次載入比第一次快 5 倍以上」與「焊接後鞋子頂點數下降」。

#### [!] T-15.b 焊接後的 golden 比對
- deps：T-15.a, T-50
- 驗收：原驗收的「渲染結果的 golden 差異在門檻內」。
- BLOCKED：依賴 T-50 的 golden 圖，必須先由人工目視確認、升到 `tests/golden/`。golden 就位後，這個測試可以直接補上。

## M2 碰撞

### [x] T-20 綁定預處理
- deps：T-12
- 做什麼：每個衣服頂點 → 身體最近三角形 + 重心座標 + 靜止間距 `d0`（SPEC 4.10）。
- 驗收：重建的最近點與 trimesh 最近點查詢差異 < 0.5 mm；預處理時間 < 2 秒 / 件（可快取）。

### [x] T-21 碰撞推出（已拆成 T-21.a / b，皆完成）
- deps：T-20
- 做什麼：每幀推出（numpy 參考 + Taichi 版）、疊穿時外層加內層 ease。
- 驗收：`rom_poses.json` 全部動作 × 全部衣服：陷入身體超過 2 mm 的頂點比例 = 0（**D-11 人工決定放寬為 ≤ 0.1%**）；推出後衣服頂點平均位移 < 3 mm（沒有把整件衣服推走）；numpy 與 Taichi 版差異 < 1e-5 m。

#### [x] T-21.a 碰撞推出（numpy 參考版）
- deps：T-20
- 驗收：原 T-21 驗收的穿模比例（依 D-11）與平均位移兩項。

#### [x] T-21.b 碰撞推出（Taichi 版）
- deps：T-21.a
- 做什麼：同演算法的 Taichi 實作；精確最近面查詢用三角形空間雜湊格子。
- 驗收：原 T-21 驗收的「numpy 與 Taichi 版差異 < 1e-5 m」，且同樣通過 T-21.a 的兩項。

### [~] T-22 疊穿檢查
- deps：T-21
- 做什麼：從身體表面沿法線發射光線，檢查內層衣服在 10 cm 內穿出外層（方法同 ASSETS 檢測）。
- 驗收：所有合法組合（footwear + bottom + top + outer）在 `rom_poses` 全部動作下，內層穿出外層比例 < 0.5%（A5 列入例外清單並在 PROGRESS 說明）。

#### [x] T-22.a 疊穿檢查工具與衣服對衣服推出
- deps：T-21
- 做什麼：檢查工具（`layering.py`、`layering_eval.py`、`tools/layering_report.py`）；外層 d_min 加內層 ease；外層再從姿勢後的內層表面推出（D-13）；A5 例外表。
- 驗收：原 T-22 驗收，除了 T-22.b 列出的兩列以外全部 < 0.5%。

#### [!] T-22.b 手肘彎 120° 時外套內層穿出
- deps：T-22.a
- 做什麼：`elbows_flex_120` 下帽 T／白 T 穿在外套內的兩列（2.857%、1.321%）。
- 驗收：原 T-22 驗收的這兩列 < 0.5%，或人工決定容忍值（見 PROGRESS 待人工決定）。

## M3 視覺管線

### [x] T-30 FrameSource
- deps：T-01
- 做什麼：SPEC 4.1 三種來源 + 內參估算 + `tools/calibrate_camera.py`。
- 驗收：用程式產生的測試影片（OpenCV 寫入）讀回幀數與時間戳正確；`WebcamSource` 在無相機環境回報清楚錯誤，不當掉。

### [x] T-31 MediaPipe 姿態後端
- deps：T-03, T-30
- 做什麼：SPEC 4.2，含主角鎖定。
- 驗收：用公開授權允許的測試影像或 `[HUMAN]` 錄製的 fixture，偵測到 33 點；主角鎖定在「兩個人交錯」的合成測試（兩組 landmark 序列）中不會跳人；在 `landmarks.py` 寫明 world 座標軸向（附驗證測試：人舉右手時哪個軸變化）。

### [x] T-32 分割
- deps：T-03, T-30
- 做什麼：SPEC 4.3，含手部區域遮罩、降頻、時間平滑。
- 驗收：類別編號常數與模型 metadata 一致（測試讀 metadata）；手部遮罩只在手腕附近（合成 landmark + 合成類別圖測試）。

### [x] T-33 濾波與預測
- deps：T-01
- 做什麼：SPEC 4.4。
- 驗收：合成「靜止 + 高斯雜訊」序列的抖動標準差降低 ≥ 70%；合成「等速移動」序列延遲 < 2 幀；預測模式下等速序列的誤差小於不預測。

### [!] T-34 rtmlib 後端（選配）
- deps：T-31
- 做什麼：rtmlib（Apache-2.0）+ onnxruntime（Mac 優先 CoreML EP），轉 33 點格式。
- 驗收：介面與 MediaPipe 後端相同，可用 `--pose rtmlib` 切換；`make bench` 輸出兩者比較。

### [x] T-35 合成 landmark fixtures
- deps：T-11
- 做什麼：`tools/make_synthetic_fixtures.py`：FK 動作 → 33 點（world + 投影到假相機的 image 座標），可加雜訊、遮擋（visibility 0）；存成 `fixtures/synthetic/*.json`。包含 `rom_poses` 全部動作、隨機動作 200 組、連續動作序列 10 段。
- 驗收：fixture 載入後與產生參數一致；文件說明 landmark ↔ 關節的對應方式。

### [~] T-36 [HUMAN] 真人錄影 fixtures
- deps：T-30
- 做什麼：`tools/record_fixture.py`（錄影 + 同步存 MediaPipe 結果）。人工錄 3 段（SPEC 5）。
- 驗收：`[HUMAN]` 影片存在 `fixtures/real/`，README 記錄拍攝條件。loop 只負責寫好工具並在 PROGRESS 請人工錄製。

## M4 Retarget 與體型

### [x] T-40 Retarget 核心
- deps：T-11, T-35
- 做什麼：SPEC 4.5（swing、twist、關節限制）。
- 驗收：合成 fixtures 往返（無雜訊）：每根有估計的骨頭方向誤差平均 < 3°、最大 < 8°；加 1 cm 雜訊時平均 < 6°；`rom_poses` 全部動作往返後重新蒙皮，關節位置誤差平均 < 2 cm；不產生 NaN。

### [x] T-41 擺放（solvePnP）與座標轉換
- deps：T-40, T-30
- 做什麼：SPEC 4.8；OpenCV ↔ 渲染器座標轉換函式。
- 驗收：合成相機 + 合成 fixtures：解出的 pelvis 位置誤差 < 3 cm；重新投影的關節 2D 誤差平均 < 4 px（1080p）。

### [~] T-42 體型求解
- deps：T-14, T-35
- 做什麼：SPEC 4.6（有界最小平方、校正流程、身高縮放）。
- 驗收：用已知體型參數產生合成 fixtures（量測值由 T-14 的量測函式算），求回參數誤差 < 0.15（各參數）；`BS_belly`、`BS_arm_girth` 恆為 0；校正狀態機（等待站定 → 收集 → 完成）有單元測試。

#### [x] T-42.a 求解器與校正狀態機
- deps：T-14.a, T-35
- 做什麼：`core/bodyshape.py`：線性量測模型（含由 joint delta 推得的 `hip_joint_width`）、有界最小平方、身高縮放（固定點迭代）、landmark 量測、剪影寬度工具、校正狀態機。
- 驗收：線性模型往返各參數 < 0.15（含 global scale）；T-14 量測（不含胸圍）下可觀測的參數 < 0.15；`BS_belly`、`BS_arm_girth` 恆為 0；狀態機單元測試。

#### [!] T-42.b 全部參數用 T-14 量測求回
- deps：T-42.a, T-14.b
- 做什麼：原 T-42 驗收的完整版。
- 驗收：原 T-42 驗收。目前缺胸圍量測（T-14.b），而且 `BS_thigh_girth` 只能從臀寬推（每單位 4.3 mm），誤差 0.217 > 0.15（見 PROGRESS 待人工決定）。

## M5 渲染與合成

### [~] T-50 離屏渲染器
- deps：T-12, T-41
- 做什麼：SPEC 4.12：pygfx 離屏、每幀更新頂點緩衝、PBR 材質、身體只寫深度。
- 驗收：渲染「人體 + T 恤 + 牛仔褲 + 球鞋」在 `rest` 與 `elbows_flex_120`，輸出 PNG 並存成 golden 候選；背面朝向相機時（root 旋轉 180°）正面衣服不會透出（遮擋體生效：像素檢查）；`[HUMAN]` 目視確認後把候選升為 `tests/golden/`。

### [x] T-51 合成器
- deps：T-50, T-32
- 做什麼：SPEC 4.13（前景遮罩、羽化、時間平滑、鏡像最後做）。
- 驗收：合成測試：前景遮罩區域內輸出 = 相機原圖；衣服區域外輸出 = 相機原圖；鏡像只翻轉一次（對稱性測試）。

### [x] T-52 環境光估計
- deps：T-50
- 做什麼：從相機畫面估計環境光亮度與色溫，平滑後套到渲染器。
- 驗收：輸入偏暖/偏冷的合成畫面，衣服渲染的平均色調往同方向偏移；亮度變化有平滑（不在單幀跳變）。

## M6 App

### [x] T-60 Headless 端到端
- deps：T-31, T-32, T-33, T-40, T-41, T-21, T-51
- 做什麼：`arm-tryon --source video.mp4 --headless --out out.mp4 --sync`，單程序同步跑完整管線。
- 驗收：用合成或真人影片 fixture 產出 MP4，幀數一致；每幀 JSON log 含各階段耗時；處理過程無例外。

### [x] T-61 多程序與 shared memory
- deps：T-60
- 做什麼：程序 A/B 分離（SPEC 2）、ring buffer、watchdog 重啟。
- 驗收：ring buffer 單元測試（覆寫、讀最新、無撕裂）；人為 kill 程序 A 後 3 秒內恢復；headless 多程序模式輸出與 `--sync` 模式的姿態結果一致（同一影片）。

### [~] T-62 視窗、鍵盤、手勢選單
- deps：T-61
- 做什麼：全螢幕視窗、SPEC 4.14 的鍵盤操作、停留確認的手勢選單、站位引導、HUD。
- 驗收：用合成 landmark 序列驅動手勢邏輯：停留 1 秒觸發一次、經過不觸發、轉身不觸發；`[HUMAN]` 實機操作確認。

### [x] T-63 衣服縮圖產生
- deps：T-50
- 做什麼：用渲染器替每件衣服產生有打光的縮圖（取代 ASSETS A10 的剪影）。
- 驗收：每件衣服產出 256×256 PNG，非空白（像素統計）。

## M7 布料

### [x] T-70 PBD 布料（已拆成 T-70.a / b；拉伸量法見 D-17）
- deps：T-21
- 做什麼：SPEC 4.11（Taichi，`ti.metal`；CI 用 `ti.cpu`）。
- 驗收：T 恤、帽 T、黑色寬褲：用 `rom_poses` 動作之間插值的 600 幀序列，無 NaN；邊長拉伸 p95 < 10%；陷入身體超過 2 mm 的頂點 = 0；`_SIM_WEIGHT = 0` 的頂點與蒙皮位置差 < 1e-5 m；瞬移重設有測試。

#### [x] T-70.a PBD 解算器與穩定性
- deps：T-21
- 驗收：原 T-70 驗收除「邊長拉伸 p95 < 10%」以外的全部項目（三件衣服 600 幀無 NaN、陷入 > 2 mm = 0、`_SIM_WEIGHT = 0` 誤差 < 1e-5 m、瞬移重設），另含黑色寬褲的拉伸。

#### [x] T-70.b 邊長拉伸 p95 < 10%（T 恤、帽 T）
- deps：T-70.a
- 驗收：原 T-70 的拉伸條件，套用在 T 恤與帽 T。量法依 D-17（使用者授權決定）：布料額外增加的伸長。

### [x] T-71 布料效能
- deps：T-70
- 做什麼：調整子步數、平行化。
- 驗收：`[M4]` 單件 sim 衣服 p95 ≤ 4 ms（`make bench`）。

### [x] T-72 布料接入管線
- deps：T-71, T-81
- 做什麼：`TaichiDresser` 對 `sim.enabled` 的衣服接上 `ClothSim`：目標和最近面直接取自 dresser 的 collider field（不讀回 host），布料輸出寫進打包輸出，每幀仍只讀回一次；換裝或瞬移時重設。
- 驗收：管線輸出中，sim 衣服的 `_SIM_WEIGHT = 0` 頂點等於蒙皮位置（< 1e-5 m），sim 頂點跟沒開布料時不同；開關布料可由設定切換；`[M4]` 有 T 恤加寬褲時 main 組 p95 增加 ≤ 4 ms × 件數。

## M8 效能與穩定性

### [x] T-80 Benchmark
- deps：T-60
- 做什麼：`make bench`：600 幀影片 fixture，各階段 p50/p95、總延遲估計，輸出 `reports/bench.json` 與摘要表。
- 驗收：報告產出；`[M4]` 數字符合 SPEC 1 效能預算（不符合時在 PROGRESS 列出瓶頸與對策，拆出優化任務）。

### [x] T-81 Taichi 蒙皮與暖機（已拆成 T-81.a / b；效能門檻見 D-17）
- deps：T-12, T-80
- 做什麼：Taichi 版 LBS、啟動時暖機所有 kernel、開啟編譯快取。
- 驗收：與 numpy 版差異 < 1e-5 m；`[M4]` 蒙皮 + 碰撞 p95 ≤ 5 ms；第一幀不再有編譯停頓（啟動後第 1 幀耗時 < 3 倍平均）。

#### [x] T-81.a Taichi 蒙皮與碰撞、暖機、接入管線
- deps：T-12, T-80
- 驗收：原 T-81 的「與 numpy 版差異 < 1e-5 m」與「第一幀 < 3 倍平均」。

#### [x] T-81.b 蒙皮 + 碰撞 p95 ≤ 5 ms
- deps：T-81.a
- 驗收：原 T-81 的 `[M4]` 效能條件；依 D-17 以單獨執行量測、≤ 6 ms 可容忍（實測 p95 5.66 ms）。

### [~] T-82 長時間運轉（自動部分完成，剩 `[HUMAN][M4]` 實機 2 小時）
- deps：T-61
- 做什麼：記憶體/資源監控、相機斷線重連、例外自動恢復。
- 驗收：headless 連續跑 30 分鐘影片迴圈，記憶體成長 < 5%；模擬相機斷線後自動重連；`[HUMAN][M4]` 實機 2 小時測試。

### [~] T-83 合成效能（ROI）（已拆成 T-83.a / b）
- deps：T-80
- 做什麼：T-80 量到 composite 在 1080×1920 時 p50 152 ms。改成只在衣服 bbox 加 `margin_px` 的範圍內運算，羽化和陰影的模糊在降解析度上做，前景 EMA 改用 uint8 或 float16。
- 驗收：輸出跟目前版本逐像素差 ≤ 2（uint8，p99）；`[M4]` render + composite p95 ≤ 10 ms（`make bench`）。

#### [x] T-83.a ROI 合成
- 驗收：輸出跟 `composite_reference`（原本的全畫面版本）逐像素差 p99 ≤ 2；composite 在 1080×1920 降到 p50 9 ms / p95 10.6 ms（原本 p50 152 ms）。

#### [!] T-83.b render + composite p95 ≤ 10 ms
- 驗收：`[M4]` render + composite p95 ≤ 10 ms（`make bench`）。
- BLOCKED：試過 ROI、陰影半解析度模糊、cv2 多執行緒運算合併、鏡像併入複製、前景羽化只在前景範圍內做，目前 p95 16.0 ms（render 6.1 + composite 10.6）。剩下的是 ROI 內約 100 萬像素的逐元素運算，CPU 路線估計最低 6–7 ms，要到 10 ms 以內需要把合成移進 GPU 渲染器（shader 裡做羽化、遮擋、陰影）。整體延遲估計 p95 67 ms，低於 100 ms 預算。見 PROGRESS「待人工決定」。

### [x] T-84 分割效能
- deps：T-80
- 做什麼：T-80 量到 segment p50 20 ms、p95 39 ms，主要花在全解析度 (H,W,6) 機率圖的 EMA 和遮罩運算。改成機率在模型解析度（256×256）平滑，只把最後的遮擋遮罩放大到相機解析度；手部圓形遮罩也在低解析度畫。
- 驗收：遮擋遮罩跟目前版本的 IoU ≥ 0.95（rendered fixtures）；`[M4]` 視覺程序（pose + segment）p95 ≤ 33 ms。

## M9 拍照接口（預設關閉）

### [x] T-90 PhotoClient 介面
- deps：T-60
- 做什麼：SPEC 4.15，介面 + 假的本地端點測試；設定預設關閉；告知同意畫面。
- 驗收：`enabled=false` 時任何影像都不會送出（測試攔截網路）；`enabled=true` 時對假端點送出並收到圖。

---

## 人工確認清單（loop 會在 PROGRESS 更新）
- T-02 素材解壓到 `assets/`
- T-13 區域上色圖確認
- T-36 錄製真人影片
- T-50 golden 圖確認
- T-62、T-82 實機測試
