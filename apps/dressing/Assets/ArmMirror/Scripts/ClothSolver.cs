using System;
using System.Collections.Generic;
using Unity.Burst;
using Unity.Collections;
using Unity.Jobs;
using Unity.Mathematics;
using UnityEngine;

namespace ArmMirror
{
    /// <summary>PBD settings; defaults match Python <c>arm.tryon.cloth.ClothSim</c> (D-16).</summary>
    [Serializable]
    public struct ClothParams
    {
        [Tooltip("Effective distance-constraint stiffness per substep (garment.json sim.stiffness).")]
        [Range(0f, 1f)] public float stiffness;
        [Tooltip("Velocity damping per 1/120 s (sim.damping).")]
        [Range(0f, 1f)] public float damping;
        [Tooltip("Gauss-Seidel iterations per substep.")]
        public int iterations;
        [Tooltip("Pull back to the skinned target per substep, scaled by (1 - w).")]
        [Range(0f, 1f)] public float attach;
        public float maxSpeed;
        [Tooltip("Target jump (m) that resets the cloth.")]
        public float teleport;
        public float settleSeconds, settleSpeed;
        public float substepDt;

        public static ClothParams Default => new ClothParams
        {
            stiffness = 0.8f, damping = 0.1f, iterations = 8, attach = 0.1f, maxSpeed = 4f,
            teleport = 0.25f, settleSeconds = 0.5f, settleSpeed = 0.5f, substepDt = 1f / 120f,
        };
    }

    /// <summary>
    /// PBD cloth, a port of Python <c>ClothSim</c> (D-16). Every vertex is a particle:
    /// w = 0 pinned to the skinned target; w &gt; 0 free, pulled back by attach * (1 - w).
    /// Mesh-edge distance constraints with bind-pose rest lengths, projected Gauss-Seidel in the
    /// same edge order as Python (unique sorted edges, greedy colouring, stable sort by colour),
    /// so one thread gives Python's coloured-parallel result. Gravity, damping, speed clamp with
    /// soft start, 2-4 fixed substeps with the target interpolated, optional body collision
    /// against one body triangle per particle. All positions are in one space (metres).
    /// </summary>
    public sealed class ClothSolver : IDisposable
    {
        public const float SimWeightMax = 0.6f;  // ASSETS.md: _SIM_WEIGHT is 0-0.6, clamped
        const float Dt120 = 1f / 120f;

        public readonly int Count;
        public readonly int ColorCount;
        public ClothParams Params;
        public Vector3 Gravity = new Vector3(0f, -9.81f, 0f);
        public int Resets { get; private set; }
        public int FreeCount { get; }
        /// <summary>Current particle positions (valid after Step).</summary>
        public NativeArray<float3> Positions => _x;

        NativeArray<float3> _x, _xOld, _v, _t0, _t1;
        NativeArray<float> _w, _dMin, _rest;
        NativeArray<int2> _edges;
        NativeArray<int> _colorOffsets;
        NativeArray<int> _face, _bodyTris;
        NativeArray<float3> _body;
        float _normalSign = 1f;
        bool _hasCollider, _initialised;
        float _sinceReset;
        readonly float[] _prevTarget;

        /// <param name="rest">Bind-pose positions (rest lengths).</param>
        /// <param name="triangles">Triangle list (all submeshes).</param>
        /// <param name="weights">_SIM_WEIGHT per vertex (clamped to 0..0.6).</param>
        /// <param name="dMin">Collision clearance per vertex (m), or null.</param>
        public ClothSolver(IList<Vector3> rest, int[] triangles, float[] weights, float[] dMin,
                           ClothParams p)
        {
            Count = rest.Count;
            Params = p;
            var edges = MeshEdges(triangles);
            var colors = ColorEdges(edges, Count);
            var order = new int[edges.Length];
            for (int i = 0; i < order.Length; i++) order[i] = i;
            // stable sort by colour (Python: np.argsort(colors, kind="stable"))
            Array.Sort(order, (a, b) => colors[a] != colors[b] ? colors[a].CompareTo(colors[b]) : a.CompareTo(b));
            int nColors = 0;
            foreach (var c in colors) nColors = Math.Max(nColors, c + 1);
            ColorCount = nColors;

            _edges = new NativeArray<int2>(edges.Length, Allocator.Persistent);
            _rest = new NativeArray<float>(edges.Length, Allocator.Persistent);
            _colorOffsets = new NativeArray<int>(nColors + 1, Allocator.Persistent);
            for (int k = 0; k < order.Length; k++)
            {
                var e = edges[order[k]];
                _edges[k] = e;
                _rest[k] = Vector3.Distance(rest[e.x], rest[e.y]);
                _colorOffsets[colors[order[k]] + 1]++;
            }
            for (int c = 0; c < nColors; c++) _colorOffsets[c + 1] += _colorOffsets[c];

            _x = new NativeArray<float3>(Count, Allocator.Persistent);
            _xOld = new NativeArray<float3>(Count, Allocator.Persistent);
            _v = new NativeArray<float3>(Count, Allocator.Persistent);
            _t0 = new NativeArray<float3>(Count, Allocator.Persistent);
            _t1 = new NativeArray<float3>(Count, Allocator.Persistent);
            _w = new NativeArray<float>(Count, Allocator.Persistent);
            _dMin = new NativeArray<float>(Count, Allocator.Persistent);
            _face = new NativeArray<int>(Count, Allocator.Persistent);
            int free = 0;
            for (int i = 0; i < Count; i++)
            {
                _w[i] = Mathf.Clamp(weights[i], 0f, SimWeightMax);
                if (_w[i] > 0f) free++;
                _dMin[i] = dMin != null ? dMin[i] : 0f;
                _face[i] = -1;
            }
            FreeCount = free;
            _bodyTris = new NativeArray<int>(0, Allocator.Persistent);
            _body = new NativeArray<float3>(0, Allocator.Persistent);
            _prevTarget = new float[Count * 3];
        }

        /// <summary>
        /// Collide free particles with a body mesh: <paramref name="face"/>[i] = body triangle
        /// index for particle i (-1 = none); <paramref name="normalSign"/> makes
        /// cross(b - a, c - a) point out of the body.
        /// </summary>
        public void SetCollider(int[] bodyTriangles, int[] face, float normalSign)
        {
            _bodyTris.Dispose();
            _bodyTris = new NativeArray<int>(bodyTriangles, Allocator.Persistent);
            _face.CopyFrom(face);
            _normalSign = normalSign;
            _hasCollider = true;
        }

        /// <summary>Snap the cloth to <paramref name="target"/>.</summary>
        public void Reset(IList<Vector3> target)
        {
            for (int i = 0; i < Count; i++)
            {
                float3 t = target[i];
                _x[i] = t; _t0[i] = t; _t1[i] = t; _v[i] = float3.zero;
            }
            Remember(target);
            _sinceReset = 0f;
            _initialised = true;
            Resets++;
        }

        /// <summary>
        /// Advance one frame towards <paramref name="target"/> (skinned positions). With a
        /// collider, <paramref name="bodyVerts"/> is the posed body in the same space. Returns
        /// true when the cloth was reset (first frame or target jump &gt; teleport).
        /// </summary>
        public bool Step(IList<Vector3> target, float frameDt, IList<Vector3> bodyVerts = null)
        {
            if (!_initialised || MaxJump(target) > Params.teleport)
            {
                Reset(target);
                return true;
            }
            for (int i = 0; i < Count; i++) { _t0[i] = _t1[i]; _t1[i] = target[i]; }
            Remember(target);
            bool collide = _hasCollider && bodyVerts != null;
            if (collide)
            {
                if (_body.Length != bodyVerts.Count)
                {
                    _body.Dispose();
                    _body = new NativeArray<float3>(bodyVerts.Count, Allocator.Persistent);
                }
                for (int i = 0; i < bodyVerts.Count; i++) _body[i] = bodyVerts[i];
            }

            int nSub = Mathf.Clamp(Mathf.RoundToInt(frameDt / Params.substepDt), 2, 4);
            float dt = frameDt / nSub;
            float damp = Mathf.Pow(1f - Params.damping, dt / Dt120);
            float ramp = Params.settleSeconds > 0f ? Mathf.Min(1f, _sinceReset / Params.settleSeconds) : 1f;
            float vmax = Params.settleSpeed + (Params.maxSpeed - Params.settleSpeed) * ramp;
            _sinceReset += frameDt;
            int iters = Mathf.Max(1, Params.iterations);
            float kIter = 1f - Mathf.Pow(1f - Params.stiffness, 1f / iters);

            JobHandle h = default;
            for (int j = 0; j < nSub; j++)
            {
                var job = new SubstepJob
                {
                    x = _x, xOld = _xOld, v = _v, t0 = _t0, t1 = _t1, w = _w, dMin = _dMin,
                    edges = _edges, rest = _rest, colorOffsets = _colorOffsets,
                    face = _face, bodyTris = _bodyTris, body = _body, collide = collide,
                    normalSign = _normalSign,
                    s = (j + 1f) / nSub, dt = dt, damp = damp, vmax = vmax, gravity = Gravity,
                    k = kIter, attach = Params.attach, iters = iters,
                };
                h = job.Schedule(h);
            }
            h.Complete();
            // pinned particles exactly on the target (Python: no fp round trip)
            for (int i = 0; i < Count; i++)
                if (_w[i] <= 0f) _x[i] = target[i];
            return false;
        }

        /// <summary>Copy the positions into <paramref name="dst"/> (resized to Count).</summary>
        public void CopyPositions(List<Vector3> dst)
        {
            dst.Clear();
            for (int i = 0; i < Count; i++) dst.Add(_x[i]);
        }

        float MaxJump(IList<Vector3> target)
        {
            float m = 0f;
            for (int i = 0; i < Count; i++)
            {
                var t = target[i];
                m = Mathf.Max(m, Mathf.Abs(t.x - _prevTarget[3 * i]));
                m = Mathf.Max(m, Mathf.Abs(t.y - _prevTarget[3 * i + 1]));
                m = Mathf.Max(m, Mathf.Abs(t.z - _prevTarget[3 * i + 2]));
            }
            return m;
        }

        void Remember(IList<Vector3> target)
        {
            for (int i = 0; i < Count; i++)
            {
                var t = target[i];
                _prevTarget[3 * i] = t.x; _prevTarget[3 * i + 1] = t.y; _prevTarget[3 * i + 2] = t.z;
            }
        }

        public void Dispose()
        {
            foreach (var a in new IDisposable[] { _x, _xOld, _v, _t0, _t1, _w, _dMin, _rest, _edges,
                                                  _colorOffsets, _face, _bodyTris, _body })
                a.Dispose();
        }

        // ------------------------------------------------------------------ topology (init only)

        /// <summary>Unique undirected edges sorted by (a, b), a &lt; b (Python mesh_edges).</summary>
        public static int2[] MeshEdges(int[] tris)
        {
            var set = new HashSet<long>();
            for (int t = 0; t + 2 < tris.Length; t += 3)
                for (int k = 0; k < 3; k++)
                {
                    int a = tris[t + k], b = tris[t + (k + 1) % 3];
                    if (a > b) (a, b) = (b, a);
                    set.Add(((long)a << 32) | (uint)b);
                }
            var keys = new long[set.Count];
            set.CopyTo(keys);
            Array.Sort(keys);
            var e = new int2[keys.Length];
            for (int i = 0; i < keys.Length; i++) e[i] = new int2((int)(keys[i] >> 32), (int)(keys[i] & 0xffffffff));
            return e;
        }

        /// <summary>Greedy edge colouring in edge order (Python color_edges).</summary>
        public static int[] ColorEdges(int2[] edges, int nVertices)
        {
            var used = new ulong[nVertices];
            var colors = new int[edges.Length];
            for (int k = 0; k < edges.Length; k++)
            {
                ulong busy = used[edges[k].x] | used[edges[k].y];
                int c = 0;
                while (c < 64 && (busy & (1UL << c)) != 0) c++;
                if (c >= 63) throw new InvalidOperationException("vertex degree too high for 63 colours");
                colors[k] = c;
                used[edges[k].x] |= 1UL << c;
                used[edges[k].y] |= 1UL << c;
            }
            return colors;
        }

        /// <summary>Closest point on triangle abc to p (Ericson, as Python _closest_on_tri).</summary>
        public static float3 ClosestOnTriangle(float3 p, float3 a, float3 b, float3 c)
        {
            float3 ab = b - a, ac = c - a, ap = p - a;
            float d1 = math.dot(ab, ap), d2 = math.dot(ac, ap);
            if (d1 <= 0f && d2 <= 0f) return a;
            float3 bp = p - b;
            float d3 = math.dot(ab, bp), d4 = math.dot(ac, bp);
            if (d3 >= 0f && d4 <= d3) return b;
            float vc = d1 * d4 - d3 * d2;
            if (vc <= 0f && d1 >= 0f && d3 <= 0f) return a + d1 / (d1 - d3) * ab;
            float3 cp = p - c;
            float d5 = math.dot(ab, cp), d6 = math.dot(ac, cp);
            if (d6 >= 0f && d5 <= d6) return c;
            float vb = d5 * d2 - d1 * d6;
            if (vb <= 0f && d2 >= 0f && d6 <= 0f) return a + d2 / (d2 - d6) * ac;
            float va = d3 * d6 - d5 * d4;
            if (va <= 0f && d4 - d3 >= 0f && d5 - d6 >= 0f)
                return b + (d4 - d3) / ((d4 - d3) + (d5 - d6)) * (c - b);
            float denom = 1f / (va + vb + vc);
            return a + ab * (vb * denom) + ac * (vc * denom);
        }

        [BurstCompile]
        struct SubstepJob : IJob
        {
            public NativeArray<float3> x, xOld, v;
            [ReadOnly] public NativeArray<float3> t0, t1, body;
            [ReadOnly] public NativeArray<float> w, dMin, rest;
            [ReadOnly] public NativeArray<int2> edges;
            [ReadOnly] public NativeArray<int> colorOffsets, face, bodyTris;
            public bool collide;
            public float normalSign, s, dt, damp, vmax, k, attach;
            public float3 gravity;
            public int iters;

            public void Execute()
            {
                int n = x.Length;
                // predict
                for (int i = 0; i < n; i++)
                {
                    float3 tgt = t0[i] * (1f - s) + t1[i] * s;
                    xOld[i] = x[i];
                    if (w[i] <= 0f) { x[i] = tgt; v[i] = float3.zero; continue; }
                    float3 vi = (v[i] + gravity * dt) * damp;
                    float sp = math.length(vi);
                    if (sp > vmax) vi *= vmax / sp;
                    v[i] = vi;
                    x[i] = x[i] + vi * dt;
                }
                // distance constraints, colour by colour (edges are sorted by colour)
                int m = edges.Length;
                for (int it = 0; it < iters; it++)
                    for (int c = 0; c < m; c++)
                    {
                        int a = edges[c].x, b = edges[c].y;
                        float wa = w[a] > 0f ? 1f : 0f, wb = w[b] > 0f ? 1f : 0f;
                        if (wa + wb <= 0f) continue;
                        float3 d = x[a] - x[b];
                        float ln = math.length(d);
                        if (ln <= 1e-12f) continue;
                        float3 corr = k * (ln - rest[c]) / (ln * (wa + wb)) * d;
                        x[a] = x[a] - wa * corr;
                        x[b] = x[b] + wb * corr;
                    }
                // attach to the target
                for (int i = 0; i < n; i++)
                {
                    if (w[i] <= 0f) continue;
                    float3 tgt = t0[i] * (1f - s) + t1[i] * s;
                    x[i] = x[i] + (tgt - x[i]) * attach * (1f - w[i]);
                }
                // collide (free particles against their body triangle) and velocity
                for (int i = 0; i < n; i++)
                {
                    if (w[i] <= 0f) continue;
                    if (collide && face[i] >= 0)
                    {
                        int f = face[i] * 3;
                        float3 pa = body[bodyTris[f]], pb = body[bodyTris[f + 1]], pc = body[bodyTris[f + 2]];
                        float3 nrm = math.normalizesafe(math.cross(pb - pa, pc - pa)) * normalSign;
                        float3 cp = ClosestOnTriangle(x[i], pa, pb, pc);
                        float sd = math.dot(x[i] - cp, nrm);
                        if (sd < dMin[i]) x[i] = cp + dMin[i] * nrm;
                    }
                    v[i] = (x[i] - xOld[i]) / dt;
                }
            }
        }
    }
}
