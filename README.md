# armirror：給 Claude Code 的開發文件包

## 怎麼開始
1. 建一個空的 git repo，把這個資料夾的內容全部放進去。
2. 把 `封存.zip` 解壓到 `assets/`（應該有 `assets/body/` 和 `assets/garments/`）。
3. 安裝 uv 和 Claude Code，在 repo 根目錄執行：
   - 單輪試跑：`claude -p "$(cat docs/LOOP_PROMPT.md)"`
   - 連續 loop：`./loop.sh`（`MAX_ITER=50 ./loop.sh` 可限制輪數，紀錄在 `reports/loop.log`）
4. 無人值守跑 loop 時，要先在 `.claude/settings.json` 允許它需要的指令（例如 `uv`、`make`、`git`、`python`），否則每輪都會停下來等權限確認。
5. 定期看 `docs/PROGRESS.md` 的「待人工處理」和「待人工決定」，標 `[HUMAN]` 的事項要你親自做。

## 文件
| 檔案 | 內容 |
|---|---|
| `CLAUDE.md` | 專案說明、硬性限制、指令、座標系（Claude Code 每次都會讀） |
| `docs/LOOP_PROMPT.md` | 每一輪的工作流程與規則 |
| `docs/PLAN.md` | 任務清單（M0–M9）、依賴、驗收條件 |
| `docs/SPEC.md` | 架構、模組介面、演算法、測試策略 |
| `docs/ASSETS.md` | 素材格式規格與檢測出的瑕疵 |
| `docs/DECISIONS.md` | 已定案決策與依賴授權表 |
| `docs/PROGRESS.md` | 進度紀錄（loop 會持續更新） |
