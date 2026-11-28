namespace Sim.Course {
    /// <summary>The speed challenge's red/green LED sign, read by the boat's camera: its screen lights in the state's
    /// colour. Its program may toggle (opt-in); the speed task's direction source may be this sign.</summary>
    public sealed class LightSign : StatefulCourseObject {
        public override string Kind => "light_sign";
        protected override void Render(string value) {
            foreach (var part in StateParts()) Tint(part, IndicatorLight.ColorOf(value), true);
        }
    }
}
