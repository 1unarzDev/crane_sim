using Sim.Physics.Core;
using UnityEngine;

namespace Sim.Physics.Water.Dynamics {
    /// <summary>
    /// Planar added-mass coupling: maps the Hydro wrench's (X, Y, N) to the force Unity must apply
    /// with <see cref="MarinePlanarModel.UnityForce"/> (implicit damping), so Unity's M_RB step
    /// realizes M = M_RB + M_A. Heave, roll and pitch pass through unchanged. Stateless.
    /// Unity applies gravity itself, outside the Hydro wrench, so its planar part (m g sin(trim) on a
    /// trimmed hull) joins τ_h for the added-mass step and is taken out of the force again; otherwise
    /// buoyancy's tilt component, which cancels it, would be scaled by m/(m + M_A) alone and leave a
    /// steady push along the hull at rest.
    /// </summary>
    public sealed class AddedMassCoupling : IInertiaCoupling {
        public readonly MarinePlanarModel Planar;
        public AddedMassCoupling(MarinePlanarModel planar) => Planar = planar;

        public Wrench Map(in PlantState s, in Wrench hydro, in Wrench jacobian) {
            var tauH = new Planar(hydro.Force.x, hydro.Force.y, hydro.Torque.z);
            var j = new Planar(jacobian.Force.x, jacobian.Force.y, jacobian.Torque.z);
            Vector3 weight = s.Frame.BodyLinear(UnityEngine.Physics.gravity) * (float)Planar.Mass;
            var gravity = new Planar(weight.x, weight.y, 0);
            Planar f = Planar.UnityForce(MarineHydrodynamics.Nu(s), tauH + gravity, j, s.Dt) - gravity;
            return new Wrench(new Vector3((float)f.X, (float)f.Y, hydro.Force.z),
                new Vector3(hydro.Torque.x, hydro.Torque.y, (float)f.N));
        }
    }
}
