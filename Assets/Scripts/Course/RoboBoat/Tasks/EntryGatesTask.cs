using System;
using System.Collections.Generic;

namespace Sim.Course.RoboBoat {
    /// <summary>Its parameters, by name; the ranges come from the course config (config/courses/).</summary>
    public sealed class EntryGatesParams : ITaskParams {
        public ParamRange gate_cc;
        public ParamRange gate2_cc;
        public ParamRange gate2_yaw_deg;
        public ParamRange row_separation;
        public ParamRange standoff;
    }

    /// <summary>Task 1, evacuation route and return (H pp.45–47): two gates of tall Taylor
    /// markers ahead of the start, red to port. The exit is the same gates in reverse.</summary>
    public sealed class EntryGatesTask : CourseTaskDefinition<EntryGatesParams> {
        public override string TaskType => "entry_gates";
        public override string Cite => "H pp.45-47";

        public override Pose2 Place(PlacementContext c) => new Pose2(0, 0, 0);

        public override TaskLayout Generate(TaskContext c) {
            var l = new TaskLayout();
            var p = c.Params;
            string id = TaskId;
            double x1 = p.Num(nameof(EntryGatesParams.standoff)), x2 = x1 + p.Num(nameof(EntryGatesParams.row_separation));
            double yaw2 = c.Anchor.YawOf(Layouts.Deg(p.Num(nameof(EntryGatesParams.gate2_yaw_deg))));
            var g1 = Layouts.Gate(l, id, "gate1", 1, c.Anchor.At(x1, 0), c.Anchor.Yaw, p.Num(nameof(EntryGatesParams.gate_cc)), Kinds.TaylorRed, Kinds.TaylorGreen);
            var g2 = Layouts.Gate(l, id, "gate2", 2, c.Anchor.At(x2, 0), yaw2, p.Num(nameof(EntryGatesParams.gate2_cc)), Kinds.TaylorRed, Kinds.TaylorGreen);
            l.Anchor("start", c.Anchor.Position);
            l.Anchor("approach", c.Anchor.Position);
            l.Anchor("exit", c.Anchor.At(x2, 0) + P2.Dir(yaw2) * 3);
            l.Semantics.Set("gates", new List<object> { g1.Id, g2.Id }).Set("exit", "reverse");
            return l;
        }
    }
}
