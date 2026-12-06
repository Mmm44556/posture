using System.Collections.Generic;

namespace ArmMirror
{
    /// <summary>A menu tile in normalised DISPLAY coordinates (x right, y down, after the mirror).</summary>
    public struct Tile
    {
        public string id;
        public float x0, y0, x1, y1;

        public Tile(string id, float x0, float y0, float x1, float y1)
        {
            this.id = id; this.x0 = x0; this.y0 = y0; this.x1 = x1; this.y1 = y1;
        }

        public bool Contains(float x, float y) => x0 <= x && x <= x1 && y0 <= y && y <= y1;

        /// <summary>Tiles stacked down the left or right edge (Python column_tiles).</summary>
        public static List<Tile> Column(IList<string> ids, bool left, float width = 0.13f,
                                        float height = 0.11f, float gap = 0.02f, float top = 0.12f,
                                        float margin = 0.02f)
        {
            float x0 = left ? margin : 1f - margin - width;
            var t = new List<Tile>();
            for (int i = 0; i < ids.Count; i++)
            {
                float y0 = top + i * (height + gap);
                t.Add(new Tile(ids[i], x0, y0, x0 + width, y0 + height));
            }
            return t;
        }
    }

    /// <summary>
    /// Dwell-to-confirm selection, a port of Python <c>tryon.gestures.DwellSelector</c> (D-24).
    /// A hand that stays on a tile for <see cref="DwellMs"/> triggers it once; it must leave the
    /// tile before it can trigger again; passing through does not trigger; hands count only while
    /// the person faces the camera; dropouts shorter than <see cref="GraceMs"/> are tolerated.
    /// Hands come from the pose packet: unmirrored image coordinates, mirrored here when the
    /// display is.
    /// </summary>
    public sealed class DwellSelector
    {
        public readonly List<Tile> Tiles;
        public double DwellMs, GraceMs;
        /// <summary>Tile being dwelt on (for the progress bar), or null.</summary>
        public string ProgressId { get; private set; }
        /// <summary>0..1 dwell progress of <see cref="ProgressId"/> (0 after it fired).</summary>
        public float Progress { get; private set; }

        string _tile;
        double _start, _lastSeen;
        bool _fired;

        public DwellSelector(IEnumerable<Tile> tiles, double dwellMs = 1000, double graceMs = 150)
        {
            Tiles = new List<Tile>(tiles);
            DwellMs = dwellMs; GraceMs = graceMs;
            Reset();
        }

        public void Reset()
        {
            _tile = null; _start = 0; _lastSeen = 0; _fired = false;
            ProgressId = null; Progress = 0f;
        }

        string Hit(float[] hands, bool mirror)
        {
            string first = null;
            for (int h = 0; h + 1 < hands.Length; h += 2)
            {
                float x = mirror ? 1f - hands[h] : hands[h], y = hands[h + 1];
                foreach (var t in Tiles)
                {
                    if (!t.Contains(x, y)) continue;
                    if (t.id == _tile) return _tile;  // stay with the current tile
                    if (first == null) first = t.id;
                }
            }
            return first;
        }

        /// <summary>One frame: returns the tile id that fires now, or null.</summary>
        public string Update(float[] hands, bool facing, bool mirror, double tMs)
        {
            string hit = hands != null && facing ? Hit(hands, mirror) : null;
            if (hit == null)
            {
                if (_tile != null && tMs - _lastSeen > GraceMs) Reset();
                return null;
            }
            if (hit != _tile) { _tile = hit; _start = tMs; _fired = false; }
            _lastSeen = tMs;
            double frac = System.Math.Min(1.0, (tMs - _start) / DwellMs);
            ProgressId = hit;
            Progress = _fired ? 0f : (float)frac;
            if (!_fired && frac >= 1.0)
            {
                _fired = true;
                Progress = 0f;
                return hit;
            }
            return null;
        }
    }
}
