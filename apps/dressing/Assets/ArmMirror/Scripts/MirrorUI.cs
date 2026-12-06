using System.Collections.Generic;
using System.Text;
using UnityEngine;
using UnityEngine.InputSystem;
using UnityEngine.UI;

namespace ArmMirror
{
    /// <summary>
    /// Mirror UI (D-25, redesign of T-62 / D-24). Layout in normalised display coordinates:
    /// header (look name and what it tests), LOOKS column on the left (paged, dwell to wear),
    /// CHANGE column on the right (gender, top, bottom, shoes, accessories: each dwell takes the
    /// next one), guidance at the bottom centre, key help at the bottom left, optional HUD and a
    /// tracking overlay (P): MediaPipe 2D landmarks from the packet (blue) and the driven skeleton
    /// projected by the scene camera (orange). Hands select by dwell (<see cref="DwellSelector"/>,
    /// gesture inputs from the packet, mirrored with the display).
    /// </summary>
    [DefaultExecutionOrder(30)]
    public class MirrorUI : MonoBehaviour
    {
        public PoseApplier applier;
        public MirrorDisplay display;
        public CameraBackground background;
        public BodyFit bodyFit;
        public CameraLight cameraLight;
        public DressingRoom dressing;
        public Camera sceneCamera;
        public bool showHud;
        public bool showPose;
        public float dwellMs = 1000f, graceMs = 150f;
        public const int LooksPerPage = 4;

        public static readonly Dictionary<string, string> Messages = new Dictionary<string, string>
        {
            { "no_person", "Step in front of the mirror" },
            { "too_close", "Step back a little" },
            { "too_far", "Come a little closer" },
            { "move_left", "Move a little to your left" },
            { "move_right", "Move a little to your right" },
        };

        public const string KeyHelp =
            "Left/Right  look    T  top      B  bottom     S  shoes\n" +
            "G  gender        A  accessories        P  pose overlay\n" +
            "M  mirror   X  occlusion   K  leak fill   W  arm width   L  light   H  HUD   F  full screen   Q  quit";

        // MediaPipe pose connections (33 landmarks)
        static readonly int[] Connections =
        {
            0, 1, 1, 2, 2, 3, 3, 7, 0, 4, 4, 5, 5, 6, 6, 8, 9, 10,
            11, 12, 11, 13, 13, 15, 15, 17, 15, 19, 15, 21, 17, 19, 12, 14, 14, 16, 16, 18, 16, 20, 16, 22, 18, 20,
            11, 23, 12, 24, 23, 24, 23, 25, 24, 26, 25, 27, 26, 28, 27, 29, 28, 30, 29, 31, 30, 32, 27, 31, 28, 32,
        };

        static readonly HumanBodyBones[] SkeletonPairs =
        {
            HumanBodyBones.Hips, HumanBodyBones.Spine, HumanBodyBones.Spine, HumanBodyBones.Chest,
            HumanBodyBones.Chest, HumanBodyBones.UpperChest, HumanBodyBones.UpperChest, HumanBodyBones.Neck,
            HumanBodyBones.Neck, HumanBodyBones.Head,
            HumanBodyBones.UpperChest, HumanBodyBones.LeftUpperArm, HumanBodyBones.LeftUpperArm, HumanBodyBones.LeftLowerArm,
            HumanBodyBones.LeftLowerArm, HumanBodyBones.LeftHand,
            HumanBodyBones.UpperChest, HumanBodyBones.RightUpperArm, HumanBodyBones.RightUpperArm, HumanBodyBones.RightLowerArm,
            HumanBodyBones.RightLowerArm, HumanBodyBones.RightHand,
            HumanBodyBones.Hips, HumanBodyBones.LeftUpperLeg, HumanBodyBones.LeftUpperLeg, HumanBodyBones.LeftLowerLeg,
            HumanBodyBones.LeftLowerLeg, HumanBodyBones.LeftFoot,
            HumanBodyBones.Hips, HumanBodyBones.RightUpperLeg, HumanBodyBones.RightUpperLeg, HumanBodyBones.RightLowerLeg,
            HumanBodyBones.RightLowerLeg, HumanBodyBones.RightFoot,
        };

        static readonly Color Accent = new Color(0.30f, 0.85f, 0.95f, 1f);
        static readonly Color Panel = new Color(0.05f, 0.06f, 0.08f, 0.55f);
        static readonly Color Bone = new Color(1f, 0.6f, 0.15f, 0.95f);

        public DwellSelector Selector { get; private set; }
        public int Page { get; private set; }
        public string Hint { get; private set; }

        class TileView { public Image border, fill; public Text value; }

        RectTransform _root, _tilesRoot, _poseRoot;
        readonly Dictionary<string, TileView> _views = new Dictionary<string, TileView>();
        Text _title, _subtitle, _hint, _hud, _help;
        Image[] _cursors;
        Image[] _lmDots, _lmLines, _boneLines;
        Font _font;
        Sprite _round, _disc, _tri;
        int _seenPackets, _ppsCount;
        float _fps, _pps, _ppsClock;
        bool _dirty = true;

        void OnEnable() { if (dressing != null) dressing.Changed += MarkDirty; }
        void OnDisable() { if (dressing != null) dressing.Changed -= MarkDirty; }
        void MarkDirty() => _dirty = true;

        /// <summary>Tiles for the current gender and page (left: page arrows and looks; right: parts).</summary>
        public List<Tile> BuildTiles()
        {
            var t = new List<Tile>();
            const float w = 0.15f, h = 0.095f, gap = 0.012f, top = 0.13f, m = 0.02f;
            float lx = m, rx = 1f - m - w;
            t.Add(new Tile("page:up", lx, top, lx + w, top + 0.045f));
            var looks = MyLooks();
            int pages = Mathf.Max(1, (looks.Count + LooksPerPage - 1) / LooksPerPage);
            Page = Mathf.Clamp(Page, 0, pages - 1);
            float y = top + 0.045f + gap;
            for (int i = Page * LooksPerPage; i < Mathf.Min(looks.Count, (Page + 1) * LooksPerPage); i++)
            {
                t.Add(new Tile("look:" + looks[i].name, lx, y, lx + w, y + h));
                y += h + gap;
            }
            y = top + 0.045f + gap + LooksPerPage * (h + gap);
            t.Add(new Tile("page:down", lx, y, lx + w, y + 0.045f));
            y = top;
            foreach (var id in new[] { "gender", "part:top", "part:bottom", "part:footwear", "acc" })
            {
                t.Add(new Tile(id, rx, y, rx + w, y + 0.075f));
                y += 0.075f + gap;
            }
            return t;
        }

        List<DressingRoom.Look> MyLooks() =>
            dressing == null ? new List<DressingRoom.Look>() : dressing.Looks.FindAll(l => l.gender == dressing.Gender);

        /// <summary>Do what a tile does (gesture or test).</summary>
        public void Activate(string id)
        {
            if (dressing == null) return;
            if (id == "page:up") { Page--; _dirty = true; }
            else if (id == "page:down") { Page++; _dirty = true; }
            else if (id == "gender") { dressing.ToggleGender(); Page = 0; }
            else if (id == "acc") dressing.CycleAccessories();
            else if (id.StartsWith("part:")) dressing.CyclePart(id.Substring(5));
            else if (id.StartsWith("look:"))
            {
                var look = dressing.Looks.Find(l => l.name == id.Substring(5));
                if (look != null) dressing.WearLook(look);
            }
        }

        /// <summary>One packet: guidance and dwell selection. Returns the tile fired, or null.</summary>
        public string Feed(PosePacket p, bool mirror)
        {
            Hint = MirrorHint(p.hint, mirror);
            if (Selector == null || _dirty) Rebuild();
            var hit = Selector.Update(p.hands, p.facing, mirror, p.t * 1000.0);
            if (hit != null) Activate(hit);
            return hit;
        }

        public static string MirrorHint(string code, bool mirror)
        {
            if (string.IsNullOrEmpty(code)) return null;
            if (!mirror) return code;
            return code == "move_left" ? "move_right" : code == "move_right" ? "move_left" : code;
        }

        public static string Pretty(string name)
        {
            if (string.IsNullOrEmpty(name)) return "-";
            var s = name;
            int us = s.IndexOf('_');
            if (us == 3 && (s[0] == 'm' || s[0] == 'f') && char.IsDigit(s[1])) s = s.Substring(0, 3).ToUpperInvariant() + " " + s.Substring(4);
            return s.Replace('_', ' ');
        }

        void Rebuild()
        {
            var tiles = BuildTiles();
            Selector = new DwellSelector(tiles, dwellMs, graceMs);
            _dirty = false;
            if (_tilesRoot != null) BuildTileViews();
        }

        // ------------------------------------------------------------------ frame

        void Update()
        {
            var kb = Keyboard.current;
            if (kb == null || dressing == null) return;
            if (kb.rightArrowKey.wasPressedThisFrame) dressing.CycleLook(1);
            if (kb.leftArrowKey.wasPressedThisFrame) dressing.CycleLook(-1);
            if (kb.tKey.wasPressedThisFrame) dressing.CyclePart(Dressing.Top);
            if (kb.bKey.wasPressedThisFrame) dressing.CyclePart(Dressing.Bottom);
            if (kb.sKey.wasPressedThisFrame) dressing.CyclePart(Dressing.Footwear);
            if (kb.gKey.wasPressedThisFrame) { dressing.ToggleGender(); Page = 0; }
            if (kb.aKey.wasPressedThisFrame) dressing.CycleAccessories();
            if (kb.pKey.wasPressedThisFrame) showPose = !showPose;
            if (kb.hKey.wasPressedThisFrame) showHud = !showHud;
            if (kb.fKey.wasPressedThisFrame) Screen.fullScreen = !Screen.fullScreen;
            if (kb.qKey.wasPressedThisFrame)
            {
#if UNITY_EDITOR
                UnityEditor.EditorApplication.isPlaying = false;
#else
                Application.Quit();
#endif
            }
        }

        void LateUpdate()
        {
            float dt = Time.unscaledDeltaTime;
            _fps = _fps <= 0f ? 1f / Mathf.Max(dt, 1e-4f) : Mathf.Lerp(_fps, 1f / Mathf.Max(dt, 1e-4f), 0.05f);
            bool mirror = display == null || display.mirror;
            if (_root == null && !BuildUi()) return;
            if (_dirty) Rebuild();
            if (applier != null && applier.PacketCount != _seenPackets)
            {
                _ppsCount += applier.PacketCount - _seenPackets;
                _seenPackets = applier.PacketCount;
                Feed(applier.LastPacket, mirror);
            }
            _ppsClock += dt;
            if (_ppsClock >= 1f) { _pps = _ppsCount / _ppsClock; _ppsCount = 0; _ppsClock = 0f; }
            Draw(mirror);
        }

        // ------------------------------------------------------------------ UI build

        bool BuildUi()
        {
            if (display == null || display.Image == null) return false;
            _font = Resources.GetBuiltinResource<Font>("LegacyRuntime.ttf");
            _round = RoundedSprite(64, 18);
            _disc = Disc(64);
            _tri = Triangle(64);
            _root = NewRect("MirrorUI", display.Image.transform);
            Stretch(_root, 0, 0, 1, 1);

            var header = NewImage("header", _root, Panel, _round);
            StretchDisplay(header.rectTransform, 0.19f, 0.015f, 0.81f, 0.095f);
            _title = NewText("title", header.rectTransform, 26, TextAnchor.UpperCenter, FontStyle.Bold);
            Stretch(_title.rectTransform, 0, 0.4f, 1, 1, 6);
            _subtitle = NewText("test", header.rectTransform, 15, TextAnchor.LowerCenter, FontStyle.Normal);
            _subtitle.color = new Color(1f, 1f, 1f, 0.75f);
            Stretch(_subtitle.rectTransform, 0, 0, 1, 0.45f, 6);

            foreach (var (label, x0) in new[] { ("LOOKS", 0.02f), ("CHANGE", 0.83f) })
            {
                var l = NewText(label, _root, 13, TextAnchor.LowerLeft, FontStyle.Bold);
                l.color = Accent;
                StretchDisplay(l.rectTransform, x0 + 0.005f, 0.10f, x0 + 0.15f, 0.125f);
            }

            _tilesRoot = NewRect("tiles", _root);
            Stretch(_tilesRoot, 0, 0, 1, 1);

            _hint = NewText("hint", _root, 30, TextAnchor.MiddleCenter, FontStyle.Bold);
            StretchDisplay(_hint.rectTransform, 0.15f, 0.80f, 0.85f, 0.87f);
            _hint.gameObject.AddComponent<Outline>().effectColor = new Color(0, 0, 0, 0.6f);

            _help = NewText("keys", _root, 13, TextAnchor.LowerLeft, FontStyle.Normal);
            StretchDisplay(_help.rectTransform, 0.02f, 0.88f, 0.98f, 0.985f);
            _help.text = KeyHelp;
            _help.gameObject.AddComponent<Shadow>().effectDistance = new Vector2(1, -1);

            _hud = NewText("hud", _root, 13, TextAnchor.UpperLeft, FontStyle.Normal);
            StretchDisplay(_hud.rectTransform, 0.19f, 0.105f, 0.81f, 0.40f);
            _hud.gameObject.AddComponent<Shadow>().effectDistance = new Vector2(1, -1);

            _poseRoot = NewRect("pose overlay", _root);
            Stretch(_poseRoot, 0, 0, 1, 1);
            _lmLines = new Image[Connections.Length / 2];
            for (int i = 0; i < _lmLines.Length; i++) _lmLines[i] = NewImage("lm line", _poseRoot, new Color(0.35f, 0.75f, 1f, 0.9f), null);
            _lmDots = new Image[33];
            for (int i = 0; i < 33; i++) { _lmDots[i] = NewImage("lm " + i, _poseRoot, Color.white, _disc); _lmDots[i].rectTransform.sizeDelta = new Vector2(9, 9); }
            _boneLines = new Image[SkeletonPairs.Length / 2];
            for (int i = 0; i < _boneLines.Length; i++) _boneLines[i] = NewImage("bone", _poseRoot, Bone, null);

            _cursors = new Image[2];
            for (int i = 0; i < 2; i++)
            {
                _cursors[i] = NewImage("hand " + i, _root, new Color(Accent.r, Accent.g, Accent.b, 0.85f), _disc);
                _cursors[i].rectTransform.sizeDelta = new Vector2(26, 26);
                _cursors[i].gameObject.AddComponent<Outline>().effectColor = new Color(1, 1, 1, 0.8f);
            }
            _dirty = true;
            return true;
        }

        void BuildTileViews()
        {
            foreach (Transform c in _tilesRoot) Destroy(c.gameObject);
            _views.Clear();
            foreach (var t in Selector.Tiles)
            {
                var border = NewImage(t.id, _tilesRoot, new Color(1, 1, 1, 0f), _round);
                StretchDisplay(border.rectTransform, t.x0, t.y0, t.x1, t.y1);
                var bg = NewImage("bg", border.rectTransform, Panel, _round);
                Stretch(bg.rectTransform, 0, 0, 1, 1, 3);
                var fill = NewImage("dwell", bg.rectTransform, new Color(Accent.r, Accent.g, Accent.b, 0.35f), _round);
                Stretch(fill.rectTransform, 0, 0, 1, 0);
                var v = new TileView { border = border, fill = fill };
                if (t.id.StartsWith("page:"))
                {
                    var tri = NewImage("arrow", bg.rectTransform, new Color(1, 1, 1, 0.85f), _tri);
                    tri.preserveAspect = true;
                    Stretch(tri.rectTransform, 0.3f, 0.15f, 0.7f, 0.85f);
                    if (t.id == "page:down") tri.rectTransform.localEulerAngles = new Vector3(0, 0, 180);
                }
                else if (t.id.StartsWith("look:"))
                {
                    var look = dressing.Looks.Find(l => l.name == t.id.Substring(5));
                    if (look != null && look.preview != null)
                    {
                        var th = new GameObject("preview", typeof(RectTransform), typeof(RawImage)).GetComponent<RawImage>();
                        th.rectTransform.SetParent(bg.rectTransform, false);
                        th.texture = look.preview;
                        th.uvRect = new Rect(0f, 0f, 1f / 3f, 1f);  // front view of the 3-view preview
                        th.raycastTarget = false;
                        Stretch(th.rectTransform, 0.02f, 0.22f, 0.98f, 0.98f);
                        var arf = th.gameObject.AddComponent<AspectRatioFitter>();
                        arf.aspectMode = AspectRatioFitter.AspectMode.FitInParent;
                        arf.aspectRatio = look.preview.width / 3f / look.preview.height;
                    }
                    var name = NewText("name", bg.rectTransform, 12, TextAnchor.LowerCenter, FontStyle.Bold);
                    name.text = look != null ? Pretty(look.name) : t.id;
                    Stretch(name.rectTransform, 0, 0, 1, 0.25f, 3);
                }
                else
                {
                    var label = NewText("label", bg.rectTransform, 12, TextAnchor.UpperCenter, FontStyle.Bold);
                    label.color = Accent;
                    label.text = t.id == "gender" ? "GENDER" : t.id == "acc" ? "ACCESSORIES" : t.id.Substring(5).ToUpperInvariant();
                    Stretch(label.rectTransform, 0, 0.5f, 1, 1, 4);
                    v.value = NewText("value", bg.rectTransform, 13, TextAnchor.LowerCenter, FontStyle.Normal);
                    Stretch(v.value.rectTransform, 0, 0, 1, 0.55f, 4);
                }
                _views[t.id] = v;
            }
        }

        // ------------------------------------------------------------------ draw

        void Draw(bool mirror)
        {
            var p = applier != null ? applier.LastPacket : null;
            bool live = applier != null && applier.LivePose;
            if (!live && Selector != null && Selector.ProgressId != null) Selector.Reset();

            var look = dressing != null ? dressing.CurrentLook : null;
            _title.text = look != null ? Pretty(look.name) : "ArMirror";
            _subtitle.text = look != null ? look.test : "";

            var d = dressing != null ? dressing.Current : null;
            foreach (var kv in _views)
            {
                bool selected = kv.Key.StartsWith("look:") && look != null && kv.Key == "look:" + look.name;
                kv.Value.border.color = selected ? Accent : new Color(1, 1, 1, 0f);
                float prog = Selector != null && Selector.ProgressId == kv.Key ? Selector.Progress : 0f;
                kv.Value.fill.rectTransform.anchorMax = new Vector2(1f, prog);
                if (kv.Value.value != null && d != null)
                {
                    string val = kv.Key == "gender" ? (dressing.Gender == "m" ? "Men" : "Women")
                        : kv.Key == "acc" ? DressingRoom.AccessoryModes[dressing.AccessoryMode]
                        : kv.Key == "part:top" ? Pretty(d.Worn[Dressing.Top] ?? d.Worn[Dressing.Full])
                        : kv.Key == "part:bottom" ? (d.Worn[Dressing.Full] != null ? "(one piece)" : Pretty(d.Worn[Dressing.Bottom]))
                        : Pretty(d.Worn[Dressing.Footwear]);
                    kv.Value.value.text = val;
                }
            }

            var hands = p != null && p.facing ? p.hands : null;
            for (int i = 0; i < 2; i++)
            {
                bool on = hands != null && hands.Length >= 2 * i + 2;
                _cursors[i].enabled = on;
                if (on) Place(_cursors[i].rectTransform, Disp(hands[2 * i], hands[2 * i + 1], mirror));
            }

            bool showHint = applier != null && applier.PacketCount > 0 && Hint != null;
            _hint.enabled = showHint;
            if (showHint) _hint.text = Messages.TryGetValue(Hint, out var msg) ? msg : Hint;
            _hud.enabled = showHud;
            if (showHud) _hud.text = HudText(p, live);
            DrawPose(p, mirror);
        }

        /// <summary>Normalised image point (y down, unmirrored) -> display point (y down).</summary>
        static Vector2 Disp(float x, float y, bool mirror) => new Vector2(mirror ? 1f - x : x, y);

        void Place(RectTransform r, Vector2 disp)
        {
            r.anchorMin = r.anchorMax = new Vector2(disp.x, 1f - disp.y);
            r.anchoredPosition = Vector2.zero;
        }

        void Line(Image img, Vector2 a, Vector2 b, float width)
        {
            var size = _poseRoot.rect.size;
            var pa = new Vector2(a.x * size.x, (1f - a.y) * size.y);
            var pb = new Vector2(b.x * size.x, (1f - b.y) * size.y);
            var r = img.rectTransform;
            r.anchorMin = r.anchorMax = Vector2.zero;
            r.pivot = new Vector2(0f, 0.5f);
            r.anchoredPosition = pa;
            var d = pb - pa;
            r.sizeDelta = new Vector2(d.magnitude, width);
            r.localEulerAngles = new Vector3(0, 0, Mathf.Atan2(d.y, d.x) * Mathf.Rad2Deg);
        }

        void DrawPose(PosePacket p, bool mirror)
        {
            bool lmOn = showPose && p != null && p.lm2d != null && p.lm2d.Length == 99;
            for (int i = 0; i < 33; i++)
            {
                _lmDots[i].enabled = lmOn;
                if (!lmOn) continue;
                float vis = p.lm2d[3 * i + 2];
                _lmDots[i].color = vis >= 0.5f ? new Color(0.35f, 0.75f, 1f, 1f) : new Color(1f, 0.3f, 0.3f, 0.6f);
                Place(_lmDots[i].rectTransform, Disp(p.lm2d[3 * i], p.lm2d[3 * i + 1], mirror));
            }
            for (int k = 0; k < _lmLines.Length; k++)
            {
                _lmLines[k].enabled = lmOn;
                if (!lmOn) continue;
                int a = Connections[2 * k], b = Connections[2 * k + 1];
                bool vis = p.lm2d[3 * a + 2] >= 0.5f && p.lm2d[3 * b + 2] >= 0.5f;
                _lmLines[k].color = vis ? new Color(0.35f, 0.75f, 1f, 0.9f) : new Color(1f, 0.3f, 0.3f, 0.4f);
                Line(_lmLines[k], Disp(p.lm2d[3 * a], p.lm2d[3 * a + 1], mirror), Disp(p.lm2d[3 * b], p.lm2d[3 * b + 1], mirror), 3f);
            }
            var anim = dressing != null && dressing.Host != null ? dressing.Host.GetComponent<Animator>() : null;
            bool boneOn = showPose && anim != null && sceneCamera != null && applier != null && applier.LivePose;
            for (int k = 0; k < _boneLines.Length; k++)
            {
                _boneLines[k].enabled = false;
                if (!boneOn) continue;
                var ta = anim.GetBoneTransform(SkeletonPairs[2 * k]);
                var tb = anim.GetBoneTransform(SkeletonPairs[2 * k + 1]);
                if (ta == null || tb == null) continue;
                var va = sceneCamera.WorldToViewportPoint(ta.position);
                var vb = sceneCamera.WorldToViewportPoint(tb.position);
                if (va.z <= 0f || vb.z <= 0f) continue;
                _boneLines[k].enabled = true;
                Line(_boneLines[k], Disp(va.x, 1f - va.y, mirror), Disp(vb.x, 1f - vb.y, mirror), 4f);
            }
        }

        string HudText(PosePacket p, bool live)
        {
            var sb = new StringBuilder();
            sb.AppendLine($"fps {_fps:F0}   packets/s {_pps:F0}   seq {(p != null ? p.seq : -1)}   person {(live ? "yes" : "no")}");
            if (background != null)
                sb.AppendLine($"frames paired {background.Paired} / unpaired {background.Unpaired}   occlusion {(background.ForegroundActive ? "on" : "off")}   leak fill {(background.LeakActive ? "on" : "off")} (plate {background.PlateUpdates})");
            if (bodyFit != null)
            {
                var f = bodyFit.Current;
                var ua = f != null ? f.anim.GetBoneTransform(HumanBodyBones.LeftUpperArm) : null;
                float g = ua != null && f.G.TryGetValue(ua, out var v) ? v : 1f;
                sb.AppendLine($"arm width x{g:F2}   limit {(bodyFit.limitArms ? "x" + bodyFit.armGirthMax.ToString("F2") : "off")} (W)");
            }
            if (p != null)
                sb.AppendLine($"facing {(p.facing ? "yes" : "no")}   hands {(p.hands != null ? p.hands.Length / 2 : 0)}   hint {(string.IsNullOrEmpty(p.hint) ? "-" : p.hint)}");
            if (applier != null && applier.LastLight != null)
            {
                var l = applier.LastLight;
                sb.AppendLine($"light rgb {l[0]:F2} {l[1]:F2} {l[2]:F2}  x{l[3]:F2}" + (cameraLight != null && !cameraLight.follow ? " (off)" : ""));
            }
            if (dressing != null)
                sb.AppendLine($"wearing {string.Join(", ", dressing.Current.Outfit)}   accessories {DressingRoom.AccessoryModes[dressing.AccessoryMode]}   occluder {dressing.OccluderTriangles} tris");
            return sb.ToString();
        }

        // ------------------------------------------------------------------ helpers

        RectTransform NewRect(string name, Transform parent)
        {
            var r = new GameObject(name, typeof(RectTransform)).GetComponent<RectTransform>();
            r.SetParent(parent, false);
            return r;
        }

        Image NewImage(string name, Transform parent, Color c, Sprite sprite)
        {
            var img = new GameObject(name, typeof(RectTransform), typeof(Image)).GetComponent<Image>();
            img.rectTransform.SetParent(parent, false);
            img.color = c;
            img.raycastTarget = false;
            if (sprite != null)
            {
                img.sprite = sprite;
                if (sprite == _round) { img.type = Image.Type.Sliced; img.pixelsPerUnitMultiplier = 2f; }
            }
            return img;
        }

        Text NewText(string name, Transform parent, int size, TextAnchor anchor, FontStyle style)
        {
            var t = new GameObject(name, typeof(RectTransform), typeof(Text)).GetComponent<Text>();
            t.rectTransform.SetParent(parent, false);
            t.font = _font;
            t.fontSize = size;
            t.fontStyle = style;
            t.alignment = anchor;
            t.color = Color.white;
            t.raycastTarget = false;
            t.horizontalOverflow = HorizontalWrapMode.Wrap;
            t.verticalOverflow = VerticalWrapMode.Overflow;
            return t;
        }

        static void Stretch(RectTransform r, float x0, float y0, float x1, float y1, float inset = 0f)
        {
            r.anchorMin = new Vector2(x0, y0);
            r.anchorMax = new Vector2(x1, y1);
            r.offsetMin = new Vector2(inset, inset);
            r.offsetMax = new Vector2(-inset, -inset);
        }

        /// <summary>Stretch to a rectangle given in display coordinates (y down).</summary>
        static void StretchDisplay(RectTransform r, float x0, float y0, float x1, float y1) =>
            Stretch(r, x0, 1f - y1, x1, 1f - y0);

        static Sprite RoundedSprite(int n, int radius)
        {
            var tex = new Texture2D(n, n, TextureFormat.RGBA32, false) { name = "ui rounded", wrapMode = TextureWrapMode.Clamp };
            for (int y = 0; y < n; y++)
                for (int x = 0; x < n; x++)
                {
                    float cx = Mathf.Clamp(x + 0.5f, radius, n - radius), cy = Mathf.Clamp(y + 0.5f, radius, n - radius);
                    float d = Mathf.Sqrt((x + 0.5f - cx) * (x + 0.5f - cx) + (y + 0.5f - cy) * (y + 0.5f - cy));
                    tex.SetPixel(x, y, new Color(1, 1, 1, Mathf.Clamp01(radius - d + 0.5f)));
                }
            tex.Apply();
            return Sprite.Create(tex, new Rect(0, 0, n, n), new Vector2(0.5f, 0.5f), 100f, 0, SpriteMeshType.FullRect,
                                 new Vector4(radius, radius, radius, radius));
        }

        static Sprite Disc(int n)
        {
            var tex = new Texture2D(n, n, TextureFormat.RGBA32, false) { name = "ui disc" };
            float r = n / 2f;
            for (int y = 0; y < n; y++)
                for (int x = 0; x < n; x++)
                {
                    float d = Mathf.Sqrt((x + 0.5f - r) * (x + 0.5f - r) + (y + 0.5f - r) * (y + 0.5f - r));
                    tex.SetPixel(x, y, new Color(1, 1, 1, Mathf.Clamp01(r - d)));
                }
            tex.Apply();
            return Sprite.Create(tex, new Rect(0, 0, n, n), new Vector2(0.5f, 0.5f));
        }

        static Sprite Triangle(int n)
        {
            var tex = new Texture2D(n, n, TextureFormat.RGBA32, false) { name = "ui triangle" };
            for (int y = 0; y < n; y++)
                for (int x = 0; x < n; x++)
                {
                    float half = (n - 1 - y) * 0.5f;  // apex at the top
                    float inside = Mathf.Min(x + 0.5f - (n / 2f - half), (n / 2f + half) - (x + 0.5f));
                    tex.SetPixel(x, y, new Color(1, 1, 1, Mathf.Clamp01(inside)));
                }
            tex.Apply();
            return Sprite.Create(tex, new Rect(0, 0, n, n), new Vector2(0.5f, 0.5f));
        }
    }
}
