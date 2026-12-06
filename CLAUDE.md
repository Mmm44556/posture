# ARMirror monorepo（posture）

一個 Python 追蹤服務 + 多個 Unity app。Python 開相機、追蹤姿態與分割，把結果串流出去；各個 app（Unity）接收後各自呈現：試穿、臉部追蹤、虛擬人物……（D-27）。
路線是「即時 3D」（類似 ZERO10），**不是**擴散模型生成圖片（D-01）。

本專案以 loop engineering 方式開發：每一輪讀 `docs/LOOP_PROMPT.md` 的流程執行。

## 必讀文件（依序）
1. `docs/LOOP_PROMPT.md`：每一輪要做的事、規則、何時停
2. `docs/PLAN.md`：任務清單、依賴、驗收條件（唯一的任務來源）
3. `docs/PROGRESS.md`：目前進度與上一輪留下的筆記
4. `docs/SPEC.md`：架構、模組、各 app、怎麼加新 app
5. `docs/PROTOCOL.md`：tracker → app 的封包與 ring 格式（改它等於改所有 app）
6. `docs/ASSETS.md`：追蹤骨架與 Unity 角色、衣櫃素材規格
7. `docs/DECISIONS.md`：已定案的決策，不要推翻；新決策追加在最後

## 結構
```
tracker/                         Python 追蹤服務（uv 專案，套件 arm-tracker）
  src/arm/core/                  相機、姿態、分割、濾波、retarget、placement、體型貼合、光線、手勢、封包、ring
  src/arm/service/               CLI `arm-tracker stream`
  assets/body/                   追蹤骨架 TRYON_RIG_v1（glb、joints、rom_poses）
  fixtures/ tests/ tools/        測試輸入、pytest、開發工具
  models/ reports/               下載的模型、產出報告（不進 git）
packages/com.armirror.tracking/  Unity 共用套件：接收、相機背景、鏡像、光線、AvatarDriver、shader、協定 fixture
apps/dressing/                   Unity app：AR 試穿鏡
apps/face_tracking/              Unity app：臉部追蹤（基礎版，2D landmark）
apps/avatar_tracking/            Unity app（尚未開始）
docs/                            文件
```
- `arm.core` 不得 import `arm.service`，也不得依賴任何 app。
- app 只透過 `docs/PROTOCOL.md` 的格式拿資料，不 import 任何 Python。
- 多個 app 共用的 C# 放 `packages/com.armirror.tracking`；只有一個 app 用的放該 app 的 `Assets/`。

## 硬性限制（違反任何一條都算任務失敗）
- **tracker 是純 Python**，不依賴任何遊戲引擎。重運算用 numpy 向量化。app 與 tracker 之間只透過本機傳輸溝通（UDP JSON 姿勢、檔案型 mmap 畫面／遮罩／label）。**相機只由 Python 開啟**。
- **開發機是 Mac M4 / 48GB / Apple Silicon**，沒有 CUDA。不得引入只能跑 CUDA 的依賴。
- **授權必須可商用**。不得使用 SMPL/SMPL-X/MANO 系列模型檔，或任何輸出 SMPL 參數的模型；不得使用 CC-BY-NC / 研究限定授權的模型、權重或素材。新增任何依賴（Python 或 Unity 套件）前，先確認授權並記錄到 `docs/DECISIONS.md` 的依賴表。
- **tracker 的功能都要能 headless 執行與測試**：輸入可以是影片檔、圖片資料夾或 landmark JSON。Unity 端的邏輯用 EditMode 測試。需要真相機、真螢幕、真人的驗收標成 `[HUMAN]`，loop 不能自行勾選。
- 影像只在本機處理，不上傳任何雲端服務（D-09）。

## 環境與指令
- Python 3.11，用 `uv` 管理，所有 Python 指令在 `tracker/` 裡執行。
- 根目錄 `make check` = tracker 的 `ruff check` + `ruff format --check` + 授權檢查 + `pytest -q`。每一輪結束前必須通過。`make test-fast` 跳過 `slow`。
- `make bench`：tracker 各階段每幀耗時，輸出 `tracker/reports/bench.json` 與 `.md`（數字只在 M4 上有意義；跑的時候關掉 Unity 等吃 CPU 的程式）。
- `tracker/.venv` 是指到 `~/.local/share/venvs/arm-tracker` 的連結：venv 放在 Desktop 底下時，`.pth` 會被標成隱藏而讓 `import arm` 失敗。
- 串流：`cd tracker && uv run arm-tracker stream --source webcam`（或影片檔、圖片資料夾），然後在 Unity 開 app 按 Play。一次只開一個 app（共用 port 與 ring）。
- 模型檔：`cd tracker && uv run python tools/fetch_models.py`（存到 `tracker/models/`，不進 git）。
- 協定 fixture：`cd tracker && uv run python tools/export_protocol_fixtures.py`（寫進共用套件的 `Tests/Editor/Fixtures/`；Python 測試會檢查是否過期）。
- Unity：Unity 6000.6.12f1 + URP 17.6.0。用 Unity Hub 開 `apps/<name>`。Editor 操作透過 MCP for Unity（127.0.0.1:6400）；EditMode 測試包含共用套件（manifest 的 `testables`）。

## 座標系與單位（容易出錯，務必遵守）
- 追蹤骨架與封包是 glTF 慣例：**Y 軸朝上、公尺、角色面向 +Z、角色左側在 +X**（`*_l` 關節 x > 0）。
- 四元數在 Python 與封包一律寫成 `[w, x, y, z]`；glTF 檔內是 `[x, y, z, w]`，讀寫時要轉換。
- Unity 端只在一個地方換座標（`PoseConvert`）：位置 `(x,y,z) → (-x,y,z)`、旋轉 `[w,x,y,z] → new Quaternion(x,-y,-z,w)`。
- 鏡像：顯示是鏡像畫面（像照鏡子），只在最後顯示時套用一次（`MirrorDisplay`）。追蹤、retarget、封包裡的 2D 座標一律是**未鏡像**的相機座標。

## 程式慣例
- Python：型別標註、docstring 簡短；陣列用 `np.ndarray` 並在 docstring 註明 shape 與單位。每幀執行的程式禁止逐點 Python 迴圈。設定集中在 `tracker/src/arm/config.py`，可由 `--config config.toml` 與 `--set key=value` 覆寫。
- 每個模組附單元測試；數值演算法用合成資料做往返測試（例如 FK → 假 landmark → retarget → 比較角度）。
- C#：namespace `ArmMirror`；共用套件的 asmdef 是 `ArmMirror.Tracking`，app 的是 `ArmMirror.<App>`。Unity 檔案搬動時連同 `.meta` 一起搬（場景靠 GUID 參照）。
- 不要修改原始素材（`tracker/assets/body/`、`apps/*/Assets/Characters/` 的匯入來源）。素材問題在載入時修，或記到 `docs/PROGRESS.md`。
- `../armirror-avatar/`（衣櫃生成腳本）不要修改；要重新生成在那裡執行 `python3 make_wardrobe.py`。它的 `.blender_user/` 也不要動。另一個 Blender 程序可能在跑，不要關掉或改它的設定。

## Git
- 每完成一個任務 commit 一次，訊息格式：`[T-xx] 簡述`。不 push。
- 不 commit `tracker/models/`、`reports/`、`.venv`、Unity 的 `Library/`、`Temp/`、`UserSettings/`、大型影片。`apps/*/Assets/Characters/**` 的 fbx、png 走 Git LFS。
- 第三方下載的素材（例如 CLO 匯出）不進 git，也不放進 app，除非授權已確認可商用。
