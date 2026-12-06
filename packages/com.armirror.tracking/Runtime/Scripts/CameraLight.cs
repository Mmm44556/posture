using UnityEngine;
using UnityEngine.InputSystem;

namespace ArmMirror
{
    /// <summary>
    /// Scene lighting follows the room (D-23, port of Python T-52). Python estimates the camera
    /// frame's ambient light (<c>core.lighting.LightEstimator</c>, already EMA-smoothed) and sends
    /// <c>light = [r, g, b, intensity]</c> in each pose packet: colour is linear with its brightest
    /// channel 1, intensity is relative to a mid-grey room. Here the sun gets that colour and
    /// <c>baseSun * intensity</c>, and the flat ambient gets <c>baseAmbient * colour * intensity</c>,
    /// as the Python renderer does. Until the first estimate arrives the scene stays as authored.
    /// Key L toggles it (off restores the authored lighting).
    /// </summary>
    [DefaultExecutionOrder(20)]  // after PoseApplier (0)
    public class CameraLight : MonoBehaviour
    {
        public PoseApplier applier;
        public Light sun;
        [Tooltip("Sun intensity at intensity 1 (a mid-grey room). Negative = the light's authored intensity.")]
        public float baseSun = -1f;
        [Tooltip("Flat ambient (linear) at intensity 1.")]
        public float baseAmbient = 0.25f;  // about the authored skybox ambient
        public bool follow = true;

        /// <summary>True once an estimate has been applied and is in effect.</summary>
        public bool Active { get; private set; }

        float _authoredSun;
        Color _authoredColor;
        UnityEngine.Rendering.AmbientMode _authoredMode;
        Color _authoredAmbient;
        float[] _last;

        void Start()
        {
            if (sun != null) { _authoredSun = sun.intensity; _authoredColor = sun.color; }
            _authoredMode = RenderSettings.ambientMode;
            _authoredAmbient = RenderSettings.ambientLight;
            if (baseSun < 0f) baseSun = _authoredSun;
        }

        void OnDisable() => Restore();

        void LateUpdate()
        {
            var kb = Keyboard.current;
            if (kb != null && kb.lKey.wasPressedThisFrame) follow = !follow;
            if (!follow || applier == null || applier.LastLight == null) { Restore(); return; }
            if (Active && ReferenceEquals(_last, applier.LastLight)) return;
            _last = applier.LastLight;
            Apply(_last, sun, baseSun, baseAmbient);
            Active = true;
        }

        void Restore()
        {
            if (!Active) return;
            if (sun != null) { sun.intensity = _authoredSun; sun.color = _authoredColor; }
            RenderSettings.ambientMode = _authoredMode;
            RenderSettings.ambientLight = _authoredAmbient;
            Active = false;
            _last = null;
        }

        /// <summary>Set the sun and the flat ambient from <paramref name="light"/> [r,g,b,intensity].</summary>
        public static void Apply(float[] light, Light sun, float baseSun, float baseAmbient)
        {
            var lin = new Color(light[0], light[1], light[2], 1f);
            float k = light[3];
            if (sun != null)
            {
                sun.color = lin.gamma;  // Light.color is authored in sRGB
                sun.intensity = baseSun * k;
            }
            RenderSettings.ambientMode = UnityEngine.Rendering.AmbientMode.Flat;
            var amb = lin * (baseAmbient * k);
            amb.a = 1f;
            RenderSettings.ambientLight = amb.gamma;
        }
    }
}
