using UnityEngine;
using UnityEngine.InputSystem;
using UnityEngine.UI;

namespace ArmMirror
{
    /// <summary>
    /// Final display (M4): the scene camera renders unmirrored into a RenderTexture sized like
    /// the camera image; a full-screen RawImage shows it, mirrored by a UV flip (uvRect) when
    /// <see cref="mirror"/> is on. This is the only place mirroring happens. Key M toggles it.
    /// </summary>
    [DefaultExecutionOrder(200)]
    public class MirrorDisplay : MonoBehaviour
    {
        public PoseApplier applier;
        public CameraBackground background;
        public Camera sceneCamera;
        public bool mirror = true;

        public RenderTexture Target => _rt;
        public RawImage Image => _image;

        RenderTexture _rt;
        RawImage _image;
        AspectRatioFitter _fitter;

        void Awake()
        {
            if (sceneCamera == null) sceneCamera = Camera.main;
            var canvasGo = new GameObject("MirrorCanvas", typeof(Canvas));
            canvasGo.transform.SetParent(transform, false);
            var canvas = canvasGo.GetComponent<Canvas>();
            canvas.renderMode = RenderMode.ScreenSpaceOverlay;
            canvas.sortingOrder = -100;  // HUD canvases go above
            var imgGo = new GameObject("MirrorImage", typeof(RawImage), typeof(AspectRatioFitter));
            imgGo.transform.SetParent(canvasGo.transform, false);
            _image = imgGo.GetComponent<RawImage>();
            _image.raycastTarget = false;
            _image.enabled = false;
            _fitter = imgGo.GetComponent<AspectRatioFitter>();
            _fitter.aspectMode = AspectRatioFitter.AspectMode.FitInParent;
        }

        void OnDestroy()
        {
            if (sceneCamera != null) sceneCamera.targetTexture = null;
            if (_rt != null) _rt.Release();
        }

        void LateUpdate()
        {
            var kb = Keyboard.current;
            if (kb != null && kb.mKey.wasPressedThisFrame) mirror = !mirror;

            int w = 0, h = 0;
            if (applier != null && applier.LastCamera != null)
            {
                w = (int)applier.LastCamera[0];
                h = (int)applier.LastCamera[1];
            }
            else if (background != null && background.Texture != null)
            {
                w = background.Texture.width;
                h = background.Texture.height;
            }
            if (w <= 0 || h <= 0) return;  // nothing from Python yet: camera draws to screen

            if (_rt == null || _rt.width != w || _rt.height != h)
            {
                if (_rt != null) { sceneCamera.targetTexture = null; _rt.Release(); }
                _rt = new RenderTexture(w, h, 24) { name = "MirrorTarget", antiAliasing = 4 };
                _rt.Create();
                sceneCamera.targetTexture = _rt;
                sceneCamera.rect = new Rect(0, 0, 1, 1);
                _image.texture = _rt;
                _fitter.aspectRatio = (float)w / h;
                _image.enabled = true;
            }
            _image.uvRect = mirror ? new Rect(1, 0, -1, 1) : new Rect(0, 0, 1, 1);
        }
    }
}
