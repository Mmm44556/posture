using System.Collections.Generic;

namespace ArmMirror
{
    /// <summary>
    /// What one character wears (D-25): slots top, bottom, full (one-piece suit / dress, replaces
    /// top + bottom) and footwear. Pure state, no Unity objects; <see cref="DressingRoom"/> shows it.
    /// </summary>
    public sealed class Dressing
    {
        public const string Top = "top", Bottom = "bottom", Full = "full", Footwear = "footwear";
        public static readonly string[] Slots = { Footwear, Bottom, Top, Full };

        /// <summary>Slot of a MakeHuman clothes item, from its name.</summary>
        public static string SlotOf(string item)
        {
            var s = item.ToLowerInvariant();
            if (s.Contains("shoe") || s.Contains("boot")) return Footwear;
            if (s.Contains("suit") || s.Contains("dress") || s.Contains("overall")) return Full;
            foreach (var k in new[] { "short", "pant", "jean", "skirt", "trouser", "legging" })
                if (s.Contains(k)) return Bottom;
            return Top;
        }

        /// <summary>Items per slot, in catalogue order.</summary>
        public readonly Dictionary<string, List<string>> BySlot = new Dictionary<string, List<string>>();
        public readonly Dictionary<string, string> Worn = new Dictionary<string, string>();
        readonly Dictionary<string, string> _slot = new Dictionary<string, string>();

        public Dressing(IEnumerable<string> items)
        {
            foreach (var s in Slots) { BySlot[s] = new List<string>(); Worn[s] = null; }
            foreach (var i in items)
            {
                if (_slot.ContainsKey(i)) continue;
                _slot[i] = SlotOf(i);
                BySlot[_slot[i]].Add(i);
            }
        }

        public bool Has(string item) => _slot.ContainsKey(item);
        public bool IsWorn(string item) => _slot.TryGetValue(item, out var s) && Worn[s] == item;

        /// <summary>Worn items, innermost first.</summary>
        public List<string> Outfit
        {
            get
            {
                var r = new List<string>();
                foreach (var s in Slots) if (Worn[s] != null) r.Add(Worn[s]);
                return r;
            }
        }

        /// <summary>Wear exactly these items (a look).</summary>
        public void WearOnly(IEnumerable<string> items)
        {
            foreach (var s in Slots) Worn[s] = null;
            foreach (var i in items) Wear(i, fill: false);
        }

        /// <summary>
        /// Wear one item. A full piece takes off top and bottom; a top or bottom takes off a full
        /// piece and, with <paramref name="fill"/>, puts on the first item of the other half so
        /// nobody is left half dressed. Returns true if anything changed.
        /// </summary>
        public bool Wear(string item, bool fill = true)
        {
            var slot = _slot[item];
            if (Worn[slot] == item) return false;
            Worn[slot] = item;
            if (slot == Full) { Worn[Top] = null; Worn[Bottom] = null; }
            else if (slot == Top || slot == Bottom)
            {
                bool hadFull = Worn[Full] != null;
                Worn[Full] = null;
                var other = slot == Top ? Bottom : Top;
                if (fill && hadFull && Worn[other] == null && BySlot[other].Count > 0) Worn[other] = BySlot[other][0];
            }
            return true;
        }

        /// <summary>
        /// Next item for a body part. "top" cycles tops then full pieces, "bottom" cycles bottoms,
        /// "footwear" shoes. Returns the item put on, or null if there is nothing to cycle.
        /// </summary>
        public string Cycle(string part, int step = 1)
        {
            var list = new List<string>(BySlot[part]);
            if (part == Top) list.AddRange(BySlot[Full]);
            if (list.Count == 0) return null;
            string cur = part == Top ? (Worn[Top] ?? Worn[Full]) : Worn[part];
            int i = cur != null ? list.IndexOf(cur) : -1;
            if (i < 0) i = step > 0 ? -1 : 0;
            int n = list.Count;
            var next = list[((i + step) % n + n) % n];
            Wear(next);
            return next;
        }
    }
}
