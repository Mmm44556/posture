using UnityEngine;

namespace ArmMirror
{
    /// <summary>
    /// M2 test: swing one bone (default upperarm_l; on the MakeHuman avatar mixamorig:LeftArm)
    /// up and down in LateUpdate.
    /// Each frame the bone is reset to its rest local rotation, then rotated about
    /// the character's forward axis, so the result never drifts.
    /// </summary>
    [DefaultExecutionOrder(150)]  // after AvatarDriver
    public class ArmWaveTest : MonoBehaviour
    {
        [Tooltip("Optional: pause the wave while Python drives the pose.")]
        public PoseApplier applier;

        [Tooltip("Bone name to animate (glTF joint name).")]
        public string boneName = "upperarm_l";

        [Tooltip("How far the arm lifts from rest, in degrees.")]
        [Range(0f, 120f)] public float amplitudeDeg = 60f;

        [Tooltip("Full up-down cycles per second.")]
        [Range(0.05f, 3f)] public float frequencyHz = 0.5f;

        Transform _bone;
        Quaternion _restLocal;
        float _liftSign;

        void Start()
        {
            _bone = FindDeep(transform, boneName);
            if (_bone == null)
            {
                Debug.LogError($"[ArmWaveTest] bone '{boneName}' not found under {name}");
                enabled = false;
                return;
            }
            _restLocal = _bone.localRotation;

            // Rotating about +forward lifts an arm on the -X side when the angle is negative
            // (glTFast mirrors glTF +X to Unity -X, so a "_l" bone sits at negative local x).
            float sideX = transform.InverseTransformPoint(_bone.position).x;
            _liftSign = sideX < 0f ? -1f : 1f;
            Debug.Log($"[ArmWaveTest] animating '{boneName}' (local x = {sideX:F3})");
        }

        void LateUpdate()
        {
            if (applier != null && applier.LivePose) return;
            float phase = 0.5f - 0.5f * Mathf.Cos(2f * Mathf.PI * frequencyHz * Time.time); // 0..1
            float angle = _liftSign * amplitudeDeg * phase;

            _bone.localRotation = _restLocal;
            _bone.rotation = Quaternion.AngleAxis(angle, transform.forward) * _bone.rotation;
        }

        static Transform FindDeep(Transform root, string target)
        {
            if (root.name == target) return root;
            foreach (Transform child in root)
            {
                var hit = FindDeep(child, target);
                if (hit != null) return hit;
            }
            return null;
        }
    }
}
