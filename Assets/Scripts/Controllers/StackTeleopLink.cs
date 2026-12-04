using RosMessageTypes.Geometry;
using RosMessageTypes.Std;
using Sim.Utils.ROS;
using Unity.Robotics.ROSTCPConnector;
using Unity.Robotics.ROSTCPConnector.MessageGeneration;
using UnityEngine;

namespace Sim.Controllers {
    /// <summary>The ROS side of StackTeleop: a Twist publisher on the stack's teleop topic and a subscriber on its
    /// state topic, registered once the message registry is ready. A no-op when ROS transport is suppressed.</summary>
    internal static class StackTeleopLink {
        private static string registered;

        internal static void Start(OmniXController controller, StackTeleop teleop) {
            if (ROSPublisher.TransportSuppressed) return;
            if (!string.IsNullOrEmpty(teleop.StateTopic)) {
                var subscriber = controller.gameObject.AddComponent<ROSSubscriber>();
                subscriber.Initialize<StringMsg>(teleop.StateTopic, message => controller.OnStackState(message.data));
            }
            Debug.Log($"CRANE_MANUAL_DRIVE stack teleop: {teleop.Topic} ({teleop.Kind}), state " +
                $"{(string.IsNullOrEmpty(teleop.StateTopic) ? "none" : teleop.StateTopic)}");
        }

        /// <summary>flu: forward, left, counter-clockwise (SI or normalized, as the stack declared).</summary>
        internal static void Publish(string topic, Vector3 flu) {
            if (ROSPublisher.TransportSuppressed || MessageRegistry.GetRosMessageName<TwistMsg>() == null) return;
            ROSConnection ros = ROSConnection.GetOrCreateInstance();
            if (registered != topic) {
                ros.RegisterPublisher<TwistMsg>(topic, 10);
                registered = topic;
            }
            ros.Publish(topic, new TwistMsg(new Vector3Msg(flu.x, flu.y, 0.0), new Vector3Msg(0.0, 0.0, flu.z)));
        }
    }
}
