using System.Collections.Generic;
using UnityEngine;

namespace ArmMirror
{
    /// <summary>
    /// Applies the newest Python pose to the glTFast body in LateUpdate:
    /// bone.localRotation = rest * Convert(q), body root = Convert(root), and puts the camera
    /// where Python's camera is (origin, looking -Z, projection from the intrinsics).
    /// No mirroring here: mirroring happens once, at final display (M4).
    /// </summary>
    public class PoseApplier : MonoBehaviour
    {
        public PoseReceiver receiver;
        [Tooltip("glTFast scene root of the body (model space origin).")]
        public Transform body;
        public Camera targetCamera;
        [Tooltip("Hide the body when no person / no packet for this long.")]
        public float hideAfterSeconds = 0.5f;
        public bool driveCamera = true;
        public float near = 0.05f, far = 20f;

        public int AppliedSeq { get; private set; } = -1;
        /// <summary>seq of the newest packet, with or without a person (frame pairing).</summary>
        public int PacketSeq { get; private set; } = -1;
        /// <summary>Newest intrinsics [w, h, fx, fy, cx, cy], null before the first packet.</summary>
        public float[] LastCamera { get; private set; }
        /// <summary>Newest ambient light estimate [r,g,b,intensity] (D-23), or null.</summary>
        public float[] LastLight { get; private set; }
        /// <summary>Newest packet (gesture inputs, HUD) and how many fresh packets so far.</summary>
        public PosePacket LastPacket { get; private set; }
        public int PacketCount { get; private set; }
        /// <summary>True while a tracked person's pose is being applied (not timed out).</summary>
        public bool LivePose { get; private set; }

        Dictionary<string, Transform> _bones;
        Dictionary<string, Quaternion> _rest;
        Renderer[] _renderers;
        int _version = -1;
        bool _visible = true;

        void Awake()
        {
            if (body == null) body = transform;
            if (targetCamera == null) targetCamera = Camera.main;
            _bones = FindBones(body);
            _rest = RestRotations(_bones);
            _renderers = body.GetComponentsInChildren<Renderer>(true);
        }

        void LateUpdate()
        {
            if (receiver == null) return;
            bool fresh = receiver.TryGetLatest(ref _version, out var pkt, out double age);
            if (pkt == null) return;  // nothing received yet: leave the scene as authored
            if (fresh) { PacketSeq = pkt.seq; LastPacket = pkt; PacketCount++; }
            if (fresh && pkt.HasCamera) LastCamera = pkt.cam;
            if (fresh && pkt.HasLight) LastLight = pkt.light;
            if (fresh && pkt.HasPose)
            {
                Apply(pkt, _bones, _rest, body);
                AppliedSeq = pkt.seq;
            }
            if (fresh && driveCamera && pkt.HasCamera && targetCamera != null)
                SetupCamera(targetCamera, pkt.cam, near, far);
            LivePose = pkt.HasPose && age < hideAfterSeconds;
            SetVisible(LivePose);
        }

        /// <summary>Extra renderers (garments) shown and hidden together with the body.</summary>
        public void RegisterRenderers(IEnumerable<Renderer> renderers)
        {
            var all = new List<Renderer>(_renderers ?? new Renderer[0]);
            foreach (var r in renderers) { all.Add(r); r.enabled = _visible; }
            _renderers = all.ToArray();
        }

        void SetVisible(bool on)
        {
            if (on == _visible) return;
            _visible = on;
            foreach (var r in _renderers) if (r != null) r.enabled = on;  // apps may destroy renderers (DressingRoom rebinding)
        }

        /// <summary>Every descendant transform of <paramref name="root"/> by name.</summary>
        public static Dictionary<string, Transform> FindBones(Transform root)
        {
            var map = new Dictionary<string, Transform>();
            foreach (var t in root.GetComponentsInChildren<Transform>(true))
                if (!map.ContainsKey(t.name)) map[t.name] = t;
            return map;
        }

        public static Dictionary<string, Quaternion> RestRotations(Dictionary<string, Transform> bones)
        {
            var rest = new Dictionary<string, Quaternion>();
            foreach (var kv in bones) rest[kv.Key] = kv.Value.localRotation;
            return rest;
        }

        /// <summary>Pose a body from a packet (unknown joint names are ignored).</summary>
        public static void Apply(PosePacket p, Dictionary<string, Transform> bones,
                                 Dictionary<string, Quaternion> rest, Transform body)
        {
            for (int i = 0; i < p.names.Length; i++)
            {
                if (!bones.TryGetValue(p.names[i], out var bone)) continue;
                bone.localRotation = rest[p.names[i]] * PoseConvert.RotationWxyz(p.rot, 4 * i);
            }
            body.SetPositionAndRotation(PoseConvert.Position(p.root_p, 0),
                                        PoseConvert.RotationWxyz(p.root_q, 0));
        }

        /// <summary>
        /// Camera at the origin looking -Z with the intrinsics' projection. Rendering to the
        /// screen, the viewport is letter/pillar-boxed to keep the image aspect (cam w/h);
        /// rendering into a texture (MirrorDisplay), the full target is used.
        /// </summary>
        public static void SetupCamera(Camera c, float[] cam, float near, float far)
        {
            c.transform.SetPositionAndRotation(Vector3.zero, PoseConvert.CameraRotation);
            c.projectionMatrix = PoseConvert.Projection(cam, near, far);
            if (c.targetTexture != null) { c.rect = new Rect(0f, 0f, 1f, 1f); return; }
            float target = cam[0] / cam[1];
            float screen = Screen.height > 0 ? (float)Screen.width / Screen.height : target;
            c.rect = screen > target
                ? new Rect((1f - target / screen) / 2f, 0f, target / screen, 1f)
                : new Rect(0f, (1f - screen / target) / 2f, 1f, screen / target);
        }
    }
}
