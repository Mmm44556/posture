using UnityEngine;
using UnityEngine.InputSystem;
using Unity.Collections;
using UnityEngine.Rendering.Universal;

namespace ArmMirror
{
    /// <summary>
    /// Camera frame from Python's ring as the scene background (M4). The frame is drawn on a quad
    /// far in front of the camera whose corners lie on the rays of the image corners (from the
    /// intrinsics), so every background pixel sits exactly behind the 3D body point that
    /// projects onto it. Unmirrored: <see cref="MirrorDisplay"/> flips the final image once.
    /// Picks the ring slot whose seq equals the newest pose packet (same frame).
    /// M5: when the frame carries the occluder mask (alpha), a second quad with the same
    /// geometry draws the frame over everything with that alpha, so hair, face and hands stay
    /// in front of the garments. Key X toggles it (O is the outer layer, SPEC 4.14).
    /// D-26 leak fill: when the frame carries the label plane (person, clothes), a background
    /// plate is accumulated from the pixels without a person, and a third quad (ArmMirror/LeakFill,
    /// after the opaques, depth-tested) paints that plate over the person's real clothes where they
    /// stick out of the avatar, close to it. Key K toggles it.
    /// </summary>
    [DefaultExecutionOrder(100)]  // after PoseApplier.LateUpdate
    public class CameraBackground : MonoBehaviour
    {
        [Tooltip("Empty or /tmp/armirror.ring uses the platform default (macOS: that path; Windows: %LOCALAPPDATA%\\armirror\\armirror.ring). Any other path must match bridge.ring_path.")]
        public string ringPath = RingPaths.MacDefault;
        public PoseApplier applier;
        public Camera targetCamera;
        public Shader shader;
        public Shader foregroundShader;
        public Shader plateShader;
        public Shader leakShader;
        [Tooltip("Hide the person's real clothes where they stick out of the garment (needs labels).")]
        public bool leakFill = true;
        [Tooltip("Background plate update rate per frame for pixels without a person.")]
        [Range(0.01f, 1f)] public float plateRate = 0.1f;
        [Tooltip("Draw hair/face/hands from the camera over the garments (needs the mask).")]
        public bool occlusion = true;
        [Tooltip("Quad distance in front of the camera (must be < camera far).")]
        public float distance = 18f;
        [Tooltip("Show the frame whose seq matches the applied pose (else the newest).")]
        public bool pairWithPose = true;

        public long FrameSeq { get; private set; } = -1;
        public int Paired { get; private set; }
        public int Unpaired { get; private set; }
        public uint LastFlags { get; private set; }
        public bool ForegroundActive => _fgQuad != null && _fgQuad.activeSelf;
        public Texture2D Texture => _tex;
        public Texture2D Labels => _labels;
        public RenderTexture Plate => _plate[_plateIdx];
        public int PlateUpdates { get; private set; }
        public bool LeakActive => _leakQuad != null && _leakQuad.activeSelf;

        FrameRingReader _ring;
        float _nextOpen;
        Texture2D _tex, _labels;
        Material _mat, _fgMat, _plateMat, _leakMat;
        readonly RenderTexture[] _plate = new RenderTexture[2];
        int _plateIdx;
        Mesh _mesh;
        GameObject _quad, _fgQuad, _leakQuad;
        float[] _meshCam;

        void Awake()
        {
            if (targetCamera == null) targetCamera = Camera.main;
            if (shader == null) shader = Shader.Find("ArmMirror/CameraBackground");
            _mat = new Material(shader) { name = "CameraBackground (runtime)" };
            if (foregroundShader == null) foregroundShader = Shader.Find("ArmMirror/CameraForeground");
            _fgMat = new Material(foregroundShader) { name = "CameraForeground (runtime)" };
            _mesh = new Mesh { name = "CameraBackgroundQuad" };
            if (plateShader == null) plateShader = Shader.Find("Hidden/ArmMirror/PlateUpdate");
            _plateMat = new Material(plateShader) { name = "PlateUpdate (runtime)" };
            if (leakShader == null) leakShader = Shader.Find("ArmMirror/LeakFill");
            _leakMat = new Material(leakShader) { name = "LeakFill (runtime)" };
            _quad = MakeQuad("CameraBackgroundQuad", _mat);
            _fgQuad = MakeQuad("CameraForegroundQuad", _fgMat);
            _leakQuad = MakeQuad("LeakFillQuad", _leakMat);
            // the leak fill looks for the avatar in the depth texture
            var data = targetCamera.GetUniversalAdditionalCameraData();
            if (data != null) data.requiresDepthTexture = true;
        }

        GameObject MakeQuad(string name, Material mat)
        {
            var go = new GameObject(name, typeof(MeshFilter), typeof(MeshRenderer));
            go.transform.SetParent(targetCamera.transform, false);
            go.GetComponent<MeshFilter>().sharedMesh = _mesh;
            var mr = go.GetComponent<MeshRenderer>();
            mr.sharedMaterial = mat;
            mr.shadowCastingMode = UnityEngine.Rendering.ShadowCastingMode.Off;
            mr.receiveShadows = false;
            go.SetActive(false);
            return go;
        }

        void OnDestroy()
        {
            _ring?.Dispose();
            if (_tex != null) Destroy(_tex);
            if (_labels != null) Destroy(_labels);
            foreach (var rt in _plate) if (rt != null) { rt.Release(); Destroy(rt); }
            if (_mat != null) Destroy(_mat);
            if (_fgMat != null) Destroy(_fgMat);
            if (_plateMat != null) Destroy(_plateMat);
            if (_leakMat != null) Destroy(_leakMat);
            if (_mesh != null) Destroy(_mesh);
        }

        void LateUpdate()
        {
            var kb = Keyboard.current;
            if (kb != null && kb.xKey.wasPressedThisFrame) occlusion = !occlusion;
            if (kb != null && kb.kKey.wasPressedThisFrame) leakFill = !leakFill;
            bool leakOn = leakFill && (LastFlags & FrameRingReader.FlagLabels) != 0 && PlateUpdates > 0;
            if (_leakQuad.activeSelf != leakOn) _leakQuad.SetActive(leakOn);
            if (_fgQuad.activeSelf != (occlusion && (LastFlags & FrameRingReader.FlagMask) != 0))
                _fgQuad.SetActive(!_fgQuad.activeSelf);
            if (_ring != null && Time.unscaledTime >= _nextOpen && _ring.IsStale())
            {
                _ring.Dispose();
                _ring = null;
            }
            if (_ring == null)
            {
                if (Time.unscaledTime < _nextOpen) return;
                _nextOpen = Time.unscaledTime + 1f;
                _ring = FrameRingReader.TryOpen(RingPaths.Resolve(ringPath));
                if (_ring == null) return;
                Debug.Log($"[CameraBackground] ring {_ring.Width}x{_ring.Height}, {_ring.Slots} slots");
            }
            else if (Time.unscaledTime >= _nextOpen) _nextOpen = Time.unscaledTime + 1f;

            EnsureTexture(_ring.Width, _ring.Height);
            EnsureLabels(_ring.LabelWidth, _ring.LabelHeight);
            long want = pairWithPose && applier != null ? applier.PacketSeq : -1;
            if (want >= 0 && want == FrameSeq) return;  // already showing this frame
            var dst = _tex.GetRawTextureData<byte>();
            var lab = _labels != null ? _labels.GetRawTextureData<byte>() : default;
            if (!_ring.TryRead(want, dst, lab, out long seq, out _, out uint flags, out bool matched)) return;
            if (seq == FrameSeq) return;
            _tex.Apply(false);
            if ((flags & FrameRingReader.FlagLabels) != 0 && _labels != null)
            {
                _labels.Apply(false);
                UpdatePlate();
            }
            FrameSeq = seq;
            LastFlags = flags;
            // without a mask the alpha is 255: the overlay would hide the garments entirely
            _fgQuad.SetActive(occlusion && (flags & FrameRingReader.FlagMask) != 0);
            if (want >= 0) { if (matched) Paired++; else Unpaired++; }

            var cam = applier != null && applier.LastCamera != null
                ? applier.LastCamera
                : DefaultIntrinsics(_ring.Width, _ring.Height);
            if (_meshCam == null || !SameCam(cam, _meshCam)) BuildQuad(cam);
            _quad.SetActive(true);
        }

        void EnsureTexture(int w, int h)
        {
            if (_tex != null && _tex.width == w && _tex.height == h) return;
            if (_tex != null) Destroy(_tex);
            // sRGB texture: camera bytes are sRGB-encoded (project uses linear color space)
            _tex = new Texture2D(w, h, TextureFormat.RGBA32, false, false)
            {
                name = "CameraFrame", wrapMode = TextureWrapMode.Clamp, filterMode = FilterMode.Bilinear,
            };
            _mat.mainTexture = _tex;
            _fgMat.mainTexture = _tex;
            FrameSeq = -1;
        }

        void EnsureLabels(int w, int h)
        {
            if (w <= 0 || h <= 0) return;
            if (_labels != null && _labels.width == w && _labels.height == h) return;
            if (_labels != null) Destroy(_labels);
            _labels = new Texture2D(w, h, TextureFormat.RG16, false, true)  // linear probabilities
            {
                name = "CameraLabels", wrapMode = TextureWrapMode.Clamp, filterMode = FilterMode.Bilinear,
            };
            _plateMat.SetTexture("_Labels", _labels);
            _leakMat.SetTexture("_Labels", _labels);
        }

        /// <summary>Blend this frame into the background plate where nobody is (ping-pong).</summary>
        void UpdatePlate()
        {
            int w = _tex.width, h = _tex.height;
            for (int i = 0; i < 2; i++)
            {
                if (_plate[i] != null && _plate[i].width == w && _plate[i].height == h) continue;
                if (_plate[i] != null) { _plate[i].Release(); Destroy(_plate[i]); }
                _plate[i] = new RenderTexture(w, h, 0, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB)
                {
                    name = "BackgroundPlate" + i, wrapMode = TextureWrapMode.Clamp, filterMode = FilterMode.Bilinear,
                };
                _plate[i].Create();
                var active = RenderTexture.active;  // start empty (alpha 0 = never seen)
                RenderTexture.active = _plate[i];
                GL.Clear(false, true, Color.clear);
                RenderTexture.active = active;
                PlateUpdates = 0;
            }
            int next = 1 - _plateIdx;
            _plateMat.SetTexture("_Prev", _plate[_plateIdx]);
            _plateMat.SetFloat("_Rate", plateRate);
            Graphics.Blit(_tex, _plate[next], _plateMat);
            _plateIdx = next;
            _leakMat.SetTexture("_Plate", _plate[_plateIdx]);
            PlateUpdates++;
        }

        void BuildQuad(float[] cam)
        {
            _meshCam = (float[])cam.Clone();
            _mesh.Clear();
            _mesh.vertices = QuadCorners(cam, distance);
            // texture row 0 = image top (uploaded top-down) -> top edge has v = 0
            _mesh.uv = new[] { new Vector2(0, 1), new Vector2(1, 1), new Vector2(1, 0), new Vector2(0, 0) };
            _mesh.triangles = new[] { 0, 2, 1, 0, 3, 2 };
            _mesh.RecalculateBounds();
            _mesh.bounds = new Bounds(Vector3.forward * distance, Vector3.one * distance * 4f);
        }

        /// <summary>
        /// Quad corners in camera-local space (x right, y up, z forward) at depth d: bottom-left,
        /// bottom-right, top-right, top-left of the image, from cam = [w, h, fx, fy, cx, cy].
        /// </summary>
        public static Vector3[] QuadCorners(float[] cam, float d)
        {
            float w = cam[0], h = cam[1], fx = cam[2], fy = cam[3], cx = cam[4], cy = cam[5];
            float l = -cx / fx * d, r = (w - cx) / fx * d;
            float top = cy / fy * d, bottom = -(h - cy) / fy * d;  // pixel v grows downward
            return new[]
            {
                new Vector3(l, bottom, d), new Vector3(r, bottom, d),
                new Vector3(r, top, d), new Vector3(l, top, d),
            };
        }

        static float[] DefaultIntrinsics(int w, int h)
        {
            float f = w / 2f / Mathf.Tan(30f * Mathf.Deg2Rad);  // hfov 60, as Python's default
            return new float[] { w, h, f, f, w / 2f, h / 2f };
        }

        static bool SameCam(float[] a, float[] b)
        {
            for (int i = 0; i < 6; i++) if (Mathf.Abs(a[i] - b[i]) > 1e-3f) return false;
            return true;
        }
    }
}
