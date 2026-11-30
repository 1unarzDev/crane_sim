using UnityEngine;

namespace Sim.Course {
    /// <summary>A floating course object the boat can push: a dynamic, gravity-free body (its SimpleFloat keeps the
    /// height and tilt) with water drag and a soft mooring spring back to where it was laid, so a hull plows it aside
    /// and it drifts back over several seconds, as an anchored buoy does. The course truth keeps the laid position.</summary>
    [RequireComponent(typeof(Rigidbody))]
    public sealed class CourseMooring : MonoBehaviour {
        public Vector3 Anchor;
        public float Period = 7f;          // s: the mooring's natural period
        Rigidbody body;

        public static void Moor(GameObject go, float mass) {
            if (!go.TryGetComponent(out Rigidbody body)) body = go.AddComponent<Rigidbody>();   // not ??: the editor's fake null
            body.isKinematic = false;
            body.useGravity = false;
            body.mass = mass;
            body.linearDamping = 1.2f;      // water drag
            body.angularDamping = 3f;
            body.constraints = RigidbodyConstraints.FreezeRotationX | RigidbodyConstraints.FreezeRotationZ;   // tilt: the float
            body.interpolation = RigidbodyInterpolation.Interpolate;
            body.collisionDetectionMode = CollisionDetectionMode.ContinuousDynamic;
            if (!go.TryGetComponent(out CourseMooring m)) m = go.AddComponent<CourseMooring>();
            m.Anchor = go.transform.position;
            Collide(go);
        }

        /// <summary>One primitive collider from the model's own bounds: a dynamic body ignores non-convex mesh
        /// colliders, and convex ones cannot be cooked at runtime from meshes Unity keeps unreadable (so the boat went
        /// through the delivery boats and the Polyform balls). A ball gets a sphere, a tall pole a capsule, the rest a
        /// box; all on the obstacle layer, so LiDAR and hulls meet them.</summary>
        static void Collide(GameObject go) {
            foreach (var c in go.GetComponentsInChildren<Collider>(true)) Object.DestroyImmediate(c);
            Quaternion rot = go.transform.rotation;
            go.transform.rotation = Quaternion.identity;
            Bounds b = CourseVisuals.WorldBounds(go);
            go.transform.rotation = rot;
            Vector3 centre = go.transform.InverseTransformPoint(b.center);
            Vector3 s = go.transform.lossyScale;
            Vector3 size = new Vector3(b.size.x / Mathf.Max(s.x, 1e-6f), b.size.y / Mathf.Max(s.y, 1e-6f), b.size.z / Mathf.Max(s.z, 1e-6f));
            float horizontal = Mathf.Max(size.x, size.z);
            if (Mathf.Abs(size.x - size.y) < 0.15f * horizontal && Mathf.Abs(size.z - size.y) < 0.15f * horizontal) {
                var sphere = go.AddComponent<SphereCollider>();
                sphere.center = centre; sphere.radius = horizontal / 2f;
            }
            else if (size.y > 1.8f * horizontal) {
                var capsule = go.AddComponent<CapsuleCollider>();
                capsule.center = centre; capsule.direction = 1; capsule.height = size.y; capsule.radius = horizontal / 2f;
            }
            else {
                var box = go.AddComponent<BoxCollider>();
                box.center = centre; box.size = size;
            }
            go.layer = Sim.Physics.Contacts.CraneCollisionLayers.DynamicObstacle;
        }

        void Awake() => body = GetComponent<Rigidbody>();

        void FixedUpdate() {
            Vector3 off = Anchor - body.position;
            off.y = 0f;
            float k = body.mass * Mathf.Pow(2f * Mathf.PI / Period, 2f);
            body.AddForce(off * k, ForceMode.Force);
        }
    }
}
