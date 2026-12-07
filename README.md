# ARMirror

一個追蹤服務、多個 app。Python 的 `tracker` 開相機，追蹤姿態與分割，把結果在本機串流出去；每個 app 是一個 Unity 專案，接收後各自呈現。

| 資料夾 | 內容 |
|---|---|
| `tracker/` | Python 追蹤服務（`arm-tracker`） |
| `packages/com.armirror.tracking/` | 所有 app 共用的 Unity 套件 |
| `apps/dressing/` | AR 試穿鏡 |
| `apps/face_tracking/` | 臉部追蹤（基礎版：相機畫面 + 478 點 2D landmark） |
| `apps/avatar_tracking/` | 虛擬人物（尚未開始） |
| `docs/` | 規格、協定、決策、計畫、進度 |

## 需要
- macOS（Apple Silicon）或 64-bit Windows。Python 由 [uv](https://docs.astral.sh/uv/) 管理（3.11 會自動安裝）
- [Git LFS](https://git-lfs.com/)：`apps/dressing` 的角色模型與貼圖放在 LFS
- Unity Hub + Unity 6000.6.12f1

## 取得
```sh
git lfs install            # 每台機器一次
git clone <repo-url> posture
cd posture
git lfs pull               # clone 之前沒裝 LFS 的話，補抓角色素材
```

## 執行
```sh
cd tracker
uv sync
uv run python tools/fetch_models.py               # 第一次：下載 MediaPipe 模型到 tracker/models/
uv run arm-tracker stream --source webcam         # 或影片檔、圖片資料夾；第一次會詢問相機權限
```
然後用 Unity Hub 加入並打開 `apps/dressing`（Unity 6000.6.12f1）。第一次打開要匯入一陣子，而且會開空白場景：到 Project 視窗開 `Assets/Scenes/ArmMirror`，按 Play。一次只開一個 app。

畫面 ring 的預設路徑：macOS 是 `/tmp/armirror.ring`，Windows 是 `%LOCALAPPDATA%\armirror\armirror.ring`。tracker 和 Unity 會對上同一個檔。要換路徑時，`--set bridge.ring_path=...` 和 Unity 的 `ringPath` 填同一個檔案。

如果 repo 放在 macOS 會同步的資料夾（例如 iCloud 的 Desktop），`.venv` 裡的 `.pth` 可能被標成隱藏，造成 `No module named 'arm'`。把 venv 放到別處再連結回來（Windows 不用做這步）：
```sh
cd tracker && rm -rf .venv && mkdir -p ~/.local/share/venvs/arm-tracker \
  && ln -s ~/.local/share/venvs/arm-tracker .venv && uv sync
```

## 開發
- `make check`：tracker 的 lint、授權檢查、測試。Windows 沒有 make 時，在 `tracker/` 裡依序跑 `uv run ruff check .`、`uv run ruff format --check .`、`uv run python tools/check_licenses.py -q`、`uv run pytest -q`。
- Unity 測試：在 app 裡開 Test Runner，EditMode 會一併跑共用套件的測試。
- 用 Claude Code 跑 loop：`./loop.sh`（流程在 `docs/LOOP_PROMPT.md`，紀錄寫在 `reports/loop.log`）。

## 文件
| 檔案 | 內容 |
|---|---|
| `CLAUDE.md` | 專案說明、硬性限制、指令、座標系 |
| `docs/SPEC.md` | 架構、tracker 模組、共用套件、各 app、怎麼加新 app |
| `docs/PROTOCOL.md` | 姿勢封包與畫面 ring 的格式 |
| `docs/ASSETS.md` | 追蹤骨架、Unity 角色與衣櫃素材 |
| `docs/DECISIONS.md` | 已定案決策與依賴授權表 |
| `docs/PLAN.md` | 任務清單 |
| `docs/PROGRESS.md` | 進度紀錄 |
| `docs/LOOP_PROMPT.md` | 每一輪的工作流程 |
