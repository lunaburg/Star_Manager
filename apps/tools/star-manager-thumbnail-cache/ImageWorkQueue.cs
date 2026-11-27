using System;
using System.Collections.Generic;

namespace StarManager.ThumbnailCache
{
    // Main-thread demand is timestamped. A worker never touches a Unity object.
    internal sealed class ImageWorkQueue
    {
        internal sealed class Ticket
        {
            internal string Key, Path;
            internal long Demand;
            internal bool Visible;
        }
        private readonly object gate = new object();
        private readonly Dictionary<string, Ticket> pending = new Dictionary<string, Ticket>(StringComparer.Ordinal);
        private readonly Dictionary<string, Ticket> inFlight = new Dictionary<string, Ticket>(StringComparer.Ordinal);
        internal void Enqueue(string key, string path, long demand, bool visible, int limit)
        {
            lock (gate)
            {
                Ticket existing;
                if (pending.TryGetValue(key, out existing) || inFlight.TryGetValue(key, out existing))
                {
                    existing.Demand = Math.Max(existing.Demand, demand);
                    existing.Visible |= visible;
                    return;
                }
                if (pending.Count >= limit)
                {
                    Ticket oldest = null;
                    foreach (Ticket candidate in pending.Values)
                        if (oldest == null || (!candidate.Visible && oldest.Visible)
                            || (candidate.Visible == oldest.Visible && candidate.Demand < oldest.Demand)) oldest = candidate;
                    if (!visible && oldest != null && oldest.Visible) return;
                    if (oldest != null) pending.Remove(oldest.Key);
                }
                pending.Add(key, new Ticket { Key = key, Path = path, Demand = demand, Visible = visible });
            }
        }
        internal Ticket Take(long minimumDemand)
        {
            lock (gate)
            {
                Ticket best = null;
                var stale = new List<string>();
                foreach (Ticket ticket in pending.Values)
                {
                    if (ticket.Demand < minimumDemand) { stale.Add(ticket.Key); continue; }
                    if (best == null || (ticket.Visible && !best.Visible)
                        || (ticket.Visible == best.Visible && ticket.Demand > best.Demand)) best = ticket;
                }
                foreach (string key in stale) pending.Remove(key);
                if (best != null)
                {
                    pending.Remove(best.Key);
                    inFlight.Add(best.Key, best);
                }
                return best;
            }
        }
        internal bool IsCurrent(Ticket ticket, long minimumDemand)
        {
            lock (gate)
            {
                Ticket current;
                return inFlight.TryGetValue(ticket.Key, out current) && ReferenceEquals(current, ticket) && current.Demand >= minimumDemand;
            }
        }
        internal void Complete(string key) { lock (gate) inFlight.Remove(key); }
        internal void Clear() { lock (gate) { pending.Clear(); inFlight.Clear(); } }
    }
}
