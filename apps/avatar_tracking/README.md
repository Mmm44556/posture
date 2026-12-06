# avatar_tracking（尚未開始）

虛擬人物 app 的位置：用追蹤到的姿勢驅動一個 Humanoid 角色，不疊衣服。建立方式見 `docs/SPEC.md` §5「加一個新 app」。

共用套件已經有需要的元件：`PoseReceiver` → `PoseApplier`（隱藏的追蹤骨架）→ `AvatarDriver`（轉到任何 Humanoid 角色）；相機背景、鏡像、光線也可以直接用。
