using System;
using System.IO;
using System.IO.MemoryMappedFiles;
using System.Text;
using System.Threading;
using Unity.Collections;
using Unity.Collections.LowLevel.Unsafe;

namespace ArmMirror
{
    /// <summary>
    /// Reads the file-backed frame ring written by Python (arm.core.frame_mmap, v1). Opens the
    /// file with MemoryMappedFile.CreateFromFile (named mappings do not work on macOS).
    /// Each slot: 64-byte header (gen u64, seq i64, t f64, flags u32) + RGBA pixels, row 0 = top
    /// of the image, unmirrored. A slot is copied only if its generation is even and unchanged.
    /// D-26: when the header has a label size (offsets 64/68), each slot's pixels are followed
    /// by label_w*label_h*2 bytes (person, clothes probability x255), valid when FlagLabels is set.
    /// </summary>
    public sealed unsafe class FrameRingReader : IDisposable
    {
        public const int HeaderBytes = 256, SlotHeaderBytes = 64, Version = 1, Channels = 4;
        public const uint FlagMask = 1, FlagLabels = 2;
        static readonly byte[] Magic = Encoding.ASCII.GetBytes("ARMRING\0");

        public string Path { get; }
        public int Width { get; private set; }
        public int Height { get; private set; }
        public int Slots { get; private set; }
        public long FrameBytes { get; private set; }
        public int LabelWidth { get; private set; }
        public int LabelHeight { get; private set; }
        public long LabelBytes => (long)LabelWidth * LabelHeight * 2;

        MemoryMappedFile _mmf;
        MemoryMappedViewAccessor _view;
        byte* _base;
        long _slotBytes, _fileBytes;
        uint _writerPid;

        FrameRingReader(string path) { Path = path; }

        /// <summary>Open and validate the ring; null if the file is missing or not a ring yet.</summary>
        public static FrameRingReader TryOpen(string path)
        {
            if (!File.Exists(path)) return null;
            var r = new FrameRingReader(path);
            try
            {
                var fs = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite);
                r._fileBytes = fs.Length;
                if (r._fileBytes < HeaderBytes) { fs.Dispose(); return null; }
                r._mmf = MemoryMappedFile.CreateFromFile(fs, null, 0, MemoryMappedFileAccess.Read,
                                                         HandleInheritability.None, false);
                r._view = r._mmf.CreateViewAccessor(0, 0, MemoryMappedFileAccess.Read);
                byte* p = null;
                r._view.SafeMemoryMappedViewHandle.AcquirePointer(ref p);
                r._base = p + r._view.PointerOffset;
                if (!r.ParseHeader()) { r.Dispose(); return null; }
                return r;
            }
            catch (IOException) { r.Dispose(); return null; }
            catch (UnauthorizedAccessException) { r.Dispose(); return null; }
        }

        bool ParseHeader()
        {
            for (int i = 0; i < Magic.Length; i++) if (_base[i] != Magic[i]) return false;
            if (U32(8) != Version || U32(24) != Channels || U32(28) != HeaderBytes) return false;
            Slots = (int)U32(12);
            Width = (int)U32(16);
            Height = (int)U32(20);
            _slotBytes = (long)*(ulong*)(_base + 32);
            FrameBytes = (long)*(ulong*)(_base + 40);
            LabelWidth = (int)U32(64);
            LabelHeight = (int)U32(68);
            _writerPid = U32(60);
            return Slots > 0 && FrameBytes == (long)Width * Height * Channels
                   && SlotHeaderBytes + FrameBytes + LabelBytes <= _slotBytes
                   && HeaderBytes + Slots * _slotBytes <= _fileBytes;
        }

        uint U32(int off) => *(uint*)(_base + off);

        /// <summary>True when the writer recreated the file (another layout or another writer
        /// process): reopen. The writer resizes the file before it writes the new header, so a
        /// reader opened in between sees the old header at the new size; the header checks below
        /// (stride, label size, writer pid) catch that on the next call.</summary>
        public bool IsStale()
        {
            try
            {
                var len = new FileInfo(Path).Length;
                if (len != _fileBytes) return true;  // check first: the mapping may be shorter now
                return U32(16) != Width || U32(20) != Height || U32(12) != Slots
                       || *(ulong*)(_base + 32) != (ulong)_slotBytes
                       || U32(64) != LabelWidth || U32(68) != LabelHeight || U32(60) != _writerPid;
            }
            catch (IOException) { return true; }
        }

        byte* Slot(int i) => _base + HeaderBytes + i * _slotBytes;
        static long Gen(byte* slot) => Volatile.Read(ref *(long*)slot);
        static long Seq(byte* slot) => Volatile.Read(ref *(long*)(slot + 8));

        /// <summary>
        /// Copy a stable frame into <paramref name="dst"/> (FrameBytes long): the slot with
        /// <paramref name="wantSeq"/> if it is there, else the newest. Returns false if none.
        /// </summary>
        public bool TryRead(long wantSeq, NativeArray<byte> dst, out long seq, out double t,
                            out uint flags, out bool matched)
            => TryRead(wantSeq, dst, default, out seq, out t, out flags, out matched);

        /// <summary>As above; also copies the slot's label plane into <paramref name="labels"/>
        /// (LabelBytes long) when it is created and the slot has FlagLabels.</summary>
        public bool TryRead(long wantSeq, NativeArray<byte> dst, NativeArray<byte> labels, out long seq,
                            out double t, out uint flags, out bool matched)
        {
            seq = -1; t = 0; flags = 0; matched = false;
            if (dst.Length < FrameBytes) throw new ArgumentException("destination too small");
            int pick = -1;
            long best = -1;
            for (int i = 0; i < Slots; i++)
            {
                long s = Seq(Slot(i));
                if (s < 0 || (Gen(Slot(i)) & 1) != 0) continue;
                if (wantSeq >= 0 && s == wantSeq) { pick = i; matched = true; break; }
                if (s > best) { best = s; pick = i; }
            }
            if (pick < 0) return false;
            byte* slot = Slot(pick);
            long g1 = Gen(slot);
            if ((g1 & 1) != 0) return false;
            Thread.MemoryBarrier();
            seq = *(long*)(slot + 8);
            t = *(double*)(slot + 16);
            flags = *(uint*)(slot + 24);
            UnsafeUtility.MemCpy(dst.GetUnsafePtr(), slot + SlotHeaderBytes, FrameBytes);
            if ((flags & FlagLabels) != 0 && labels.IsCreated && LabelBytes > 0 && labels.Length >= LabelBytes)
                UnsafeUtility.MemCpy(labels.GetUnsafePtr(), slot + SlotHeaderBytes + FrameBytes, LabelBytes);
            Thread.MemoryBarrier();
            if (Gen(slot) != g1) { matched = false; return false; }  // overwritten mid-copy
            return true;
        }

        public void Dispose()
        {
            if (_view != null)
            {
                if (_base != null) _view.SafeMemoryMappedViewHandle.ReleasePointer();
                _view.Dispose();
            }
            _mmf?.Dispose();
            _view = null;
            _mmf = null;
            _base = null;
        }
    }
}
