using UnityEngine;

namespace Sim.Controllers {
    /// <summary>
    /// The one body-velocity loop of the omni boat in the player: per axis a feed-forward on the request plus a
    /// proportional term on the error, with an integral on the linear axes (and on yaw when YawKi is set), each
    /// normalized by that axis's scale and saturated to [-1, 1] effort. ROS cmd_vel (ROSOmniXCommand) and the
    /// window keys (ManualDriveAssist) both drive through it, with their own gains.
    /// HoldIdleAxes: an axis with no request is still held at zero while the boat is driven at all (a person
    /// holding forward wants no crab or turn); off, an idle axis's integral resets, as the ROS loop always did.
    /// </summary>
    internal sealed class BodyVelocityTracker {
        internal struct Gains {
            public float LinearFeedForward, YawFeedForward, LinearKp, YawKp, LinearKi, YawKi, IntegralLimit;
            public bool HoldIdleAxes;
        }

        internal Vector3 Scale;             // forward, lateral [m/s], yaw [rad/s] at full effort
        internal Gains G;
        private float forwardI, lateralI, yawI, previousForward, previousLateral, previousYaw;

        internal BodyVelocityTracker(Vector3 scale, Gains gains) {
            Scale = new Vector3(Mathf.Max(0.0001f, scale.x), Mathf.Max(0.0001f, scale.y), Mathf.Max(0.0001f, scale.z));
            G = gains;
        }

        internal void Reset() {
            forwardI = lateralI = yawI = 0f;
            previousForward = previousLateral = previousYaw = 0f;
        }

        /// <summary>Normalized efforts (forward, lateral, yaw) for a request against the measured FLU body
        /// velocity; dt is the physics step.</summary>
        internal Vector3 Effort(Vector3 request, Vector3 measured, float dt) {
            bool driven = request.sqrMagnitude > 1e-8f;
            Integrate(ref forwardI, ref previousForward, request.x, measured.x, Scale.x, G.LinearKi, driven, dt);
            Integrate(ref lateralI, ref previousLateral, request.y, measured.y, Scale.y, G.LinearKi, driven, dt);
            float forward = Mathf.Clamp(ROSOmniXCommand.CalculateNormalizedLinearEffort(request.x, measured.x,
                Scale.x, G.LinearFeedForward, G.LinearKp) + forwardI, -1f, 1f);
            float lateral = Mathf.Clamp(ROSOmniXCommand.CalculateNormalizedLinearEffort(request.y, measured.y,
                Scale.y, G.LinearFeedForward, G.LinearKp) + lateralI, -1f, 1f);
            float yaw = ROSOmniXCommand.CalculateNormalizedYawEffort(request.z, measured.z, Scale.z,
                G.YawFeedForward, G.YawKp);
            if (G.YawKi > 0f) {
                Integrate(ref yawI, ref previousYaw, request.z, measured.z, Scale.z, G.YawKi, driven, dt);
                yaw = Mathf.Clamp(yaw + yawI, -1f, 1f);
            }
            return new Vector3(forward, lateral, yaw);
        }

        private void Integrate(ref float integral, ref float previous, float request, float measured, float scale,
            float ki, bool driven, float dt) {
            if (!G.HoldIdleAxes) {
                ROSOmniXCommand.UpdateNormalizedLinearIntegral(request, measured, scale, ki, G.IntegralLimit, dt,
                    ref integral, ref previous);
                return;
            }
            if (!driven || request * previous < 0f) integral = 0f;
            else integral = Mathf.Clamp(integral + ki * (request - measured) / scale * Mathf.Max(0f, dt),
                -Mathf.Abs(G.IntegralLimit), Mathf.Abs(G.IntegralLimit));
            previous = request;
        }
    }
}
