using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.InputSystem;
using Object = UnityEngine.Object;

namespace ArmMirror
{
    /// <summary>
    /// Fits the active host character to the person (D-26) from the packet's <c>fit</c> (segment
    /// lengths, metres at the CC0 rig's scale, Python <c>bodyfit.SEGMENTS</c>) and <c>girth</c>
    /// (silhouette widths in metres, <c>bodyfit.WIDTHS</c>, 0 = not measured).
    ///
    /// Lengths: a child joint's local position is scaled along its parent bone's axis, and the
    /// parent's bind pose is scaled along the same axis, so the mesh between the joints stretches
    /// with it. Widths: the bind pose is scaled perpendicular to the bone axis, in the bone's own
    /// frame, so it does not propagate to the children. Per bone:
    ///   bindpose' = M * bindpose,  M = G I + (L - G) a a^T   (a = bone axis in bone space).
    /// Every skinned mesh on the host (garments, occluder body, eyes, accessories) gets the same
    /// M, so layering is kept. A width is fitted only where a worn garment covers that band:
    /// G = person width / virtual width, where the virtual width is the frontal width of the worn
    /// meshes in the bind pose (the person's width includes their real clothes, so the virtual
    /// garment ends up covering them).
    /// </summary>
    [DefaultExecutionOrder(40)]  // before AvatarDriver (50) poses the host
    public class BodyFit : MonoBehaviour
    {
        public PoseApplier applier;
        public DressingRoom room;
        public bool fitLengths = true, fitGirth = true;
        public Vector2 lengthRange = new Vector2(0.8f, 1.25f);
        public Vector2 girthRange = new Vector2(0.9f, 1.5f);
        [Tooltip("Upper limit of the sleeve (upper arm, forearm) width ratio. The measured arm width " +
                 "includes the person's own sleeve, and wide MakeHuman sleeves widened further look " +
                 "like wings when the arm is raised; W toggles between this and girthRange.y.")]
        public float armGirthMax = 1.1f;
        /// <summary>Whether the arm limit is in force (W key).</summary>
        public bool limitArms = true;
        [Tooltip("Seconds between re-applications (the estimates are medians and move slowly).")]
        public float interval = 0.5f;
        [Tooltip("Fraction of the way to the new target per application.")]
        [Range(0.05f, 1f)] public float smoothing = 0.5f;

        public static readonly string[] Segments = { "shoulder", "upper_arm", "forearm", "hip", "thigh", "shin", "torso" };
        public static readonly string[] Widths = { "chest", "waist", "hips", "upper_arm", "forearm", "thigh", "calf" };

        readonly Dictionary<GameObject, HostFit> _fits = new Dictionary<GameObject, HostFit>();
        float _next;

        public HostFit Current => room != null && room.Host != null && _fits.TryGetValue(room.Host, out var f) ? f : null;

        void Start()
        {
            if (room == null) return;
            room.Changed += OnChanged;
            // record both hosts now, at rest (DressingRoom built them in Awake; nothing posed yet)
            foreach (var h in new[] { room.maleHost, room.femaleHost })
                if (h != null && !_fits.ContainsKey(h)) _fits[h] = new HostFit(h.GetComponent<Animator>());
        }

        void OnDestroy()
        {
            if (room != null) room.Changed -= OnChanged;
            foreach (var f in _fits.Values) f.Dispose();
        }

        void OnChanged()
        {
            var f = Get();
            if (f != null) { f.WornChanged(); f.Apply(); }
        }

        HostFit Get()
        {
            if (room == null || room.Host == null) return null;
            if (!_fits.TryGetValue(room.Host, out var f))
                _fits[room.Host] = f = new HostFit(room.Host.GetComponent<Animator>());
            return f;
        }

        void LateUpdate()
        {
            var kb = Keyboard.current;
            if (kb != null && kb.wKey.wasPressedThisFrame) { limitArms = !limitArms; _next = 0f; }
            if (applier == null || Time.time < _next) return;
            _next = Time.time + interval;
            var f = Get();
            var p = applier.LastPacket;
            if (f == null || p == null || !p.person) return;
            f.lengthRange = lengthRange; f.girthRange = girthRange;
            f.armGirthMax = limitArms ? armGirthMax : girthRange.y;
            f.SetTargets(fitLengths ? p.fit : null, fitGirth ? p.girth : null, smoothing);
            f.Apply();
        }

        /// <summary>Fit state of one host. Pure enough to drive from EditMode tests.</summary>
        public class HostFit : IDisposable
        {
            public Vector2 lengthRange = new Vector2(0.8f, 1.25f), girthRange = new Vector2(0.9f, 1.5f);
            public float armGirthMax = 1.5f;
            public readonly Animator anim;
            public readonly Dictionary<string, float> HostLengths = new Dictionary<string, float>();
            public readonly Dictionary<Transform, float> L = new Dictionary<Transform, float>();
            public readonly Dictionary<Transform, float> G = new Dictionary<Transform, float>();
            public Dictionary<string, float> VirtualWidths { get; private set; } = new Dictionary<string, float>();
            public HashSet<string> Covered { get; private set; } = new HashSet<string>();

            readonly Transform _root;
            readonly Dictionary<Transform, Vector3> _axis = new Dictionary<Transform, Vector3>();  // bone space
            readonly Dictionary<Transform, Vector3> _restLocal = new Dictionary<Transform, Vector3>();
            readonly Dictionary<Transform, Vector3> _hipDelta = new Dictionary<Transform, Vector3>();
            readonly Dictionary<Transform, Vector2> _shoulderRest = new Dictionary<Transform, Vector2>();  // clavicle x, arm x
            readonly Dictionary<Mesh, Matrix4x4[]> _bind = new Dictionary<Mesh, Matrix4x4[]>();  // originals
            readonly Dictionary<Mesh, Mesh> _copy = new Dictionary<Mesh, Mesh>();  // asset mesh -> own copy
            readonly Dictionary<Mesh, Mesh> _source = new Dictionary<Mesh, Mesh>();  // copy -> asset mesh
            float _lenShoulder = 1f, _lenHip = 1f;
            float _torsoGain = 1f;  // d(torso length) / d(spine L), relative: not all of the torso scales
            bool _dirtyWidths = true;

            Transform B(HumanBodyBones b) => anim.GetBoneTransform(b);

            /// <summary>Record the host's rest (call while it is at rest: lengths, joint offsets).</summary>
            public HostFit(Animator animator)
            {
                anim = animator;
                _root = anim.transform;
                foreach (HumanBodyBones hb in Enum.GetValues(typeof(HumanBodyBones)))
                {
                    if (hb == HumanBodyBones.LastBone) continue;
                    var t = B(hb);
                    if (t != null && !_restLocal.ContainsKey(t)) _restLocal[t] = t.localPosition;
                }
                foreach (var (bone, child) in AxisPairs())
                {
                    var a = child.localPosition;
                    if (a.sqrMagnitude > 1e-12f) _axis[bone] = a.normalized;
                }
                Measure(HostLengths, Rootlocal);
                // the hips->thigh and clavicle->arm offsets are not on the spine chain: measure how
                // much of the torso length a spine L actually moves, to hit the target exactly
                var spine = new[] { B(HumanBodyBones.Spine), B(HumanBodyBones.Chest), B(HumanBodyBones.UpperChest) };
                foreach (var t in spine) if (t != null) L[t] = 1.1f;
                Apply(bindposes: false);
                var probe = new Dictionary<string, float>();
                Measure(probe, Rootlocal);
                L.Clear();
                Apply(bindposes: false);
                _torsoGain = Mathf.Max((probe["torso"] / HostLengths["torso"] - 1f) / 0.1f, 0.1f);
                foreach (var (clav, arm) in new[] { (HumanBodyBones.LeftShoulder, HumanBodyBones.LeftUpperArm), (HumanBodyBones.RightShoulder, HumanBodyBones.RightUpperArm) })
                    if (B(clav) != null && B(arm) != null) _shoulderRest[B(clav)] = new Vector2(Rootlocal(B(clav)).x, Rootlocal(B(arm)).x);
                var hips = B(HumanBodyBones.Hips);
                var right = _root.right;
                foreach (var leg in new[] { B(HumanBodyBones.LeftUpperLeg), B(HumanBodyBones.RightUpperLeg) })
                {
                    var off = leg.position - hips.position;
                    _hipDelta[leg] = hips.InverseTransformVector(right * Vector3.Dot(off, right));
                }
            }

            /// <summary>Joint position in the host root frame, metres (host scale included).</summary>
            Vector3 Rootlocal(Transform t) =>
                Quaternion.Inverse(_root.rotation) * (t.position - _root.position);

            IEnumerable<(Transform, Transform)> AxisPairs()
            {
                foreach (var (a, b) in new[] {
                    (HumanBodyBones.Hips, HumanBodyBones.Spine), (HumanBodyBones.Spine, HumanBodyBones.Chest),
                    (HumanBodyBones.Chest, HumanBodyBones.UpperChest), (HumanBodyBones.UpperChest, HumanBodyBones.Neck),
                    (HumanBodyBones.LeftShoulder, HumanBodyBones.LeftUpperArm), (HumanBodyBones.RightShoulder, HumanBodyBones.RightUpperArm),
                    (HumanBodyBones.LeftUpperArm, HumanBodyBones.LeftLowerArm), (HumanBodyBones.RightUpperArm, HumanBodyBones.RightLowerArm),
                    (HumanBodyBones.LeftLowerArm, HumanBodyBones.LeftHand), (HumanBodyBones.RightLowerArm, HumanBodyBones.RightHand),
                    (HumanBodyBones.LeftUpperLeg, HumanBodyBones.LeftLowerLeg), (HumanBodyBones.RightUpperLeg, HumanBodyBones.RightLowerLeg),
                    (HumanBodyBones.LeftLowerLeg, HumanBodyBones.LeftFoot), (HumanBodyBones.RightLowerLeg, HumanBodyBones.RightFoot) })
                {
                    var ta = B(a); var tb = B(b);
                    if (ta != null && tb != null && tb.parent == ta) yield return (ta, tb);
                }
            }

            /// <summary>Segment lengths (Python <c>bodyfit.segment_lengths</c> on the joints).</summary>
            public void Measure(Dictionary<string, float> into, Func<Transform, Vector3> pos)
            {
                Vector3 P(HumanBodyBones b) => pos(B(b));
                float D(HumanBodyBones a, HumanBodyBones b) => Vector3.Distance(P(a), P(b));
                into["shoulder"] = 0.5f * Mathf.Abs(P(HumanBodyBones.LeftUpperArm).x - P(HumanBodyBones.RightUpperArm).x);
                into["hip"] = 0.5f * Mathf.Abs(P(HumanBodyBones.LeftUpperLeg).x - P(HumanBodyBones.RightUpperLeg).x);
                into["upper_arm"] = 0.5f * (D(HumanBodyBones.LeftUpperArm, HumanBodyBones.LeftLowerArm) + D(HumanBodyBones.RightUpperArm, HumanBodyBones.RightLowerArm));
                into["forearm"] = 0.5f * (D(HumanBodyBones.LeftLowerArm, HumanBodyBones.LeftHand) + D(HumanBodyBones.RightLowerArm, HumanBodyBones.RightHand));
                into["thigh"] = 0.5f * (D(HumanBodyBones.LeftUpperLeg, HumanBodyBones.LeftLowerLeg) + D(HumanBodyBones.RightUpperLeg, HumanBodyBones.RightLowerLeg));
                into["shin"] = 0.5f * (D(HumanBodyBones.LeftLowerLeg, HumanBodyBones.LeftFoot) + D(HumanBodyBones.RightLowerLeg, HumanBodyBones.RightFoot));
                into["torso"] = Vector3.Distance(0.5f * (P(HumanBodyBones.LeftUpperArm) + P(HumanBodyBones.RightUpperArm)),
                                                 0.5f * (P(HumanBodyBones.LeftUpperLeg) + P(HumanBodyBones.RightUpperLeg)));
            }

            public void WornChanged() => _dirtyWidths = true;

            /// <summary>Move L / G toward the packet's targets (null or empty = keep 1).</summary>
            public void SetTargets(float[] fit, float[] girth, float smoothing = 1f)
            {
                var len = new Dictionary<string, float>();
                if (fit != null && fit.Length == Segments.Length)
                    for (int i = 0; i < fit.Length; i++)
                        len[Segments[i]] = Mathf.Clamp(fit[i] / Mathf.Max(HostLengths[Segments[i]], 1e-6f), lengthRange.x, lengthRange.y);
                float R(string s) => len.TryGetValue(s, out var v) ? v : 1f;
                void SetL(HumanBodyBones b, float v) { var t = B(b); if (t != null) L[t] = Mathf.Lerp(L.TryGetValue(t, out var o) ? o : 1f, v, smoothing); }
                SetL(HumanBodyBones.LeftUpperArm, R("upper_arm")); SetL(HumanBodyBones.RightUpperArm, R("upper_arm"));
                SetL(HumanBodyBones.LeftLowerArm, R("forearm")); SetL(HumanBodyBones.RightLowerArm, R("forearm"));
                SetL(HumanBodyBones.LeftUpperLeg, R("thigh")); SetL(HumanBodyBones.RightUpperLeg, R("thigh"));
                SetL(HumanBodyBones.LeftLowerLeg, R("shin")); SetL(HumanBodyBones.RightLowerLeg, R("shin"));
                float torso = 1f + (R("torso") - 1f) / _torsoGain;
                foreach (var b in new[] { HumanBodyBones.Spine, HumanBodyBones.Chest, HumanBodyBones.UpperChest }) SetL(b, torso);
                _lenShoulder = Mathf.Lerp(_lenShoulder, R("shoulder"), smoothing);
                _lenHip = Mathf.Lerp(_lenHip, R("hip"), smoothing);

                var wid = new Dictionary<string, float>();
                if (girth != null && girth.Length == Widths.Length)
                    for (int i = 0; i < girth.Length; i++) if (girth[i] > 0f) wid[Widths[i]] = girth[i];
                if (_dirtyWidths) { MeasureVirtual(); _dirtyWidths = false; }
                float W(string s) => wid.TryGetValue(s, out var v) && Covered.Contains(s) && VirtualWidths.TryGetValue(s, out var vw) && vw > 1e-4f
                    ? Mathf.Clamp(v / vw, girthRange.x, girthRange.y) : 1f;
                void SetG(HumanBodyBones b, float v) { var t = B(b); if (t != null) G[t] = Mathf.Lerp(G.TryGetValue(t, out var o) ? o : 1f, v, smoothing); }
                SetG(HumanBodyBones.Hips, W("hips"));
                SetG(HumanBodyBones.Spine, W("waist"));
                SetG(HumanBodyBones.Chest, 0.5f * (W("waist") + W("chest")));
                SetG(HumanBodyBones.UpperChest, W("chest"));
                float A(string s) => Mathf.Min(W(s), Mathf.Max(armGirthMax, girthRange.x));
                SetG(HumanBodyBones.LeftUpperArm, A("upper_arm")); SetG(HumanBodyBones.RightUpperArm, A("upper_arm"));
                SetG(HumanBodyBones.LeftLowerArm, A("forearm")); SetG(HumanBodyBones.RightLowerArm, A("forearm"));
                SetG(HumanBodyBones.LeftUpperLeg, W("thigh")); SetG(HumanBodyBones.RightUpperLeg, W("thigh"));
                SetG(HumanBodyBones.LeftLowerLeg, W("calf")); SetG(HumanBodyBones.RightLowerLeg, W("calf"));
            }

            /// <summary>Joint offsets and bind poses from the current L / G.</summary>
            public void Apply(bool bindposes = true)
            {
                foreach (var kv in _restLocal) kv.Key.localPosition = kv.Value;
                foreach (var (bone, child) in AxisPairs())
                {
                    if (!_axis.TryGetValue(bone, out var a)) continue;
                    float l = L.TryGetValue(bone, out var v) ? v : 1f;
                    if (_shoulderRest.ContainsKey(bone)) l = ShoulderFactor(bone);
                    foreach (Transform c in bone)  // every child, along the bone axis only
                        if (_restLocal.TryGetValue(c, out var rl)) c.localPosition = rl + (l - 1f) * Vector3.Dot(rl, a) * a;
                    L[bone] = l;
                }
                foreach (var kv in _hipDelta) kv.Key.localPosition = _restLocal[kv.Key] + (_lenHip - 1f) * kv.Value;
                if (bindposes) foreach (var smr in anim.GetComponentsInChildren<SkinnedMeshRenderer>(false)) ApplyTo(smr);
            }

            /// <summary>Clavicle length factor that puts the upper-arm joint at the target half width.</summary>
            float ShoulderFactor(Transform clav)
            {
                float cx = _shoulderRest[clav].x, ax = _shoulderRest[clav].y;  // recorded at rest
                float target = Mathf.Abs(ax) * _lenShoulder;
                float dx = ax - cx;
                if (Mathf.Abs(dx) < 1e-4f) return 1f;
                return Mathf.Clamp((Mathf.Sign(ax) * target - cx) / dx, 0.5f, 2f);
            }

            Matrix4x4 M(Transform bone)
            {
                float l = L.TryGetValue(bone, out var lv) ? lv : 1f;
                float g = G.TryGetValue(bone, out var gv) ? gv : 1f;
                if (!_axis.TryGetValue(bone, out var a) || (Mathf.Approximately(l, 1f) && Mathf.Approximately(g, 1f))) return Matrix4x4.identity;
                var m = Matrix4x4.identity;
                for (int r = 0; r < 3; r++)
                    for (int c = 0; c < 3; c++)
                        m[r, c] = (r == c ? g : 0f) + (l - g) * a[r] * a[c];
                return m;
            }

            /// <summary>The renderer's original bind poses (first seen), and its own mesh copy.</summary>
            Matrix4x4[] Original(SkinnedMeshRenderer smr, bool makeCopy)
            {
                var mesh = smr.sharedMesh;
                if (mesh == null) return null;
                if (_source.TryGetValue(mesh, out var src)) return _bind[src];
                if (!_bind.ContainsKey(mesh)) _bind[mesh] = mesh.bindposes;
                if (makeCopy)
                {
                    if (!_copy.TryGetValue(mesh, out var copy))
                    {
                        copy = Object.Instantiate(mesh);
                        copy.name = mesh.name + " (fit)";
                        _copy[mesh] = copy; _source[copy] = mesh;
                    }
                    smr.sharedMesh = copy;
                }
                return _bind[mesh];
            }

            void ApplyTo(SkinnedMeshRenderer smr)
            {
                var orig = Original(smr, true);
                if (orig == null) return;
                var bones = smr.bones;
                var bp = new Matrix4x4[orig.Length];
                for (int i = 0; i < orig.Length; i++)
                    bp[i] = i < bones.Length && bones[i] != null ? M(bones[i]) * orig[i] : orig[i];
                smr.sharedMesh.bindposes = bp;
            }

            /// <summary>Frontal widths of the worn meshes in the bind pose (Python
            /// <c>bodyfit.silhouette_widths</c> on the virtual body), with the original bind
            /// poses (<paramref name="current"/> = false) or the fitted ones.</summary>
            public Dictionary<string, float> MeasureVirtual(bool current = false)
            {
                var toRoot = Matrix4x4.TRS(_root.position, _root.rotation, Vector3.one).inverse;
                var joint = new Dictionary<Transform, Vector3>();
                var pts = new List<(Vector3 p, Transform bone, bool garment)>();
                foreach (var smr in anim.GetComponentsInChildren<SkinnedMeshRenderer>(false))
                {
                    if (smr.name.StartsWith("ACC_") || smr.name.EndsWith("low-poly") || smr.sharedMesh == null) continue;
                    var bind = current ? smr.sharedMesh.bindposes : Original(smr, false);
                    var bones = smr.bones;
                    var m = toRoot * smr.transform.localToWorldMatrix;
                    // vertex in the bind pose, root frame: bone^-1 of the (possibly fitted) bind pose
                    // maps through the ORIGINAL bind of that bone, so a fitted M shows up in the result
                    var orig = Original(smr, false);
                    for (int i = 0; i < bones.Length && i < bind.Length; i++)
                        if (bones[i] != null && !joint.ContainsKey(bones[i]))
                            joint[bones[i]] = m.MultiplyPoint3x4(orig[i].inverse.MultiplyPoint3x4(Vector3.zero));
                    bool garment = !smr.name.EndsWith("occluder body");
                    var mesh = smr.sharedMesh;
                    var v = mesh.vertices;
                    var w = mesh.boneWeights;
                    if (w.Length != v.Length) continue;
                    for (int k = 0; k < v.Length; k++)
                    {
                        int bi = w[k].boneIndex0;
                        if (bi >= bones.Length || bones[bi] == null) continue;
                        var vb = current ? orig[bi].inverse.MultiplyPoint3x4(bind[bi].MultiplyPoint3x4(v[k])) : v[k];
                        pts.Add((m.MultiplyPoint3x4(vb), bones[bi], garment));
                    }
                }
                var widths = new Dictionary<string, float>();
                var covered = new HashSet<string>();
                Vector3 J(HumanBodyBones b) => joint.TryGetValue(B(b), out var p) ? p : Vector3.zero;
                var sh = 0.5f * (J(HumanBodyBones.LeftUpperArm) + J(HumanBodyBones.RightUpperArm));
                var hp = 0.5f * (J(HumanBodyBones.LeftUpperLeg) + J(HumanBodyBones.RightUpperLeg));
                var torsoBones = new HashSet<Transform> { B(HumanBodyBones.Hips), B(HumanBodyBones.Spine), B(HumanBodyBones.Chest), B(HumanBodyBones.UpperChest) };
                var hipBones = new HashSet<Transform>(torsoBones) { B(HumanBodyBones.LeftUpperLeg), B(HumanBodyBones.RightUpperLeg) };
                const float band = 0.02f;
                foreach (var (name, f) in new[] { ("chest", 0.3f), ("waist", 0.65f), ("hips", 1.0f) })
                {
                    var c = sh + f * (hp - sh);
                    var axis = (hp - sh).normalized;
                    var set = name == "hips" ? hipBones : torsoBones;
                    float lo = float.MaxValue, hi = float.MinValue; bool g = false;
                    foreach (var (p, bone, garment) in pts)
                    {
                        if (!set.Contains(bone) || Mathf.Abs(Vector3.Dot(p - c, axis)) > band) continue;
                        lo = Mathf.Min(lo, p.x); hi = Mathf.Max(hi, p.x); g |= garment;
                    }
                    if (hi > lo) { widths[name] = hi - lo; if (g) covered.Add(name); }
                }
                foreach (var (name, l, r) in new[] {
                    ("upper_arm", (HumanBodyBones.LeftUpperArm, HumanBodyBones.LeftLowerArm), (HumanBodyBones.RightUpperArm, HumanBodyBones.RightLowerArm)),
                    ("forearm", (HumanBodyBones.LeftLowerArm, HumanBodyBones.LeftHand), (HumanBodyBones.RightLowerArm, HumanBodyBones.RightHand)),
                    ("thigh", (HumanBodyBones.LeftUpperLeg, HumanBodyBones.LeftLowerLeg), (HumanBodyBones.RightUpperLeg, HumanBodyBones.RightLowerLeg)),
                    ("calf", (HumanBodyBones.LeftLowerLeg, HumanBodyBones.LeftFoot), (HumanBodyBones.RightLowerLeg, HumanBodyBones.RightFoot)) })
                {
                    var vals = new List<float>(); bool g = false;
                    foreach (var (a, b) in new[] { l, r })
                    {
                        var pa = J(a); var pb = J(b);
                        var axis = (pb - pa).normalized;
                        var mid = 0.5f * (pa + pb);
                        var n = new Vector3(-axis.y, axis.x, 0f).normalized;  // frontal plane (root XY)
                        var bone = B(a);
                        float lo = float.MaxValue, hi = float.MinValue; bool gg = false;
                        foreach (var (p, pbone, garment) in pts)
                        {
                            if (pbone != bone || Mathf.Abs(Vector3.Dot(p - mid, axis)) > band) continue;
                            float d = Vector3.Dot(p - mid, n);
                            lo = Mathf.Min(lo, d); hi = Mathf.Max(hi, d); gg |= garment;
                        }
                        if (hi > lo) { vals.Add(hi - lo); g |= gg; }
                    }
                    if (vals.Count > 0) { float s = 0f; foreach (var x in vals) s += x; widths[name] = s / vals.Count; if (g) covered.Add(name); }
                }
                if (!current) { VirtualWidths = widths; Covered = covered; }
                return widths;
            }

            public void Dispose()
            {
                foreach (var kv in _copy)
                    if (kv.Value != null) { if (Application.isPlaying) Object.Destroy(kv.Value); else Object.DestroyImmediate(kv.Value); }
            }
        }
    }
}
