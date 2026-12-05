# AR Mirror Try-On（armirror）

即時 AR 虛擬試穿鏡：相機拍使用者 → 追蹤姿態 → 用骨架驅動 3D 衣服 → 疊回相機畫面輸出到直立螢幕，像照鏡子一樣。
路線是「即時 3D」（類似 ZERO10），**不是**擴散模型生成圖片。

本專案以 loop engineering 方式開發：每一輪讀 `docs/LOOP_PROMPT.md` 的流程執行。

## 必讀文件（依序）
1. `docs/LOOP_PROMPT.md`：每一輪要做的事、規則、何時停
2. `docs/PLAN.md`：任務清單、依賴、驗收條件（唯一的任務來源）
3. `docs/PROGRESS.md`：目前進度與上一輪留下的筆記
4. `docs/SPEC.md`：架構、模組介面、演算法
5. `docs/ASSETS.md`：3D 素材規格（人體、骨架、衣服 glb 格式）與已知瑕疵
6. `docs/DECISIONS.md`：已定案的決策，不要推翻；新決策追加在最後

## 硬性限制（違反任何一條都算任務失敗）
- **`core/` 維持純 Python；前端可用 Unity**（D-19）。`src/arm/core/` 不得依賴 Unity、Godot、Unreal 或任何非 Python 引擎，重運算放 Taichi kernel 或 numpy 向量化。蒙皮、碰撞、布料、渲染、合成、UI 可由 Unity 前端（Unity 6 + URP）負責，與 Python 之間只透過本機傳輸（UDP JSON 姿勢、檔案型 mmap 畫面／遮罩）溝通。相機只由 Python 開啟。
- **開發機是 Mac M4 / 48GB / Apple Silicon**，沒有 CUDA。不得引入只能跑 CUDA 的依賴到 runtime 路徑。
- **授權必須可商用**。不得使用 SMPL/SMPL-X/MANO 系列模型檔，或任何輸出 SMPL 參數再轉 mesh 的模型；不得使用 CC-BY-NC / 研究限定授權的模型或權重。新增任何依賴前，先確認授權並記錄到 `docs/DECISIONS.md` 的依賴表。
- **所有功能都要能 headless 執行與測試**：輸入可以是影片檔或 landmark JSON，輸出可以是 PNG/MP4/JSON。需要真相機、真螢幕、真人的驗收標成 `[HUMAN]`，loop 不能自行勾選。
- 影像只在本機處理，不上傳任何雲端服務（拍照生成功能除外，且預設關閉）。

## 環境與指令
- Python 3.11，用 `uv` 管理（`uv sync`、`uv run ...`）。
- `make check` = `ruff check` + `ruff format --check` + `pytest -q`。每一輪結束前必須通過。
- `make test-fast`：跳過標記 `slow` 的測試。
- `make bench`：效能量測，輸出 `reports/bench.json`（數字只在 M4 上有意義）。
- `uv run arm-tryon --help`：主程式（Python 渲染版）。
- `uv run arm-unity stream --source <影片|webcam>`：串流姿勢給 Unity 前端（Unity 要先按 Play）。
- 模型檔下載：`uv run python tools/fetch_models.py`（存到 `models/`，不進 git）。

## 專案結構
```
src/arm/core/      共用核心（相機、姿態、分割、濾波、shared memory、retarget、體型）
src/arm/tryon/     試穿應用（素材載入、蒙皮、碰撞、布料、渲染、合成、App）
src/arm/unity/     Unity 前端的 Python 端（串流姿勢給 Unity，CLI `arm-unity`，D-19）
assets/            人體與衣服素材（使用者提供，見 docs/ASSETS.md）
models/            ML 模型檔（下載，不進 git）
fixtures/          測試輸入（合成 landmark JSON、錄影片段）
tests/             pytest
tools/             開發工具（下載模型、錄製 fixture、bench）
reports/           產出報告（不進 git，golden 圖例外）
```
`core/` 不得 import `tryon/`。之後會有其他產品共用 `core/`。

Unity 前端專案（D-19）在 `/Users/mark/Unity/Postrue tracking`（Unity 6000.6.12f1 + URP），是**獨立的 git repo**，C# 的修改 commit 在那邊；Editor 操作透過 MCP for Unity（127.0.0.1:6400）。

## 座標系與單位（容易出錯，務必遵守）
- 素材是 glTF：**Y 軸朝上、公尺、角色面向 +Z、角色左側在 +X**（`*_l` 關節 x > 0）。
- 四元數在本專案一律寫成 `[w, x, y, z]`；glTF 檔內是 `[x, y, z, w]`，讀寫時要轉換。
- MediaPipe world landmarks 的軸向、原點與正負號，**以 fixture 測試實際驗證後**寫進 `src/arm/core/landmarks.py` 的註解，不要憑記憶假設。
- 鏡像：預設輸出是鏡像畫面（像照鏡子）。鏡像只在最後顯示時套用一次，追蹤與 retarget 一律在未鏡像的相機座標中進行。

## 程式慣例
- 型別標註、docstring 簡短；陣列用 `np.ndarray` 並在 docstring 註明 shape 與單位。
- 熱路徑（每幀執行）禁止 Python 逐頂點迴圈。
- 設定集中在 `src/arm/config.py`（dataclass），可由 CLI 參數與 `config.toml` 覆寫。
- 每個模組附單元測試；數值演算法用合成資料做「往返測試」（例如 FK → 假 landmark → retarget → 比較角度）。
- 不要修改 `assets/` 裡的原始檔。需要修正素材時，在載入階段做 runtime 修正，或在 `docs/PROGRESS.md` 記下要請美術修的項目。

## Git
- 每完成一個任務 commit 一次，訊息格式：`[T-xx] 簡述`。
- 不 commit `models/`、`reports/`（golden 圖除外）、大型影片（> 20MB 的 fixture 用 Git LFS 或放外部並在 README 說明）。
