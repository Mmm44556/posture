# Loop Prompt（每一輪的工作流程）

> 把下面這段當作每一輪的固定指令餵給 Claude Code（`./loop.sh`）。

---

你正在開發 ARMirror monorepo：Python 追蹤服務 `tracker/` + Unity 共用套件 `packages/com.armirror.tracking` + Unity app `apps/*`。先讀 `CLAUDE.md`，然後照下面步驟做**一個**任務，做完就結束這一輪。

## 步驟
1. **讀狀態**：讀 `docs/PROGRESS.md`（特別是「下一輪注意事項」）和 `docs/PLAN.md`。
2. **選任務**：選 `PLAN.md` 中第一個符合以下條件的任務：
   - 狀態是 `[ ]`（未完成），
   - 所有 `deps` 都已是 `[x]`，
   - 不是純 `[HUMAN]` 任務。
   如果上一輪留下「進行中」的任務，優先接續它。
3. **確認範圍**：重讀該任務的「做什麼」和「驗收」，以及 `SPEC.md`、`PROTOCOL.md`、`ASSETS.md` 相關章節。範圍以驗收條件為準，不做任務以外的功能。
4. **先寫測試**：把驗收條件寫成測試（能自動化的部分）：Python 用 pytest（在 `tracker/`），Unity 用 EditMode 測試（共用套件或該 app 的測試 asmdef）。Python 測試要能在沒有相機、沒有螢幕的環境跑。
5. **實作**：寫到測試通過。
6. **驗證**：在根目錄跑 `make check`，全部通過才算完成。改到 Unity 時，透過 MCP for Unity 跑該 app 的 EditMode 測試（含共用套件）並檢查 console 沒有編譯錯誤。改到協定時跑 `make fixtures`。
7. **更新文件**：
   - `PLAN.md`：完成的任務改成 `[x]`；含 `[HUMAN]` 子項的任務，自動化部分完成就改成 `[~]`，並在 PROGRESS 列出需要人工確認的事項。
   - `PROGRESS.md`：在最上方新增一筆紀錄（日期、任務、做了什麼、量測數字、遇到的問題、下一輪注意事項）。
   - 做了架構層級的選擇，追加到 `DECISIONS.md`。
8. **Commit**：`[T-xx] 簡述`。然後結束這一輪。

## 規則
- **一輪只做一個任務**。任務太大做不完，就把它拆成 `T-xx.a / T-xx.b` 寫回 PLAN，完成其中一塊。
- **不准為了過測試而修改驗收條件、刪測試、放寬容差、或加 `skip`**。如果你認為驗收條件本身有誤，在 PROGRESS 的「待人工決定」寫明理由，改做下一個任務。
- **卡關處理**：同一個問題嘗試 3 種不同做法仍失敗，就在 PROGRESS 記錄「BLOCKED: 原因、試過什麼、需要什麼」，把任務標成 `[!]`，改做下一個任務。
- **不要碰原始素材**（`tracker/assets/body/`、`apps/*/Assets/Characters/` 的匯入來源、`../armirror-avatar/`）。素材有問題時在載入時修正，並記錄到 PROGRESS 的「素材待修清單」。
- **協定是所有 app 共用的**：改 `docs/PROTOCOL.md` 的格式時只加可選欄位，並同時改 Python、C# 與 fixture。
- **新增依賴**（Python 或 Unity 套件）前先確認授權可商用，記錄到 `DECISIONS.md` 依賴表。只能跑 CUDA 的套件不得進 runtime。
- **熱路徑效能**：每幀執行的程式不得有 Python 逐頂點迴圈。
- 不確定第三方 API 的用法（MediaPipe Tasks、Unity、URP、glTFast）時，以實際安裝版本為準：查 `help()`、原始碼、Unity 的反射或跑小實驗確認，不要憑記憶。
- Unity 在 Play 時不要用 MCP 改場景或執行程式碼；等使用者退出 Play。
- 保持 `make check` 永遠是綠的。若接手時已經是紅的，這一輪的任務就是先修好它。

## 何時停止整個 loop
當 `PLAN.md` 中所有非 `[HUMAN]` 任務都是 `[x]`、`[~]` 或 `[!]`，在 PROGRESS 寫一份總結（完成項、待人工確認項、BLOCKED 項、素材待修清單），然後輸出 `LOOP_DONE` 並結束。
