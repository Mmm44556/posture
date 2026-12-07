using UnityEngine;
using UnityEngine.InputSystem;
using UnityEngine.UI;

namespace ArmMirror.FaceTracking
{
    /// <summary>
    /// Face tracking app, basic view (D-28): the tracker's camera frame (frame ring) mirrored on
    /// screen, the 478 face landmarks from <see cref="FaceReceiver"/> on top, and a status line.
    /// Builds its own UI. Run the tracker with <c>arm-tracker stream --face</c> (<c>--no-mask</c> saves time; the
    /// frame is drawn opaque either way).
    /// Keys: M mirror, H status line.
    /// </summary>
    public class FaceTrackingView : MonoBehaviour
    {
        public FaceReceiver face;
        [Tooltip("Empty or /tmp/armirror.ring uses the platform default (macOS: that path; Windows: %LOCALAPPDATA%\\armirror\\armirror.ring). Any other path must match bridge.ring_path.")]
        public string ringPath = RingPaths.MacDefault;
        public bool mirror = true;
        public bool showStatus = true;
        [Tooltip("Hide the points when no face packet arrived for this long (seconds).")]
        public float hideAfterSeconds = 0.5f;
        public Color pointColor = new Color(0.2f, 1f, 0.4f, 1f);

        public long FrameSeq { get; private set; } = -1;
        public int FaceSeq { get; private set; } = -1;
        public bool FaceVisible { get; private set; }

        FrameRingReader _ring;
        Texture2D _tex;
        Material _opaque;
        RawImage _image;
        AspectRatioFitter _fitter;
        FaceLandmarkGraphic _points;
        Text _status;
        float _nextOpen;
        int _faceVersion;
        int _frames, _faces;
        float _rateTime;
        float _fps, _faceRate;

        void Awake()
        {
            if (face == null) face = GetComponent<FaceReceiver>();
            var canvasGo = new GameObject("FaceCanvas", typeof(Canvas), typeof(CanvasScaler));
            canvasGo.transform.SetParent(transform, false);
            var canvas = canvasGo.GetComponent<Canvas>();
            canvas.renderMode = RenderMode.ScreenSpaceOverlay;
            var scaler = canvasGo.GetComponent<CanvasScaler>();
            scaler.uiScaleMode = CanvasScaler.ScaleMode.ScaleWithScreenSize;
            scaler.referenceResolution = new Vector2(1080, 1920);
            scaler.matchWidthOrHeight = 0.5f;

            var imgGo = new GameObject("CameraImage", typeof(RawImage), typeof(AspectRatioFitter));
            imgGo.transform.SetParent(canvasGo.transform, false);
            _image = imgGo.GetComponent<RawImage>();
            _image.raycastTarget = false;
            _image.color = Color.black;  // until the first frame
            // the ring's alpha may carry the occluder mask: draw the frame opaque regardless
            var opaque = Shader.Find("ArmMirror/UIOpaque");
            if (opaque != null) _image.material = _opaque = new Material(opaque);
            else Debug.LogWarning("FaceTrackingView: shader ArmMirror/UIOpaque missing, frame may look dark");
            _fitter = imgGo.GetComponent<AspectRatioFitter>();
            _fitter.aspectMode = AspectRatioFitter.AspectMode.FitInParent;
            _fitter.aspectRatio = 9f / 16f;

            var ptsGo = new GameObject("FaceLandmarks", typeof(RectTransform), typeof(CanvasRenderer),
                                       typeof(FaceLandmarkGraphic));
            ptsGo.transform.SetParent(imgGo.transform, false);
            var rt = (RectTransform)ptsGo.transform;
            rt.anchorMin = Vector2.zero; rt.anchorMax = Vector2.one;
            rt.offsetMin = rt.offsetMax = Vector2.zero;
            _points = ptsGo.GetComponent<FaceLandmarkGraphic>();
            _points.color = pointColor;
            _points.raycastTarget = false;

            var txtGo = new GameObject("Status", typeof(Text));
            txtGo.transform.SetParent(canvasGo.transform, false);
            _status = txtGo.GetComponent<Text>();
            _status.font = Resources.GetBuiltinResource<Font>("LegacyRuntime.ttf");
            _status.fontSize = 28;
            _status.color = Color.white;
            _status.raycastTarget = false;
            var st = (RectTransform)txtGo.transform;
            st.anchorMin = new Vector2(0, 1); st.anchorMax = new Vector2(1, 1); st.pivot = new Vector2(0, 1);
            st.anchoredPosition = new Vector2(24, -24);
            st.sizeDelta = new Vector2(-48, 200);
        }

        void OnDestroy()
        {
            _ring?.Dispose();
            if (_tex != null) Destroy(_tex);
            if (_opaque != null) Destroy(_opaque);
        }

        void Update()
        {
            var kb = Keyboard.current;
            if (kb != null && kb.mKey.wasPressedThisFrame) mirror = !mirror;
            if (kb != null && kb.hKey.wasPressedThisFrame) showStatus = !showStatus;

            UpdateFrame();
            UpdateFace();
            UpdateStatus();
        }

        void UpdateFrame()
        {
            if (_ring != null && _ring.IsStale()) { _ring.Dispose(); _ring = null; }
            if (_ring == null)
            {
                if (Time.unscaledTime < _nextOpen) return;
                _nextOpen = Time.unscaledTime + 1f;
                _ring = FrameRingReader.TryOpen(RingPaths.Resolve(ringPath));
                if (_ring == null) return;
            }
            if (_tex == null || _tex.width != _ring.Width || _tex.height != _ring.Height)
            {
                if (_tex != null) Destroy(_tex);
                _tex = new Texture2D(_ring.Width, _ring.Height, TextureFormat.RGBA32, false, false)
                {
                    name = "CameraFrame", wrapMode = TextureWrapMode.Clamp, filterMode = FilterMode.Bilinear,
                };
                _image.texture = _tex;
                _image.color = Color.white;
                _fitter.aspectRatio = (float)_ring.Width / _ring.Height;
                FrameSeq = -1;
            }
            if (!_ring.TryRead(-1, _tex.GetRawTextureData<byte>(), out long seq, out _, out _, out _)) return;
            if (seq == FrameSeq) return;
            _tex.Apply(false);
            FrameSeq = seq;
            _frames++;
            // ring row 0 = image top, texture row 0 = bottom: flip v; mirror flips u
            _image.uvRect = mirror ? new Rect(1, 1, -1, -1) : new Rect(0, 1, 1, -1);
        }

        void UpdateFace()
        {
            if (face == null) return;
            bool fresh = face.TryGetLatest(ref _faceVersion, out var pkt, out double age);
            bool visible = pkt != null && pkt.HasFace && age < hideAfterSeconds;
            if (fresh && pkt.HasFace) { FaceSeq = pkt.seq; _faces++; }
            if (fresh || visible != FaceVisible || _lastMirror != mirror)
                _points.SetPoints(visible ? pkt.lm : null, visible ? FacePacket.PointCount : 0, mirror);
            FaceVisible = visible;
            _lastMirror = mirror;
        }

        bool _lastMirror = true;

        void UpdateStatus()
        {
            float now = Time.unscaledTime;
            if (now - _rateTime >= 1f)
            {
                _fps = _frames / (now - _rateTime);
                _faceRate = _faces / (now - _rateTime);
                _frames = _faces = 0;
                _rateTime = now;
            }
            _status.enabled = showStatus;
            if (!showStatus) return;
            string ring = _ring == null ? "waiting for tracker (ring " + RingPaths.Resolve(ringPath) + ")"
                                        : $"camera {_ring.Width}x{_ring.Height}  {_fps:F0} fps";
            string f = face == null ? "no FaceReceiver"
                : face.PacketsReceived == 0 ? $"no face packets on port {face.port} (tracker needs --face)"
                : FaceVisible ? $"face  {_faceRate:F0}/s  seq {FaceSeq}" : "no face";
            _status.text = $"{ring}\n{f}\nM mirror{(mirror ? " (on)" : " (off)")}   H hide";
        }
    }
}
