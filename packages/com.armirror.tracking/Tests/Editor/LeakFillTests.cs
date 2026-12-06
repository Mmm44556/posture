using NUnit.Framework;
using UnityEngine;
using Object = UnityEngine.Object;

namespace ArmMirror.Tests
{
    /// <summary>D-26: the background plate learns only where nobody is.</summary>
    public class LeakFillTests
    {
        const int W = 32, H = 16;

        static Color Read(RenderTexture rt, int x, int y)
        {
            var active = RenderTexture.active;
            RenderTexture.active = rt;
            var t = new Texture2D(W, H, TextureFormat.RGBA32, false, false);
            t.ReadPixels(new Rect(0, 0, W, H), 0, 0);
            t.Apply();
            RenderTexture.active = active;
            var c = t.GetPixel(x, y);
            Object.DestroyImmediate(t);
            return c;
        }

        [Test]
        public void PlateLearnsOnlyWhereNobodyIs()
        {
            var mat = new Material(Shader.Find("Hidden/ArmMirror/PlateUpdate"));
            var cam = new Texture2D(W, H, TextureFormat.RGBA32, false, false) { filterMode = FilterMode.Point };
            var px = new Color32[W * H];
            for (int i = 0; i < px.Length; i++) px[i] = new Color32(200, (byte)(i / W < H / 2 ? 40 : 160), 40, 255);
            cam.SetPixels32(px);  // green: 40 in the bottom rows, 160 in the top rows (orientation)
            cam.Apply();
            // labels 8 x 4: a person (channel 0 = 255) in the right half
            var lab = new Texture2D(8, 4, TextureFormat.RG16, false, true) { filterMode = FilterMode.Bilinear, wrapMode = TextureWrapMode.Clamp };
            var raw = lab.GetRawTextureData<byte>();
            for (int y = 0; y < 4; y++)
                for (int x = 0; x < 8; x++)
                    raw[(y * 8 + x) * 2] = (byte)(x >= 4 ? 255 : 0);
            lab.Apply();
            var a = new RenderTexture(W, H, 0, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB);
            var b = new RenderTexture(W, H, 0, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB);
            try
            {
                var active = RenderTexture.active;
                RenderTexture.active = a; GL.Clear(false, true, Color.clear); RenderTexture.active = active;
                mat.SetTexture("_Labels", lab);
                mat.SetTexture("_Prev", a);
                mat.SetFloat("_Rate", 0.1f);
                Graphics.Blit(cam, b, mat);
                var empty = Read(b, 2, 8);  // left edge: nobody
                var person = Read(b, W - 2, 8);  // right edge: the person
                Assert.AreEqual(1f, empty.a, 0.01f, "seen empty");
                Assert.AreEqual(200f / 255f, empty.r, 0.02f, "first sight copies the frame");
                Assert.AreEqual(0f, person.a, 0.01f, "never empty: not in the plate");
                Assert.AreEqual(40f / 255f, Read(b, 2, 1).g, 0.02f, "bottom stays bottom");
                Assert.AreEqual(160f / 255f, Read(b, 2, H - 2).g, 0.02f, "top stays top");

                // second frame, another colour: the empty part moves only by the rate
                for (int i = 0; i < px.Length; i++) px[i] = new Color32(0, 40, 40, 255);
                cam.SetPixels32(px);
                cam.Apply();
                mat.SetTexture("_Prev", b);
                Graphics.Blit(cam, a, mat);
                float want = Mathf.LinearToGammaSpace(0.9f * Mathf.GammaToLinearSpace(200f / 255f));  // blended in linear
                Assert.AreEqual(want, Read(a, 2, 8).r, 0.02f, "exponential average");
            }
            finally
            {
                RenderTexture.active = null;
                a.Release(); b.Release();
                Object.DestroyImmediate(a); Object.DestroyImmediate(b);
                Object.DestroyImmediate(cam); Object.DestroyImmediate(lab); Object.DestroyImmediate(mat);
            }
        }
    }
}
