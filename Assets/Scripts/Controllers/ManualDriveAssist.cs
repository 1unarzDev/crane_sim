using System;
using UnityEngine;

namespace Sim.Controllers {
    /// <summary>
    /// Keyboard driving in the window with the twin's real asymmetries taken out, when no stack takes the keys
    /// (OmniXController): the keys become a body velocity request (forward, lateral, yaw) scaled by the card's
    /// envelope, tracked by the player's one velocity loop (BodyVelocityTracker, the one ROS cmd_vel uses) with
    /// gains for a person and every axis held while driven, so holding forward goes straight. Runs, workers and
    /// benchmarks start with it off. The plant, the cards and the ROS path are untouched.
    /// </summary>
    internal sealed class ManualDriveAssist {
        // Normalized by the envelope per axis: feed-forward near full effort at full request, proportional on the
        // error, and an integral that removes a steady crab or yaw the asymmetry leaves.
        internal static readonly BodyVelocityTracker.Gains KeyGains = new() {
            LinearFeedForward = 0.9f, LinearKp = 1.0f, LinearKi = 0.6f,
            YawFeedForward = 0.8f, YawKp = 1.5f, YawKi = 0.8f,
            IntegralLimit = 0.3f, HoldIdleAxes = true
        };

        internal readonly BodyVelocityTracker Tracker;
        internal Vector3 Envelope => Tracker.Scale;

        internal ManualDriveAssist(Vector3 envelope) {
            Tracker = new BodyVelocityTracker(new Vector3(Mathf.Max(0.05f, envelope.x), Mathf.Max(0.05f, envelope.y),
                Mathf.Max(0.05f, envelope.z)), KeyGains);
        }

        internal void Reset() => Tracker.Reset();

        /// <summary>The keys (OmniXController's linear x right / y forward, angular z = -yaw) as a body
        /// velocity request in ROS FLU (forward, lateral left, yaw counter-clockwise).</summary>
        internal Vector3 Request(Vector2 linearInput, float angularInput) => KeyRequest(linearInput, angularInput,
            Envelope);

        internal static Vector3 KeyRequest(Vector2 linearInput, float angularInput, Vector3 envelope) => new(
            Mathf.Clamp(linearInput.y, -1f, 1f) * envelope.x,
            -Mathf.Clamp(linearInput.x, -1f, 1f) * envelope.y,
            -Mathf.Clamp(angularInput, -1f, 1f) * envelope.z);

        internal Vector3 Effort(Vector3 request, Vector3 measured, float dt) => Tracker.Effort(request, measured, dt);

        /// <summary>On for a person at the window; off in batch mode, workers, benchmarks, or with
        /// --crane-manual-assist off (on forces it).</summary>
        internal static bool DefaultOn(string[] args, bool batchMode) {
            int i = Array.IndexOf(args, "--crane-manual-assist");
            if (i >= 0 && i + 1 < args.Length) {
                if (args[i + 1] == "on") return true;
                if (args[i + 1] == "off") return false;
            }
            return !batchMode && Array.IndexOf(args, "--crane-worker") < 0 &&
                   Array.IndexOf(args, "--crane-benchmark") < 0;
        }
    }
}
