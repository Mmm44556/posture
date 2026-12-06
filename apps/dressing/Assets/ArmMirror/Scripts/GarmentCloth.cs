using System.Collections.Generic;
using System.Diagnostics;
using Unity.Burst;
using Unity.Collections;
using Unity.Jobs;
using Unity.Mathematics;
using UnityEngine;
using Debug = UnityEngine.Debug;

namespace ArmMirror
{
    /// <summary>
    /// PBD cloth on a skinned garment (port of Python T-70, D-16). Each LateUpdate the garment's
    /// skinned positions (BakeMesh) are the target; <see cref="ClothSolver"/> moves the particles
    /// and a plain MeshRenderer draws the result (the SkinnedMeshRenderer keeps skinning but is
    /// not drawn). Particles are the garment vertices welded by position, so UV seams cannot
    /// tear. Normals stay the skinned ones, as in Python.
    ///
    /// Sim weights (0 pinned .. 0.6 free): garments without authored <c>_SIM_WEIGHT</c> (the
    /// MakeHuman suit) get them from the mesh's open edges: hems, cuffs and sleeve ends are free,
    /// falling linearly to pinned over <see cref="freeRings"/> edge rings; the highest opening
    /// (neck) stays pinned. Body collision is optional (<see cref="body"/>): only for a body that
    /// is complete under the garment (MakeHuman removes the skin under clothes).
    /// </summary>
    [DefaultExecutionOrder(160)]  // after AvatarDriver (50) and ArmWaveTest (150)
    public class GarmentCloth : MonoBehaviour
    {
        [Tooltip("Garment to simulate.")]
        public SkinnedMeshRenderer garment;
        [Tooltip("Optional collision body; must cover the garment area.")]
        public SkinnedMeshRenderer body;
        [Tooltip("Gravity is along -up of this transform (the character root).")]
        public Transform up;
        public ClothParams parameters = ClothParams.Default;
        [Tooltip("Edge rings from an opening over which the weight falls from max to 0.")]
        [Range(1, 12)] public int freeRings = 4;
        [Range(0f, 0.6f)] public float maxWeight = 0.6f;
        [Tooltip("Body binding: farther than this (m) from the body = no collision.")]
        public float maxBindDistance = 0.03f;
        public bool simulate = true;

        public ClothSolver Solver => _sim;
        /// <summary>Weight per welded particle.</summary>
        public float[] Weights { get; private set; }
        /// <summary>Welded particle index per garment vertex.</summary>
        public int[] Weld { get; private set; }
        public float LastStepMs { get; private set; }
        public MeshRenderer Output => _outRenderer;
        public Mesh OutputMesh => _outMesh;
        /// <summary>Skinned target per welded particle from the last Tick.</summary>
        public IReadOnlyList<Vector3> Target => _target;

        ClothSolver _sim;
        Mesh _baked, _bodyBaked, _outMesh;
        MeshRenderer _outRenderer;
        readonly List<Vector3> _verts = new List<Vector3>(), _normals = new List<Vector3>();
        readonly List<Vector3> _target = new List<Vector3>(), _particles = new List<Vector3>();
        readonly List<Vector3> _bodyVerts = new List<Vector3>(), _out = new List<Vector3>();
        int[] _rep;  // a garment vertex for each welded particle
        readonly Stopwatch _sw = new Stopwatch();

        void Awake() => Init();

        public void Init()
        {
            if (_sim != null || garment == null) return;
            if (up == null) up = garment.transform.root;
            var mesh = garment.sharedMesh;
            var rest = mesh.vertices;
            Weld = WeldByPosition(rest, out int n, out _rep);
            var restP = new List<Vector3>(n);
            for (int p = 0; p < n; p++) restP.Add(rest[_rep[p]]);
            var tris = mesh.triangles;
            var wt = new int[tris.Length];
            for (int i = 0; i < tris.Length; i++) wt[i] = Weld[tris[i]];
            Weights = OpeningWeights(wt, restP, LocalUp(), freeRings, maxWeight);
            float[] dMin = null;
            int[] face = null;
            if (body != null) face = BindToBody(restP, out dMin);
            _sim = new ClothSolver(restP, wt, Weights, dMin, parameters);
            if (face != null) _sim.SetCollider(body.sharedMesh.triangles, face, 1f);

            _baked = new Mesh { name = garment.name + " (baked)" };
            _bodyBaked = new Mesh { name = "body (baked)" };
            _outMesh = Instantiate(mesh);
            _outMesh.name = mesh.name + " (cloth)";
            _outMesh.MarkDynamic();
            var go = new GameObject(garment.name + " (cloth)");
            go.transform.SetParent(garment.transform, false);
            go.AddComponent<MeshFilter>().sharedMesh = _outMesh;
            _outRenderer = go.AddComponent<MeshRenderer>();
            _outRenderer.sharedMaterials = garment.sharedMaterials;
            _outRenderer.shadowCastingMode = garment.shadowCastingMode;
            garment.forceRenderingOff = true;
            garment.updateWhenOffscreen = true;  // BakeMesh needs current bones
            int free = 0;
            foreach (var w in Weights) if (w > 0f) free++;
            Debug.Log($"[GarmentCloth] {garment.name}: {n} particles ({mesh.vertexCount} verts), " +
                      $"{free} free, {_sim.ColorCount} colours" + (face != null ? ", collision on" : ""));
        }

        void OnDestroy() => Release();

        /// <summary>Free the solver and meshes (OnDestroy; call it yourself in edit mode).</summary>
        public void Release()
        {
            _sim?.Dispose();
            _sim = null;
            foreach (var m in new Object[] { _baked, _bodyBaked, _outMesh })
                if (m != null)
                {
                    if (Application.isPlaying) Destroy(m);
                    else DestroyImmediate(m);
                }
            if (garment != null) garment.forceRenderingOff = false;
        }

        Vector3 LocalUp() => up != null ? garment.transform.InverseTransformDirection(up.up) : Vector3.up;

        void LateUpdate() => Tick(Mathf.Clamp(Time.deltaTime, 1f / 120f, 1f / 15f));

        /// <summary>Bake the skinned target, step the cloth by <paramref name="frameDt"/>, update the mesh.</summary>
        public void Tick(float frameDt)
        {
            if (_sim == null) return;
            _sw.Restart();
            garment.BakeMesh(_baked, true);
            _baked.GetVertices(_verts);
            _baked.GetNormals(_normals);
            _target.Clear();
            for (int p = 0; p < _rep.Length; p++) _target.Add(_verts[_rep[p]]);
            if (!simulate) { _sim.Reset(_target); }
            else
            {
                List<Vector3> bodyVerts = null;
                if (body != null)
                {
                    body.BakeMesh(_bodyBaked, true);
                    _bodyBaked.GetVertices(_bodyVerts);
                    var m = garment.transform.worldToLocalMatrix * body.transform.localToWorldMatrix;
                    for (int i = 0; i < _bodyVerts.Count; i++) _bodyVerts[i] = m.MultiplyPoint3x4(_bodyVerts[i]);
                    bodyVerts = _bodyVerts;
                }
                _sim.Gravity = -9.81f * LocalUp().normalized;
                _sim.Params = parameters;
                _sim.Step(_target, frameDt, bodyVerts);
            }
            _sim.CopyPositions(_particles);
            _out.Clear();
            for (int i = 0; i < Weld.Length; i++) _out.Add(_particles[Weld[i]]);
            _outMesh.SetVertices(_out);
            _outMesh.SetNormals(_normals);
            _outMesh.RecalculateBounds();
            LastStepMs = (float)_sw.Elapsed.TotalMilliseconds;
        }

        // ------------------------------------------------------------------ init helpers

        /// <summary>Particle index per vertex, merging vertices at the same position (0.01 mm).</summary>
        public static int[] WeldByPosition(IList<Vector3> v, out int count, out int[] representative)
        {
            var key = new Dictionary<Vector3Int, int>();
            var weld = new int[v.Count];
            var rep = new List<int>();
            for (int i = 0; i < v.Count; i++)
            {
                var k = new Vector3Int(Mathf.RoundToInt(v[i].x * 1e5f), Mathf.RoundToInt(v[i].y * 1e5f),
                                       Mathf.RoundToInt(v[i].z * 1e5f));
                if (!key.TryGetValue(k, out int id)) { id = rep.Count; key[k] = id; rep.Add(i); }
                weld[i] = id;
            }
            count = rep.Count;
            representative = rep.ToArray();
            return weld;
        }

        /// <summary>
        /// Weights from open edges: boundary loops are found (edges used by one triangle), the
        /// loop highest along <paramref name="up"/> is dropped (neck), and every particle gets
        /// maxW * (1 - rings_from_an_opening / rings), clamped at 0.
        /// </summary>
        public static float[] OpeningWeights(int[] tris, IList<Vector3> pos, Vector3 up, int rings, float maxW)
        {
            int n = pos.Count;
            var edgeUse = new Dictionary<long, int>();
            var nbr = new List<int>[n];
            for (int i = 0; i < n; i++) nbr[i] = new List<int>();
            for (int f = 0; f + 2 < tris.Length; f += 3)
                for (int e = 0; e < 3; e++)
                {
                    int a = tris[f + e], b = tris[f + (e + 1) % 3];
                    if (a > b) (a, b) = (b, a);
                    long k = ((long)a << 32) | (uint)b;
                    edgeUse.TryGetValue(k, out int c);
                    if (c == 0) { nbr[a].Add(b); nbr[b].Add(a); }
                    edgeUse[k] = c + 1;
                }
            var bnbr = new Dictionary<int, List<int>>();
            foreach (var kv in edgeUse)
            {
                if (kv.Value != 1) continue;
                int a = (int)(kv.Key >> 32), b = (int)(kv.Key & 0xffffffff);
                if (!bnbr.ContainsKey(a)) bnbr[a] = new List<int>();
                if (!bnbr.ContainsKey(b)) bnbr[b] = new List<int>();
                bnbr[a].Add(b); bnbr[b].Add(a);
            }
            // boundary loops (connected components of boundary edges)
            var loops = new List<List<int>>();
            var seen = new HashSet<int>();
            foreach (var s in bnbr.Keys)
            {
                if (!seen.Add(s)) continue;
                var loop = new List<int>();
                var st = new Stack<int>();
                st.Push(s);
                while (st.Count > 0)
                {
                    int a = st.Pop();
                    loop.Add(a);
                    foreach (var b in bnbr[a]) if (seen.Add(b)) st.Push(b);
                }
                loops.Add(loop);
            }
            int top = -1;
            float best = float.MinValue;
            for (int l = 0; l < loops.Count; l++)
            {
                float h = 0f;
                foreach (var i in loops[l]) h += Vector3.Dot(pos[i], up);
                h /= loops[l].Count;
                if (h > best) { best = h; top = l; }
            }
            // BFS in edge rings from the free openings
            var hop = new int[n];
            for (int i = 0; i < n; i++) hop[i] = int.MaxValue;
            var q = new Queue<int>();
            for (int l = 0; l < loops.Count; l++)
            {
                if (l == top) continue;
                foreach (var i in loops[l]) { hop[i] = 0; q.Enqueue(i); }
            }
            while (q.Count > 0)
            {
                int a = q.Dequeue();
                if (hop[a] >= rings) continue;
                foreach (var b in nbr[a])
                    if (hop[b] == int.MaxValue) { hop[b] = hop[a] + 1; q.Enqueue(b); }
            }
            var w = new float[n];
            for (int i = 0; i < n; i++)
                w[i] = hop[i] == int.MaxValue ? 0f : maxW * Mathf.Max(0f, 1f - hop[i] / (float)rings);
            return w;
        }

        /// <summary>Nearest body triangle per particle at rest (-1 beyond maxBindDistance) and
        /// d_min = clamp(0.5 d0, 2 mm, 8 mm) like Python d_min_from_d0.</summary>
        int[] BindToBody(List<Vector3> restP, out float[] dMin)
        {
            var bm = body.sharedMesh;
            var toG = garment.transform.worldToLocalMatrix * body.transform.localToWorldMatrix;
            var bv = bm.vertices;
            var job = new BindJob
            {
                p = new NativeArray<float3>(restP.Count, Allocator.TempJob),
                body = new NativeArray<float3>(bv.Length, Allocator.TempJob),
                tris = new NativeArray<int>(bm.triangles, Allocator.TempJob),
                face = new NativeArray<int>(restP.Count, Allocator.TempJob),
                d0 = new NativeArray<float>(restP.Count, Allocator.TempJob),
                maxDist = maxBindDistance,
            };
            for (int i = 0; i < restP.Count; i++) job.p[i] = restP[i];
            for (int i = 0; i < bv.Length; i++) job.body[i] = toG.MultiplyPoint3x4(bv[i]);
            job.Schedule(restP.Count, 32).Complete();
            var face = job.face.ToArray();
            dMin = new float[restP.Count];
            for (int i = 0; i < dMin.Length; i++) dMin[i] = Mathf.Clamp(0.5f * job.d0[i], 0.002f, 0.008f);
            job.p.Dispose(); job.body.Dispose(); job.tris.Dispose(); job.face.Dispose(); job.d0.Dispose();
            return face;
        }

        [BurstCompile]
        struct BindJob : IJobParallelFor
        {
            [ReadOnly] public NativeArray<float3> p, body;
            [ReadOnly] public NativeArray<int> tris;
            public NativeArray<int> face;
            public NativeArray<float> d0;
            public float maxDist;

            public void Execute(int i)
            {
                float best = float.MaxValue, sd = 0f;
                int bf = -1;
                for (int f = 0; f + 2 < tris.Length; f += 3)
                {
                    float3 a = body[tris[f]], b = body[tris[f + 1]], c = body[tris[f + 2]];
                    float3 cp = ClothSolver.ClosestOnTriangle(p[i], a, b, c);
                    float d = math.lengthsq(p[i] - cp);
                    if (d < best)
                    {
                        best = d; bf = f / 3;
                        sd = math.dot(p[i] - cp, math.normalizesafe(math.cross(b - a, c - a)));
                    }
                }
                face[i] = math.sqrt(best) <= maxDist ? bf : -1;
                d0[i] = sd;
            }
        }
    }
}
