using System;
using System.Collections.Generic;
using UnityEngine;

namespace ArmMirror
{
    /// <summary>
    /// Drives any Humanoid character from the hidden CC0 rig (D-21). PoseApplier poses the CC0
    /// rig (TRYON_RIG_v1) from Python as before; this copies that pose to the target bone by bone,
    /// so Python and its retarget never change when the character does.
    ///
    /// Method: at Init both rigs are at rest. The target is first bent so every mapped bone points
    /// the same way as its CC0 counterpart (bone -> child joint), which removes the A-pose vs
    /// CC0-rest difference. Each frame, for every mapped bone (root-relative world rotations):
    ///   target = (source * source_rest^-1) * target_aligned_rest.
    /// (Muscle-space transfer through HumanPoseHandler was tried first and was off by 60 deg at
    /// rest, varying with root yaw; see docs/DECISIONS.md D-21.)
    ///
    /// The target's body (and eyes) become depth-only occluders: only clothes and shoes are drawn,
    /// the real person shows through, and the body still hides garment insides.
    /// </summary>
    [DefaultExecutionOrder(50)]  // after PoseApplier (0), before CameraBackground (100)
    public class AvatarDriver : MonoBehaviour
    {
        public PoseApplier applier;
        [Tooltip("CC0 body root, posed by PoseApplier (kept invisible).")]
        public Transform source;
        [Tooltip("Humanoid character (Animator with a human Avatar).")]
        public Animator target;
        [Tooltip("Target meshes drawn depth-only (body skin, eyes).")]
        public List<string> occluderMeshes = new List<string>();  // DressingRoom owns the occluder (D-25)
        public Shader occluderShader;
        public bool drive = true;
        [Tooltip("Uniformly scale the target so its foot-to-head height matches the CC0 rig (the size " +
                 "Python tracks against); otherwise a shorter character's head, hands and accessories " +
                 "land below the person's.")]
        public bool matchHeight = true;
        [Tooltip("Put the target's hips on the CC0 pelvis each frame (Python places the pelvis of " +
                 "the person-fitted rig there, D-26) instead of only matching the root.")]
        public bool anchorHips = true;

        /// <summary>Uniform scale applied to the target at Init (1 if matchHeight is off).</summary>
        public float HeightScale { get; private set; } = 1f;

        /// <summary>
        /// CC0 joint -> Unity human bone, parents before children. Third column: the CC0 joint
        /// whose position gives the bone direction for rest alignment ("" = leaf, not aligned).
        /// </summary>
        public static readonly string[,] BoneMap =
        {
            { "pelvis", "Hips", "" }, { "spine_01", "Spine", "spine_02" },
            { "spine_02", "Chest", "spine_03" }, { "spine_03", "UpperChest", "neck_01" },
            { "neck_01", "Neck", "head" }, { "head", "Head", "" },
            { "clavicle_l", "LeftShoulder", "upperarm_l" }, { "upperarm_l", "LeftUpperArm", "lowerarm_l" },
            { "lowerarm_l", "LeftLowerArm", "hand_l" }, { "hand_l", "LeftHand", "" },
            { "clavicle_r", "RightShoulder", "upperarm_r" }, { "upperarm_r", "RightUpperArm", "lowerarm_r" },
            { "lowerarm_r", "RightLowerArm", "hand_r" }, { "hand_r", "RightHand", "" },
            { "thigh_l", "LeftUpperLeg", "calf_l" }, { "calf_l", "LeftLowerLeg", "foot_l" },
            { "foot_l", "LeftFoot", "ball_l" }, { "ball_l", "LeftToes", "" },
            { "thigh_r", "RightUpperLeg", "calf_r" }, { "calf_r", "RightLowerLeg", "foot_r" },
            { "foot_r", "RightFoot", "ball_r" }, { "ball_r", "RightToes", "" },
        };

        /// <summary>Number of BoneMap rows that found a bone on both rigs.</summary>
        public int MappedCount => _pairs.Count;

        struct Pair
        {
            public Transform src, dst;
            public Quaternion srcRestInv, dstRest;  // root-relative
        }

        readonly List<Pair> _pairs = new List<Pair>();
        Material _occluder;
        bool _ready;

        void Awake() => Init();

        /// <summary>Align the target to the CC0 rest pose and record both rests (rigs at rest).</summary>
        public void Init()
        {
            if (_ready) return;
            _ready = true;
            var srcBones = PoseApplier.FindBones(source);
            var dstById = new Dictionary<string, Transform>();
            for (int i = 0; i < BoneMap.GetLength(0); i++)
            {
                var hb = (HumanBodyBones)Enum.Parse(typeof(HumanBodyBones), BoneMap[i, 1]);
                dstById[BoneMap[i, 0]] = target.GetBoneTransform(hb);
            }

            var srcRoot = source.rotation;
            var dstRoot = target.transform.rotation;
            if (matchHeight)
            {
                float hs = RestHeight(source.up, srcBones.GetValueOrDefault("head"),
                    srcBones.GetValueOrDefault("foot_l"), srcBones.GetValueOrDefault("foot_r"));
                float hd = RestHeight(target.transform.up, dstById["head"], dstById["foot_l"], dstById["foot_r"]);
                if (hs > 0f && hd > 0f)
                {
                    HeightScale = hs / hd;
                    target.transform.localScale *= HeightScale;
                }
            }
            for (int i = 0; i < BoneMap.GetLength(0); i++)
            {
                string id = BoneMap[i, 0], child = BoneMap[i, 2];
                if (!srcBones.TryGetValue(id, out var s) || dstById[id] == null) continue;
                var d = dstById[id];
                if (child != "" && srcBones.TryGetValue(child, out var sc) && dstById[child] != null)
                {
                    // compare directions in each rig's root frame, rotate the target in world
                    var dirS = Quaternion.Inverse(srcRoot) * (sc.position - s.position);
                    var dirD = Quaternion.Inverse(dstRoot) * (dstById[child].position - d.position);
                    var fix = dstRoot * Quaternion.FromToRotation(dirD, dirS) * Quaternion.Inverse(dstRoot);
                    d.rotation = fix * d.rotation;
                }
                _pairs.Add(new Pair
                {
                    src = s, dst = d,
                    srcRestInv = Quaternion.Inverse(Quaternion.Inverse(srcRoot) * s.rotation),
                    dstRest = Quaternion.Inverse(dstRoot) * d.rotation,
                });
            }
            if (_pairs.Count != BoneMap.GetLength(0))
                Debug.LogWarning($"[AvatarDriver] mapped {_pairs.Count}/{BoneMap.GetLength(0)} bones");

            foreach (var r in source.GetComponentsInChildren<Renderer>(true)) r.forceRenderingOff = true;
            if (occluderShader == null) occluderShader = Shader.Find("ArmMirror/DepthOnly");
            _occluder = new Material(occluderShader) { name = "AvatarOccluder (runtime)" };
            foreach (var smr in target.GetComponentsInChildren<SkinnedMeshRenderer>(true))
            {
                smr.updateWhenOffscreen = true;
                if (!occluderMeshes.Contains(smr.name)) continue;
                var mats = new Material[smr.sharedMaterials.Length];
                for (int i = 0; i < mats.Length; i++) mats[i] = _occluder;
                smr.sharedMaterials = mats;
                smr.shadowCastingMode = UnityEngine.Rendering.ShadowCastingMode.Off;
            }
        }

        /// <summary>Head height above the mean of the two feet along `up` (m); 0 if a bone is missing.</summary>
        static float RestHeight(Vector3 up, Transform head, Transform footL, Transform footR)
        {
            if (head == null || footL == null || footR == null) return 0f;
            return Vector3.Dot(head.position - (footL.position + footR.position) * 0.5f, up);
        }

        void Start()
        {
            if (applier != null) applier.RegisterRenderers(target.GetComponentsInChildren<Renderer>(true));
        }

        void OnDestroy()
        {
            if (_occluder != null) Destroy(_occluder);
        }

        void LateUpdate()
        {
            if (drive && applier != null && applier.LivePose) Transfer();
        }

        /// <summary>Copy the CC0 rig's current pose (and root placement) to the target.</summary>
        public void Transfer()
        {
            target.transform.SetPositionAndRotation(source.position, source.rotation);
            var srcRootInv = Quaternion.Inverse(source.rotation);
            var dstRoot = target.transform.rotation;
            foreach (var p in _pairs)
            {
                var delta = srcRootInv * p.src.rotation * p.srcRestInv;
                p.dst.rotation = dstRoot * delta * p.dstRest;
            }
            if (anchorHips && _pairs.Count > 0) _pairs[0].dst.position = _pairs[0].src.position;  // pelvis -> Hips
        }
    }
}
