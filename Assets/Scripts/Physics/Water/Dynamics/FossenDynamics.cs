using System;
using UnityEngine;
using Sim.Utils.Performance;
using Unity.Robotics.ROSTCPConnector.ROSGeometry;
using Sim.Utils;

namespace Sim.Physics.Water.Dynamics {
    /// <summary>
    /// 6-DOF Fossen hydrodynamics on a Unity body: linear plus quadratic damping, added mass (−M_A·ν̇, Unity
    /// integrates M_RB) and the added-mass Coriolis wrench −C_A(ν)ν, all in body axes. The boat plant uses
    /// <see cref="MarineHydrodynamics"/> instead and disables this at runtime unless --crane-roboboat-legacy-physics
    /// is given.
    /// </summary>
    public class FossenDynamics : MonoBehaviour, ICraneEpisodeResettable {
        [Header("Features")]
        [SerializeField] private bool Damping = true;
        [SerializeField] private bool AddedMass = true;
        [SerializeField] private bool Coriolis = true;

        [Header("Added mass force derivative terms proportional to acceleration (kg)")]
        [SerializeField, Tooltip("Surge")] private float XdotU = 6.0f;
        [SerializeField, Tooltip("Sway")] private float YdotV = 8.0f;
        [SerializeField, Tooltip("Heave")] private float ZdotW = 2.0f;

        [Header("Added mass moment derivative terms proportional to acceleration (kgm^2)")]
        [SerializeField, Tooltip("Roll")] private float KdotP = 0.15f;
        [SerializeField, Tooltip("Pitch")] private float MdotQ = 0.25f;
        [SerializeField, Tooltip("Yaw")] private float NdotR = 0.35f;

        [Header("Linear damping movement coefficients (Ns/m)")]
        [SerializeField, Tooltip("Surge")] private float Xu = 30.0f;
        [SerializeField, Tooltip("Sway")] private float Yv = 40.0f;
        [SerializeField, Tooltip("Heave")] private float Zw = 150.0f;

        [Header("Linear damping rotational coefficients (Nms/rad)")]
        [SerializeField, Tooltip("Roll")] private float Kp = 8.0f;
        [SerializeField, Tooltip("Pitch")] private float Mq = 12.0f;
        [SerializeField, Tooltip("Yaw")] private float Nr = 20.0f;

        [Header("Quadratic damping linear coefficients (Ns^2/m^2)")]
        [SerializeField, Tooltip("Surge")] private float Xuu = 25.0f;
        [SerializeField, Tooltip("Sway")] private float Yvv = 35.0f;
        [SerializeField, Tooltip("Heave")] private float Zww = 40.0f;

        [Header("Quadratic damping rotational coefficients (Nms^2/rad^2)")]
        [SerializeField, Tooltip("Roll")] private float Kpp = 3.0f;
        [SerializeField, Tooltip("Pitch")] private float Mqq = 6.0f;
        [SerializeField, Tooltip("Yaw")] private float Nrr = 30.0f;

        private const int nStates = 6;
        private float[,] D = new float[nStates, nStates];
        private float[] state = new float[nStates];
        private float[] statePrev = new float[nStates];
        private bool havePrev;   // false until a tick has recorded statePrev: no finite-difference impulse on the first tick

        private IPhysicsBody body;

        public int ResetPriority => 0;

        void OnValidate() {
            if (GetComponent<Rigidbody>() == null && GetComponent<ArticulationBody>() == null)
                Debug.LogWarning($"{name} should have either a Rigidbody or an ArticulationBody attached.");
        }

        void Awake() {
            var rb = GetComponent<Rigidbody>();
            var ab = GetComponent<ArticulationBody>();

            if (rb != null) body = new RigidbodyAdapter(rb);
            else if (ab != null) body = new ArticulationBodyAdapter(ab);
            else throw new MissingComponentException($"{name} requires a Rigidbody or ArticulationBody!");
        }

        private void Start() => havePrev = false;

        public void CaptureEpisodeInitialState() { }

        // A reset moves the body and zeroes its velocities; the next tick must not read that jump as an acceleration.
        public void ResetEpisode(in CraneEpisodeResetContext context, CraneEpisodeResetPhase phase) => havePrev = false;

        private void FixedUpdate() {
            using var marker = CraneProfiler.VehicleDynamics.Auto();
            using var componentMarker = CraneProfiler.VehicleDynamicsFossen.Auto();
            ReadState(state);
            if (!havePrev) {
                Array.Copy(state, statePrev, nStates);
                havePrev = true;
            }
            float dt = Time.fixedDeltaTime;   // the physics step (what Time.deltaTime is inside FixedUpdate)

            (Vector3 Fd, Vector3 Td) = CalculateDampingForceTorque(state);
            (Vector3 Fc, Vector3 Tc) = CalculateCoriolisForceTorque(state);
            (Vector3 Fma, Vector3 Tma) = CalculateAddedMassForceTorque(state, statePrev, dt);

            float DampingFactor = Damping ? 1.0f : 0.0f;
            float CoriolisFactor = Coriolis ? 1.0f : 0.0f;
            float AddedMassFactor = AddedMass ? 1.0f : 0.0f;

            // Unity already integrates M_RB, so the added-mass reaction is -M_A * nuDot (total (M_RB + M_A) nuDot = tau).
            Vector3 F = DampingFactor * Fd + CoriolisFactor * Fc - AddedMassFactor * Fma;
            Vector3 T = DampingFactor * Td + CoriolisFactor * Tc - AddedMassFactor * Tma;

            // Body FLU to Unity's left-handed, y-up body axes. Both are body-frame quantities.
            F = new Vector3(-F.y, F.z, F.x);
            T = new Vector3(T.y, -T.z, -T.x);

            body.AddRelativeForce(F);
            body.AddRelativeTorque(T);
            Array.Copy(state, statePrev, nStates);
        }

        // nu = (u, v, w, p, q, r) in body FLU. Both velocities are taken in the body frame.
        private void ReadState(float[] eta) {
            Vector3<FLU> v = transform.InverseTransformDirection(body.linearVelocity).To<FLU>();
            Vector3<FLU> w = -transform.InverseTransformDirection(body.angularVelocity).To<FLU>();
            eta[0] = v.x; eta[1] = v.y; eta[2] = v.z;
            eta[3] = w.x; eta[4] = w.y; eta[5] = w.z;
        }

        private (Vector3, Vector3) CalculateDampingForceTorque(float[] eta) {
            D[0, 0] = Xu + Xuu * Mathf.Abs(eta[0]);
            D[1, 1] = Yv + Yvv * Mathf.Abs(eta[1]);
            D[2, 2] = Zw + Zww * Mathf.Abs(eta[2]);
            D[3, 3] = Kp + Kpp * Mathf.Abs(eta[3]);
            D[4, 4] = Mq + Mqq * Mathf.Abs(eta[4]);
            D[5, 5] = Nr + Nrr * Mathf.Abs(eta[5]);
            var Fd = new Vector3(D[0, 0] * eta[0], D[1, 1] * eta[1], D[2, 2] * eta[2]);
            var Td = new Vector3(D[3, 3] * eta[3], D[4, 4] * eta[4], D[5, 5] * eta[5]);
            return (-Fd, -Td);
        }

        // -C_A(nu) nu for a diagonal M_A (Fossen 2011, eq. 6.43): force -(w x A1 v), moment -(v x A1 v + w x A2 w).
        // It does no work: nu . (C_A(nu) nu) = 0.
        private (Vector3, Vector3) CalculateCoriolisForceTorque(float[] eta) {
            var v = new Vector3(eta[0], eta[1], eta[2]);
            var w = new Vector3(eta[3], eta[4], eta[5]);
            var a1v = new Vector3(XdotU * v.x, YdotV * v.y, ZdotW * v.z);
            var a2w = new Vector3(KdotP * w.x, MdotQ * w.y, NdotR * w.z);
            return (-Vector3.Cross(w, a1v), -(Vector3.Cross(v, a1v) + Vector3.Cross(w, a2w)));
        }

        // M_A nuDot with nuDot from the last two ticks.
        private (Vector3, Vector3) CalculateAddedMassForceTorque(float[] eta, float[] etaPrev, float dt) {
            float k = dt > 0f ? 1f / dt : 0f;
            var F = new Vector3(XdotU * (eta[0] - etaPrev[0]), YdotV * (eta[1] - etaPrev[1]), ZdotW * (eta[2] - etaPrev[2])) * k;
            var T = new Vector3(KdotP * (eta[3] - etaPrev[3]), MdotQ * (eta[4] - etaPrev[4]), NdotR * (eta[5] - etaPrev[5])) * k;
            return (F, T);
        }
    }
}
