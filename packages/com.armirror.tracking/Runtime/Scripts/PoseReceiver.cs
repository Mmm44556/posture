using System;
using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using UnityEngine;
using Debug = UnityEngine.Debug;

namespace ArmMirror
{
    /// <summary>
    /// Receives pose datagrams from Python (arm-tracker stream) on 127.0.0.1 in a background
    /// thread and keeps only the newest packet. Main thread reads it with <see cref="TryGetLatest"/>.
    /// </summary>
    public class PoseReceiver : MonoBehaviour
    {
        [Tooltip("UDP port; must match Python's bridge.port (default 50555).")]
        public int port = 50555;

        public int PacketsReceived => _received;
        public int ParseErrors => _errors;
        public int LastSeq { get; private set; } = -1;

        readonly object _lock = new object();
        readonly Stopwatch _clock = Stopwatch.StartNew();
        UdpClient _udp;
        Thread _thread;
        volatile bool _running;
        int _received, _errors;
        PosePacket _latest;
        double _latestArrival;
        int _version;

        void OnEnable()
        {
            try
            {
                _udp = new UdpClient(new IPEndPoint(IPAddress.Loopback, port));
            }
            catch (SocketException e)
            {
                Debug.LogError($"[PoseReceiver] cannot bind 127.0.0.1:{port}: {e.Message}");
                enabled = false;
                return;
            }
            _udp.Client.ReceiveTimeout = 200;
            _running = true;
            _thread = new Thread(Loop) { IsBackground = true, Name = "PoseReceiver" };
            _thread.Start();
            Debug.Log($"[PoseReceiver] listening on 127.0.0.1:{port}");
        }

        void OnDisable()
        {
            _running = false;
            _udp?.Close();
            _thread?.Join(500);
            _udp = null;
            _thread = null;
        }

        void Loop()
        {
            var from = new IPEndPoint(IPAddress.Any, 0);
            while (_running)
            {
                byte[] data;
                try
                {
                    data = _udp.Receive(ref from);
                }
                catch (SocketException) { continue; }        // timeout: check _running again
                catch (ObjectDisposedException) { break; }   // closed in OnDisable

                PosePacket pkt = null;
                try { pkt = JsonUtility.FromJson<PosePacket>(Encoding.UTF8.GetString(data)); }
                catch (Exception) { }
                if (pkt == null || pkt.v != PosePacket.ProtocolVersion)
                {
                    Interlocked.Increment(ref _errors);
                    continue;
                }
                Interlocked.Increment(ref _received);
                double now = _clock.Elapsed.TotalSeconds;
                lock (_lock)
                {
                    // UDP may reorder: drop older frames, unless the sender restarted (seq went
                    // back a lot) or the stream paused.
                    bool newer = _latest == null || pkt.seq > _latest.seq
                                 || pkt.seq < _latest.seq - 300 || now - _latestArrival > 1.0;
                    if (!newer) continue;
                    _latest = pkt;
                    _latestArrival = now;
                    _version++;
                }
            }
        }

        /// <summary>
        /// Newest packet and its age in seconds. Returns true only if it is newer than the
        /// caller's <paramref name="version"/> (which is then updated).
        /// </summary>
        public bool TryGetLatest(ref int version, out PosePacket packet, out double ageSeconds)
        {
            lock (_lock)
            {
                packet = _latest;
                ageSeconds = _latest == null ? double.PositiveInfinity
                                             : _clock.Elapsed.TotalSeconds - _latestArrival;
                if (_latest == null || _version == version) return false;
                version = _version;
                LastSeq = _latest.seq;
                return true;
            }
        }
    }
}
