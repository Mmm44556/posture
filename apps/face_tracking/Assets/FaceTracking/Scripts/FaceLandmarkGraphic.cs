using UnityEngine;
using UnityEngine.UI;

namespace ArmMirror.FaceTracking
{
    /// <summary>
    /// Draws face landmarks as small squares over its RectTransform. Points are normalised
    /// unmirrored image coordinates (x right, y down, 0..1), the rect covers the image.
    /// </summary>
    [RequireComponent(typeof(CanvasRenderer))]
    public class FaceLandmarkGraphic : MaskableGraphic
    {
        [Tooltip("Square size in canvas pixels.")]
        public float dotSize = 4f;

        float[] _xy = new float[0];
        int _count;
        bool _mirror = true;

        /// <summary>Show <paramref name="count"/> points from flat [x, y] (null or 0 hides).</summary>
        public void SetPoints(float[] xy, int count, bool mirror)
        {
            if (xy == null) count = 0;
            if (_xy.Length < count * 2) _xy = new float[count * 2];
            if (count > 0) System.Array.Copy(xy, _xy, count * 2);
            _count = count;
            _mirror = mirror;
            SetVerticesDirty();
        }

        /// <summary>Normalised unmirrored image point (x right, y down) -> local position in
        /// <paramref name="r"/> (y up), mirrored horizontally if asked.</summary>
        public static Vector2 MapPoint(float u, float v, Rect r, bool mirror)
        {
            if (mirror) u = 1f - u;
            return new Vector2(r.xMin + u * r.width, r.yMax - v * r.height);
        }

        protected override void OnPopulateMesh(VertexHelper vh)
        {
            vh.Clear();
            var r = rectTransform.rect;
            float h = dotSize * 0.5f;
            var c = (Color32)color;
            for (int i = 0; i < _count; i++)
            {
                var p = MapPoint(_xy[2 * i], _xy[2 * i + 1], r, _mirror);
                int k = vh.currentVertCount;
                vh.AddVert(new Vector3(p.x - h, p.y - h), c, Vector2.zero);
                vh.AddVert(new Vector3(p.x - h, p.y + h), c, Vector2.zero);
                vh.AddVert(new Vector3(p.x + h, p.y + h), c, Vector2.zero);
                vh.AddVert(new Vector3(p.x + h, p.y - h), c, Vector2.zero);
                vh.AddTriangle(k, k + 1, k + 2);
                vh.AddTriangle(k + 2, k + 3, k);
            }
        }
    }
}
