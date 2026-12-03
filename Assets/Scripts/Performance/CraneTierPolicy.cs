using System;

namespace Sim.Performance {
    /// <summary>
    /// How auto picks a render tier without ever benchmarking on the boot path. A device with no
    /// cached result starts on a tier from its GPU (dedicated VRAM; integrated or software GPUs
    /// start lowest). Each auto session then measures the tier it is on, once, after a long warm-up
    /// so first-use shader compiles never count, and decides the next boot's tier: a failure steps
    /// down and records the failed tier as a ceiling, a pass with headroom probes one tier up (never
    /// to or above a ceiling), anything else settles. A session never swaps tiers for the
    /// measurement. Tiers only change render cost: water simulation and physics are the same in all.
    /// </summary>
    public static class CraneTierPolicy {
        /// <summary>An auto tier is probed upward only when the current one ran uncapped at this
        /// multiple of the higher tier's frame cap.</summary>
        public const double ProbeHeadroom = 1.5;

        /// <summary>The first tier for a device: its index in <paramref name="tiers"/> (highest
        /// first). <paramref name="vramMb"/> is SystemInfo.graphicsMemorySize.</summary>
        public static int StartTier(string[] tiers, string vendor, string device, int vramMb) {
            int lowest = tiers.Length - 1;
            if (IsIntegratedOrSoftware(vendor, device)) return lowest;
            if (vramMb > 0 && vramMb < 3500) return lowest;
            if (vramMb > 0 && vramMb < 7000) return Math.Min(1, lowest);
            return 0;
        }

        /// <summary>Intel and AMD APU graphics, Apple-style unified parts, and Mesa's CPU renderers.
        /// Their reported memory is shared system memory, so VRAM says nothing about them.</summary>
        public static bool IsIntegratedOrSoftware(string vendor, string device) {
            string v = (vendor ?? "").ToLowerInvariant();
            string d = (device ?? "").ToLowerInvariant();
            if (d.Contains("llvmpipe") || d.Contains("softpipe") || d.Contains("lavapipe") ||
                d.Contains("swiftshader") || d.Contains("software")) return true;
            if (v.Contains("intel") || d.Contains("intel")) return !d.Contains("arc");
            // not "ati": it is inside "nvidia corporation"
            bool amd = v.Contains("amd") || v.Contains("advanced micro") || d.Contains("amd") || d.Contains("radeon");
            if (!amd) return false;
            // AMD APUs report as "AMD Radeon Graphics", "Radeon Vega N", or by Mesa codename.
            string[] apu = { "radeon graphics", "radeon(tm) graphics", "vega 3", "vega 6", "vega 7",
                "vega 8", "vega 10", "vega 11", "renoir", "cezanne", "rembrandt", "phoenix",
                "barcelo", "lucienne", "picasso", "raven", "vangogh", "van gogh", "mendocino",
                "hawk point", "strix", "780m", "760m", "740m", "680m", "660m", "610m" };
            foreach (string name in apu)
                if (d.Contains(name)) return true;
            return false;
        }

        public struct Decision {
            public int Next;          // the tier the next boot starts on
            public int Ceiling;       // the highest-quality tier known to fail on this device, -1 none
            public bool Settled;      // later boots stop measuring
            public string Why;
        }

        /// <summary>The next boot's tier after one measurement of <paramref name="current"/>.
        /// <paramref name="caps"/> are the tiers' frame caps (highest tier first).</summary>
        public static Decision Next(int current, bool passed, double uncappedFps, int ceiling, int[] caps) {
            int lowest = caps.Length - 1;
            if (!passed) {
                bool bottom = current >= lowest;
                return new Decision {
                    Next = Math.Min(current + 1, lowest), Ceiling = current, Settled = bottom,
                    Why = bottom ? "fails, already the lowest tier" : "fails; one tier down next boot"
                };
            }
            int higher = current - 1;
            bool blocked = higher < 0 || (ceiling >= 0 && higher <= ceiling);
            if (!blocked && uncappedFps >= ProbeHeadroom * caps[higher])
                return new Decision {
                    Next = higher, Ceiling = ceiling, Settled = false,
                    Why = $"passes with headroom ({uncappedFps:F0} fps uncapped); trying one tier up next boot"
                };
            return new Decision {
                Next = current, Ceiling = ceiling, Settled = true,
                Why = blocked ? "passes; the tier above is known to fail or none exists" : "passes"
            };
        }
    }
}
