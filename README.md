# ARMirror

一個追蹤服務、多個 app。Python 的 `tracker` 開相機，追蹤姿態與分割，把結果在本機串流出去；每個 app 是一個 Unity 專案，接收後各自呈現。

| 資料夾 | 內容 |
|---|---|
| `tracker/` | Python 追蹤服務（`arm-tracker`） |
| `packages/com.armirror.tracking/` | 所有 app 共用的 Unity 套件 |
| `apps/dressing/` | AR 試穿鏡 |
| `apps/face_tracking/` | 臉部追蹤（尚未開始） |
| `apps/avatar_tracking/` | 虛擬人物（尚未開始） |
| `docs/` | 規格、協定、決策、計畫、進度 |

## 執行
```sh
cd tracker
uv sync
uv run python tools/fetch_models.py               # 第一次：下載 MediaPipe 模型
uv run arm-tracker stream --source webcam         # 或影片檔、圖片資料夾
```
然後用 Unity Hub 打開 `apps/dressing`（Unity 6000.6.12f1），開 `Assets/Scenes/ArmMirror` 按 Play。一次只開一個 app。

## 開發
- `make check`：tracker 的 lint、授權檢查、測試。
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
