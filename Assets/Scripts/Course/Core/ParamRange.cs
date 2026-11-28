using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Reflection;

namespace Sim.Course {
    public enum ParamMode { Uniform, Fixed, Choice }

    /// <summary>How the generator picks each parameter: iid draws, or a box corner.</summary>
    public enum SampleMode { Iid, CornerLo, CornerHi, CornerMixed }

    /// <summary>One sampleable parameter: a uniform range, a fixed value, or a choice of
    /// options. Integer ranges draw whole numbers. Values are double, long or string.</summary>
    [Serializable]
    public sealed class ParamRange {
        public ParamMode mode;
        public double min;
        public double max;
        public bool integer;
        /// <summary>A free orientation: drawn iid even in corner modes (its range ends are not stress corners).</summary>
        public bool angle;
        public string[] options = Array.Empty<string>();
        public string unit = "";
        /// <summary>Where the range comes from: H the handbook (cite gives the page), D our design choice.</summary>
        public string tag = "D";
        public string cite = "";

        public static ParamRange Uniform(double lo, double hi, string unit = "m") =>
            new ParamRange { mode = ParamMode.Uniform, min = lo, max = hi, unit = unit };
        public static ParamRange Angle(double loDeg, double hiDeg) =>
            new ParamRange { mode = ParamMode.Uniform, min = loDeg, max = hiDeg, angle = true, unit = "deg" };
        public static ParamRange Int(int lo, int hi) =>
            new ParamRange { mode = ParamMode.Uniform, min = lo, max = hi, integer = true, unit = "count" };
        public static ParamRange Fixed(double value, string unit = "m") =>
            new ParamRange { mode = ParamMode.Fixed, min = value, max = value, unit = unit };
        public static ParamRange Choice(params string[] options) =>
            new ParamRange { mode = ParamMode.Choice, options = options, unit = "choice" };

        /// <summary>Always the first option unless pinned to another (e.g. a handbook default
        /// with an opt-in alternative).</summary>
        public static ParamRange Default(params string[] options) =>
            new ParamRange { mode = ParamMode.Fixed, options = options, unit = "choice" };

        static readonly string[] Forms = { "uniform", "angle", "int", "fixed", "choice", "default" };

        /// <summary>A range from a course config entry: one of {uniform: [lo, hi]}, {angle: [lo, hi]},
        /// {int: [lo, hi]}, {fixed: v}, {choice: [a, ...]}, {default: [a, ...]}, with optional
        /// unit, tag and cite.</summary>
        public static ParamRange FromConfig(object value) {
            if (!(value is JObj o)) throw new FormatException("a range is a mapping, e.g. {uniform: [1, 2]}");
            var forms = o.Select(kv => kv.Key).Where(k => Array.IndexOf(Forms, k) >= 0).ToList();
            if (forms.Count != 1) throw new FormatException($"a range has exactly one of {string.Join(", ", Forms)}");
            foreach (var kv in o)
                if (Array.IndexOf(Forms, kv.Key) < 0 && kv.Key != "unit" && kv.Key != "tag" && kv.Key != "cite")
                    throw new FormatException($"unknown range key '{kv.Key}'");
            string form = forms[0];
            ParamRange r;
            switch (form) {
                case "uniform": r = Uniform(Pair(o, form).Item1, Pair(o, form).Item2); break;
                case "angle": r = Angle(Pair(o, form).Item1, Pair(o, form).Item2); break;
                case "int": r = Int((int)Pair(o, form).Item1, (int)Pair(o, form).Item2); break;
                case "fixed": r = Fixed(o[form] is double d ? d : throw new FormatException("fixed: a number")); break;
                default:
                    var options = (o[form] as List<object> ?? throw new FormatException($"{form}: a list of options"))
                        .Select(x => Convert.ToString(x, CultureInfo.InvariantCulture)).ToArray();
                    if (options.Length == 0) throw new FormatException($"{form}: at least one option");
                    r = form == "choice" ? Choice(options) : Default(options);
                    break;
            }
            if (o.Has("unit")) r.unit = o.Str("unit") ?? throw new FormatException("unit: a string");
            if (o.Has("tag")) r.tag = o.Str("tag") ?? throw new FormatException("tag: a string");
            if (o.Has("cite")) r.cite = o.Str("cite") ?? throw new FormatException("cite: a string");
            return r;
        }

        static (double, double) Pair(JObj o, string form) {
            if (o[form] is List<object> l && l.Count == 2 && l[0] is double lo && l[1] is double hi && lo <= hi) return (lo, hi);
            throw new FormatException($"{form}: [lo, hi] with lo <= hi");
        }

        bool IsChoice => options != null && options.Length > 0;

        public object Sample(CourseRng rng, SampleMode sampling) {
            if (mode == ParamMode.Fixed) return IsChoice ? options[0] : Box(min);
            if (angle) return rng.Range(min, max);
            switch (sampling) {
                case SampleMode.CornerLo: return Corner(false);
                case SampleMode.CornerHi: return Corner(true);
                case SampleMode.CornerMixed: return Corner(rng.Chance(0.5));
            }
            if (mode == ParamMode.Choice) return rng.Pick(options);
            return integer ? (object)(long)rng.Int((int)min, (int)max) : rng.Range(min, max);
        }

        public object Corner(bool hi) {
            if (mode == ParamMode.Fixed) return IsChoice ? options[0] : Box(min);
            if (mode == ParamMode.Choice) return hi ? options[options.Length - 1] : options[0];
            return Box(hi ? max : min);
        }

        /// <summary>A pinned value from <c>--crane-course-set key=value</c>.</summary>
        public object Parse(string text) {
            if (IsChoice) {
                if (Array.IndexOf(options, text) < 0)
                    throw new ArgumentException($"'{text}' is not one of {string.Join("|", options)}");
                return text;
            }
            double v = double.Parse(text, NumberStyles.Float, CultureInfo.InvariantCulture);
            return Box(v);
        }

        object Box(double v) => integer ? (object)(long)Math.Round(v) : v;

        public JObj Describe() {
            var o = new JObj().Set("mode", mode.ToString().ToLowerInvariant());
            if (IsChoice) o.Set("options", options.Cast<object>().ToList());
            else o.Set("min", min).Set("max", max).Set("integer", integer);
            if (angle) o.Set("angle", true);
            return o.Set("unit", unit);
        }
    }

    public readonly struct ParamEntry {
        public readonly string Path;
        public readonly ParamRange Range;
        public ParamEntry(string path, ParamRange range) { Path = path; Range = range; }
    }

    /// <summary>The resolved parameters of one task, by path.</summary>
    public sealed class ParamValues {
        readonly SortedDictionary<string, object> values = new SortedDictionary<string, object>(StringComparer.Ordinal);
        public void Set(string path, object value) => values[path] = value;
        public double Num(string path) => values[path] is long n ? n : (double)values[path];
        public int Int(string path) => (int)(long)values[path];
        public string Str(string path) => (string)values[path];
        public IEnumerable<KeyValuePair<string, object>> All => values;
    }

    public static class ParamReflection {
        static IEnumerable<FieldInfo> Fields(Type type) =>
            type.GetFields(BindingFlags.Public | BindingFlags.Instance).Where(f => f.FieldType == typeof(ParamRange));

        /// <summary>Every ParamRange field of a params object, sorted by ordinal path.</summary>
        public static IReadOnlyList<ParamEntry> Entries(object parameters) =>
            Fields(parameters.GetType())
                .Select(f => new ParamEntry(f.Name, (ParamRange)f.GetValue(parameters)))
                .OrderBy(e => e.Path, StringComparer.Ordinal)
                .ToList();

        /// <summary>Sets every ParamRange field from the config's ranges: each field needs one, and
        /// the config may name no other.</summary>
        public static void Configure(object parameters, JObj ranges) {
            var fields = Fields(parameters.GetType()).ToDictionary(f => f.Name, StringComparer.Ordinal);
            foreach (var kv in ranges)
                if (!fields.ContainsKey(kv.Key))
                    throw new FormatException($"params.{kv.Key}: no such parameter (known: {string.Join(", ", fields.Keys.OrderBy(k => k, StringComparer.Ordinal))})");
            foreach (var f in fields.Values) {
                if (!ranges.Has(f.Name)) throw new FormatException($"params.{f.Name}: missing (every parameter needs a range)");
                try { f.SetValue(parameters, ParamRange.FromConfig(ranges[f.Name])); }
                catch (FormatException e) { throw new FormatException($"params.{f.Name}: {e.Message}"); }
            }
        }
    }
}
