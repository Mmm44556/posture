using System;
using System.Collections.Generic;
using UnityEngine;
using Object = UnityEngine.Object;

namespace ArmMirror
{
    /// <summary>
    /// Outfit switching on one skeleton per gender (D-25). At start every outfit file
    /// (armirror-avatar wardrobe: armature + body + eyes + clothes, A-pose, mixamorig bones) is
    /// instantiated and its SkinnedMeshRenderers are rebound by bone name onto the scene
    /// character of that gender (the "host", driven by its AvatarDriver); the file's own armature
    /// is discarded. Same-gender files share skeleton and bind poses exactly, so rebinding is
    /// lossless. Clothes become pieces (unique per item name); accessories (no body) likewise.
    ///
    /// Body: each file has its own body with the skin under its clothes removed. The occluder for
    /// what is worn keeps only the triangles that every source file of the worn pieces kept (an
    /// item never shows skin its own file had cut away), drops hand triangles (hands are
    /// occluded by the camera mask, pixel-exact; a mis-tracked body hand cut hand-shaped holes
    /// in the clothes), and is drawn depth-only, inset along the normals so tight clothes do not
    /// lose fragments to it. Accessories draw after the camera foreground (face/hair/hands
    /// mask), so glasses, hats and gloves stay on top of the real face and hands.
    /// </summary>
    [DefaultExecutionOrder(-50)]  // build before AvatarDriver.Start registers the host's renderers
    public class DressingRoom : MonoBehaviour
    {
        [Serializable]
        public class Look
        {
            public string name, gender, test;
            public List<string> items = new List<string>();
            public Texture2D preview;
        }

        public PoseApplier applier;
        [Tooltip("Scene characters (instances of m01 / f01) with AvatarDriver; only one is active.")]
        public GameObject maleHost, femaleHost;
        public List<GameObject> outfitPrefabs = new List<GameObject>();
        public List<GameObject> accessoryPrefabs = new List<GameObject>();
        public List<Texture2D> previews = new List<Texture2D>();
        [Tooltip("armirror-avatar out/wardrobe_index.json (test descriptions).")]
        public TextAsset index;
        public Shader occluderShader;
        [Tooltip("Occluder body pulled inwards along its normals (m).")]
        public float occluderInset = 0.004f;
        public string startLook = "m01_tee_jeans";

        public static readonly string[] AccessoryModes = { "none", "jewelry", "glasses", "hat", "gloves", "all" };

        public string Gender { get; private set; } = "m";
        public Look CurrentLook { get; private set; }
        public int AccessoryMode { get; private set; }
        public readonly List<Look> Looks = new List<Look>();
        public Dressing Current => _dress[Gender];
        public GameObject Host => Gender == "m" ? maleHost : femaleHost;
        /// <summary>Occluder triangle count (tests, HUD).</summary>
        public int OccluderTriangles { get; private set; }
        public event Action Changed;

        class Source { public string name, gender; public SkinnedMeshRenderer body; public HashSet<long> keep; }

        readonly Dictionary<string, Dressing> _dress = new Dictionary<string, Dressing>();
        readonly Dictionary<string, Look> _lastLook = new Dictionary<string, Look>();
        readonly Dictionary<string, SkinnedMeshRenderer> _piece = new Dictionary<string, SkinnedMeshRenderer>();  // gender/item
        readonly Dictionary<string, string> _pieceSource = new Dictionary<string, string>();
        readonly Dictionary<string, Source> _source = new Dictionary<string, Source>();
        readonly Dictionary<string, List<(SkinnedMeshRenderer smr, string group)>> _acc = new Dictionary<string, List<(SkinnedMeshRenderer, string)>>();
        readonly Dictionary<string, SkinnedMeshRenderer> _occluder = new Dictionary<string, SkinnedMeshRenderer>();
        readonly Dictionary<string, Mesh> _occluderCache = new Dictionary<string, Mesh>();
        readonly List<Object> _owned = new List<Object>();
        Material _occluderMat;
        bool _built;

        void Awake() => Build();

        void OnDestroy()
        {
            foreach (var o in _owned)
                if (o != null) { if (Application.isPlaying) Destroy(o); else DestroyImmediate(o); }
        }

        // ------------------------------------------------------------------ build

        public void Build()
        {
            if (_built) return;
            _built = true;
            if (occluderShader == null) occluderShader = Shader.Find("ArmMirror/DepthOnly");
            _occluderMat = new Material(occluderShader) { name = "BodyOccluder (runtime)" };
            _occluderMat.SetFloat("_Inset", occluderInset);
            _owned.Add(_occluderMat);
            // Rest-align both hosts now, while the CC0 rig is still at rest: an inactive host's
            // Awake would only run at the first gender switch, against a live pose.
            foreach (var host in new[] { maleHost, femaleHost })
                if (host != null && host.TryGetComponent<AvatarDriver>(out var drv)) drv.Init();
            var tests = ParseTests(index != null ? index.text : null);
            var items = new Dictionary<string, List<string>> { { "m", new List<string>() }, { "f", new List<string>() } };
            foreach (var host in new[] { maleHost, femaleHost })
                if (host != null)  // the host's own meshes are duplicates of its file's
                    foreach (var smr in host.GetComponentsInChildren<SkinnedMeshRenderer>(true))
                        DestroyNow(smr.gameObject);

            foreach (var prefab in outfitPrefabs)
            {
                if (prefab == null) continue;
                string g = prefab.name.StartsWith("f") ? "f" : "m";
                var host = HostOf(g);
                if (host == null) continue;
                var look = new Look { name = prefab.name, gender = g, test = tests.TryGetValue(prefab.name, out var t) ? t : "" };
                look.preview = previews.Find(p => p != null && p.name.StartsWith(prefab.name));
                foreach (var (smr, item) in Adopt(prefab, host))
                {
                    if (item == "body")
                    {
                        _source[prefab.name] = new Source { name = prefab.name, gender = g, body = smr, keep = TriangleKeys(smr.sharedMesh) };
                        smr.gameObject.SetActive(false);
                        continue;
                    }
                    if (item == "low-poly")  // eyes: one depth-only copy per gender
                    {
                        if (!_occluder.ContainsKey(g + "/eyes")) { _occluder[g + "/eyes"] = smr; SetMaterial(smr, _occluderMat); }
                        else DestroyNow(smr.gameObject);
                        continue;
                    }
                    look.items.Add(item);
                    var key = g + "/" + item;
                    if (_piece.ContainsKey(key)) { DestroyNow(smr.gameObject); continue; }
                    _piece[key] = smr;
                    _pieceSource[key] = prefab.name;
                    items[g].Add(item);
                    smr.gameObject.SetActive(false);
                }
                Looks.Add(look);
            }
            foreach (var prefab in accessoryPrefabs)
            {
                if (prefab == null) continue;
                string g = prefab.name.Contains("female") ? "f" : "m";
                var host = HostOf(g);
                if (host == null) continue;
                if (!_acc.ContainsKey(g)) _acc[g] = new List<(SkinnedMeshRenderer, string)>();
                foreach (var (smr, item) in Adopt(prefab, host))
                {
                    var mats = smr.sharedMaterials;
                    for (int i = 0; i < mats.Length; i++)
                    {
                        mats[i] = new Material(mats[i]);
                        mats[i].renderQueue = 4001;  // after the camera foreground (Overlay)
                        _owned.Add(mats[i]);
                    }
                    smr.sharedMaterials = mats;
                    smr.shadowCastingMode = UnityEngine.Rendering.ShadowCastingMode.Off;
                    _acc[g].Add((smr, AccessoryGroup(item)));
                    smr.gameObject.SetActive(false);
                }
            }
            foreach (var g in new[] { "m", "f" })
            {
                _dress[g] = new Dressing(items[g]);
                var host = HostOf(g);
                if (host == null) continue;
                var occ = new GameObject(host.name + " occluder body").AddComponent<SkinnedMeshRenderer>();
                occ.transform.SetParent(host.transform, false);
                occ.shadowCastingMode = UnityEngine.Rendering.ShadowCastingMode.Off;
                occ.updateWhenOffscreen = true;
                occ.sharedMaterial = _occluderMat;
                _occluder[g] = occ;
            }
            var start = Looks.Find(l => l.name == startLook) ?? (Looks.Count > 0 ? Looks[0] : null);
            if (start != null) { SetGenderInternal(start.gender); WearLook(start); }
        }

        GameObject HostOf(string g) => g == "m" ? maleHost : femaleHost;

        static void DestroyNow(Object o)
        {
            if (Application.isPlaying) Destroy(o is Component c ? c.gameObject : o);
            else DestroyImmediate(o is Component c2 ? c2.gameObject : o);
        }

        /// <summary>Instantiate a file, move its skinned meshes onto <paramref name="host"/>'s
        /// skeleton (bones by name), drop the rest. Returns (renderer, item name after the dot).</summary>
        List<(SkinnedMeshRenderer, string)> Adopt(GameObject prefab, GameObject host)
        {
            var bones = new Dictionary<string, Transform>();
            foreach (var t in host.GetComponentsInChildren<Transform>(true)) bones[t.name] = t;
            var inst = Instantiate(prefab);
            var r = new List<(SkinnedMeshRenderer, string)>();
            foreach (var smr in inst.GetComponentsInChildren<SkinnedMeshRenderer>(true))
            {
                if (!Rebind(smr, bones)) { Debug.LogError($"[DressingRoom] {smr.name}: bones missing on {host.name}"); continue; }
                var tr = smr.transform;
                var lp = tr.localPosition; var lr = tr.localRotation; var ls = tr.localScale;
                tr.SetParent(host.transform, false);
                tr.localPosition = lp; tr.localRotation = lr; tr.localScale = ls;
                smr.updateWhenOffscreen = true;
                int dot = smr.name.IndexOf('.');
                r.Add((smr, dot >= 0 ? smr.name.Substring(dot + 1) : smr.name));
            }
            DestroyNow(inst);
            return r;
        }

        /// <summary>Point a renderer's bones (and root bone) at same-named transforms.</summary>
        public static bool Rebind(SkinnedMeshRenderer smr, Dictionary<string, Transform> bones)
        {
            var src = smr.bones;
            var dst = new Transform[src.Length];
            for (int i = 0; i < src.Length; i++)
                if (src[i] == null || !bones.TryGetValue(src[i].name, out dst[i])) return false;
            smr.bones = dst;
            if (smr.rootBone != null && bones.TryGetValue(smr.rootBone.name, out var root)) smr.rootBone = root;
            return true;
        }

        static string AccessoryGroup(string item)
        {
            var s = item.ToLowerInvariant();
            if (s.Contains("glasses")) return "glasses";
            if (s.Contains("cap") || s.Contains("hat") || s.Contains("fedora")) return "hat";
            if (s.Contains("glove")) return "gloves";
            return "jewelry";  // necklaces, watch, bracelet, ring, earrings
        }

        static void SetMaterial(Renderer r, Material m)
        {
            var mats = new Material[r.sharedMaterials.Length];
            for (int i = 0; i < mats.Length; i++) mats[i] = m;
            r.sharedMaterials = mats;
            r.shadowCastingMode = UnityEngine.Rendering.ShadowCastingMode.Off;
        }

        static Dictionary<string, string> ParseTests(string json)
        {
            var d = new Dictionary<string, string>();
            if (string.IsNullOrEmpty(json)) return d;
            var rx = new System.Text.RegularExpressions.Regex("\"name\":\\s*\"([^\"]+)\"[^{}]*?\"test\":\\s*\"([^\"]*)\"");
            foreach (System.Text.RegularExpressions.Match m in rx.Matches(json)) d[m.Groups[1].Value] = m.Groups[2].Value;
            return d;
        }

        // ------------------------------------------------------------------ occluder mesh

        /// <summary>Key of a triangle by its bind-pose centroid (0.5 mm grid): the same triangle in
        /// different files of one gender gets the same key.</summary>
        public static long TriangleKey(Vector3 a, Vector3 b, Vector3 c)
        {
            var m = (a + b + c) * (1f / 3f) * 2000f;
            long x = (long)Mathf.Round(m.x) & 0x1FFFFF, y = (long)Mathf.Round(m.y) & 0x1FFFFF, z = (long)Mathf.Round(m.z) & 0x1FFFFF;
            return (x << 42) | (y << 21) | z;
        }

        public static HashSet<long> TriangleKeys(Mesh m)
        {
            var v = m.vertices;
            var t = m.triangles;
            var s = new HashSet<long>();
            for (int i = 0; i + 2 < t.Length; i += 3) s.Add(TriangleKey(v[t[i]], v[t[i + 1]], v[t[i + 2]]));
            return s;
        }

        /// <summary>
        /// Copy of <paramref name="body"/> keeping the triangles whose key is in every set of
        /// <paramref name="keep"/> and that are not entirely on hand bones (names containing "Hand").
        /// </summary>
        public static Mesh OccluderMesh(Mesh body, IList<string> boneNames, IList<HashSet<long>> keep)
        {
            var v = body.vertices;
            var bw = body.boneWeights;
            var hand = new bool[boneNames.Count];
            for (int i = 0; i < hand.Length; i++) hand[i] = boneNames[i].Contains("Hand");
            var m = Object.Instantiate(body);
            m.name = body.name + " (occluder)";
            for (int sub = 0; sub < body.subMeshCount; sub++)
            {
                var t = body.GetTriangles(sub);
                var kept = new List<int>(t.Length);
                for (int i = 0; i + 2 < t.Length; i += 3)
                {
                    int a = t[i], b = t[i + 1], c = t[i + 2];
                    if (bw.Length == v.Length && hand[bw[a].boneIndex0] && hand[bw[b].boneIndex0] && hand[bw[c].boneIndex0]) continue;
                    long k = TriangleKey(v[a], v[b], v[c]);
                    bool ok = true;
                    foreach (var s in keep) if (!s.Contains(k)) { ok = false; break; }
                    if (!ok) continue;
                    kept.Add(a); kept.Add(b); kept.Add(c);
                }
                m.SetTriangles(kept, sub);
            }
            return m;
        }

        // ------------------------------------------------------------------ dressing

        public void WearLook(Look look)
        {
            if (look.gender != Gender) SetGenderInternal(look.gender);
            _dress[Gender].WearOnly(look.items);
            CurrentLook = look;
            _lastLook[Gender] = look;
            Apply();
        }

        public void CycleLook(int step)
        {
            var mine = Looks.FindAll(l => l.gender == Gender);
            if (mine.Count == 0) return;
            int i = CurrentLook != null ? mine.IndexOf(CurrentLook) : -1;
            WearLook(mine[((i + step) % mine.Count + mine.Count) % mine.Count]);
        }

        /// <summary>Next top (tops, then one-piece outfits) / bottom / shoes of the current gender.</summary>
        public void CyclePart(string part, int step = 1)
        {
            if (_dress[Gender].Cycle(part, step) != null) Apply();
        }

        public void CycleAccessories(int step = 1)
        {
            AccessoryMode = ((AccessoryMode + step) % AccessoryModes.Length + AccessoryModes.Length) % AccessoryModes.Length;
            Apply();
        }

        public void ToggleGender()
        {
            var g = Gender == "m" ? "f" : "m";
            if (HostOf(g) == null) return;
            SetGenderInternal(g);
            if (_lastLook.TryGetValue(g, out var l)) WearLook(l);
            else
            {
                var first = Looks.Find(x => x.gender == g);
                if (first != null) WearLook(first); else Apply();
            }
        }

        void SetGenderInternal(string g)
        {
            Gender = g;
            if (maleHost != null) maleHost.SetActive(g == "m");
            if (femaleHost != null) femaleHost.SetActive(g == "f");
        }

        /// <summary>Show the worn pieces and accessories, rebuild the occluder body.</summary>
        public void Apply()
        {
            var d = _dress[Gender];
            var sources = new List<string>();
            foreach (var kv in _piece)
            {
                bool mine = kv.Key.StartsWith(Gender + "/");
                string item = kv.Key.Substring(2);
                bool on = mine && d.IsWorn(item);
                kv.Value.gameObject.SetActive(on);
                if (on && !sources.Contains(_pieceSource[kv.Key])) sources.Add(_pieceSource[kv.Key]);
            }
            if (_acc.TryGetValue(Gender, out var acc))
            {
                string mode = AccessoryModes[AccessoryMode];
                foreach (var (smr, group) in acc)
                    smr.gameObject.SetActive(mode == "all" || group == mode);
            }
            UpdateOccluder(sources);
            Changed?.Invoke();
        }

        void UpdateOccluder(List<string> sources)
        {
            if (!_occluder.TryGetValue(Gender, out var occ)) return;
            sources.Sort(string.CompareOrdinal);
            if (sources.Count == 0 && CurrentLook != null) sources.Add(CurrentLook.name);
            if (sources.Count == 0 || !_source.ContainsKey(sources[0])) { occ.enabled = false; return; }
            var key = Gender + ":" + string.Join("+", sources);
            var body = _source[sources[0]].body;
            if (!_occluderCache.TryGetValue(key, out var mesh))
            {
                var keep = new List<HashSet<long>>();
                foreach (var s in sources) if (_source.TryGetValue(s, out var src)) keep.Add(src.keep);
                var names = new List<string>();
                foreach (var b in body.bones) names.Add(b.name);
                mesh = OccluderMesh(body.sharedMesh, names, keep);
                _occluderCache[key] = mesh;
                _owned.Add(mesh);
            }
            occ.sharedMesh = mesh;
            occ.bones = body.bones;
            occ.rootBone = body.rootBone;
            occ.transform.localPosition = body.transform.localPosition;
            occ.transform.localRotation = body.transform.localRotation;
            occ.transform.localScale = body.transform.localScale;
            occ.enabled = true;
            OccluderTriangles = mesh.triangles.Length / 3;
        }
    }
}
