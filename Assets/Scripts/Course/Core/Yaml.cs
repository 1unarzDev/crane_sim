using System;
using System.Collections.Generic;
using System.Globalization;
using System.Text;
using System.Text.RegularExpressions;

namespace Sim.Course {
    /// <summary>The YAML subset crane's config files use (crane/miniyaml.py is the Python twin):
    /// block mappings and sequences by indentation, flow lists and maps (which may span lines),
    /// single- and double-quoted strings, plain scalars (null, bool, numbers as double, else
    /// string) and # comments. Mappings parse to <see cref="JObj"/>, sequences to List&lt;object&gt;.
    /// Anything else (anchors, tags, block scalars, several documents) is a FormatException.</summary>
    public static class Yaml {
        static readonly Regex IntRe = new Regex(@"^[-+]?(0|[1-9][0-9_]*)$");
        static readonly Regex FloatRe = new Regex(@"^[-+]?(\.[0-9]+|[0-9][0-9_]*(\.[0-9_]*)?)([eE][-+][0-9]+)?$");
        static readonly HashSet<string> True = new HashSet<string> { "true", "True", "TRUE", "yes", "Yes", "YES", "on", "On", "ON" };
        static readonly HashSet<string> False = new HashSet<string> { "false", "False", "FALSE", "no", "No", "NO", "off", "Off", "OFF" };
        static readonly HashSet<string> Null = new HashSet<string> { "", "~", "null", "Null", "NULL" };

        struct Line { public int Indent, N; public string Text; }

        public static object Parse(string text) {
            var lines = Logical(text);
            if (lines.Count == 0) return null;
            int i = 0;
            object value = Block(lines, ref i, lines[0].Indent);
            if (i != lines.Count) throw Error(lines[i].N, "unexpected indentation");
            return value;
        }

        static FormatException Error(int n, string what) => new FormatException($"YAML line {n}: {what}");

        static string StripComment(string line) {
            char quote = '\0';
            for (int i = 0; i < line.Length; i++) {
                char c = line[i];
                if (quote != '\0') { if (c == quote) quote = '\0'; }
                else if ((c == '\'' || c == '"') && (i == 0 || " [{,:".IndexOf(line[i - 1]) >= 0)) quote = c;
                else if (c == '#' && (i == 0 || line[i - 1] == ' ' || line[i - 1] == '\t')) return line.Substring(0, i).TrimEnd();
            }
            return line.TrimEnd();
        }

        static int Depth(string text) {
            int depth = 0;
            char quote = '\0';
            for (int i = 0; i < text.Length; i++) {
                char c = text[i];
                if (quote != '\0') { if (c == quote) quote = '\0'; }
                else if ((c == '\'' || c == '"') && (i == 0 || " [{,:".IndexOf(text[i - 1]) >= 0)) quote = c;
                else if (c == '[' || c == '{') depth++;
                else if (c == ']' || c == '}') depth--;
            }
            return depth;
        }

        static List<Line> Logical(string text) {
            var output = new List<Line>();
            Line? pending = null;
            string[] raws = text.Replace("\r\n", "\n").Split('\n');
            for (int k = 0; k < raws.Length; k++) {
                string raw = raws[k];
                int n = k + 1;
                if (raw.Trim() == "---" || raw.Trim() == "...") {
                    if (output.Count == 0 && pending == null) continue;
                    throw Error(n, "several YAML documents");
                }
                string line = StripComment(raw);
                if (line.Trim().Length == 0) continue;
                int indent = line.Length - line.TrimStart(' ').Length;
                if (line.Length > indent && line[indent] == '\t') throw Error(n, "a tab in the indentation");
                if (pending != null) {
                    var p = pending.Value;
                    p.Text += " " + line.Trim();
                    if (Depth(p.Text) <= 0) { output.Add(p); pending = null; }
                    else pending = p;
                    continue;
                }
                var entry = new Line { Indent = indent, Text = line.Trim(), N = n };
                if (Depth(entry.Text) > 0) pending = entry;
                else output.Add(entry);
            }
            if (pending != null) throw Error(pending.Value.N, "an unclosed [ or {");
            return output;
        }

        static bool IsItem(string text) => text == "-" || text.StartsWith("- ", StringComparison.Ordinal);

        /// <summary>"key: value" as (key, value or null); false when the text is no mapping entry.</summary>
        static bool SplitKey(string text, int n, out string key, out string value) {
            key = value = null;
            if (text.Length == 0 || text[0] == '[' || text[0] == '{') return false;
            if (text[0] == '\'' || text[0] == '"') {
                int end = QuotedEnd(text, 0, n);
                string rest = text.Substring(end);
                if (rest != ":" && !rest.StartsWith(": ", StringComparison.Ordinal)) return false;
                key = Quoted(text.Substring(0, end), n);
                value = rest.Substring(1).Trim();
                if (value.Length == 0) value = null;
                return true;
            }
            var m = Regex.Match(text, ":( |$)");
            if (!m.Success) return false;
            key = Convert.ToString(Plain(text.Substring(0, m.Index).Trim()), CultureInfo.InvariantCulture) ?? "";
            value = text.Substring(m.Index + m.Length).Trim();
            if (value.Length == 0) value = null;
            return true;
        }

        static object Block(List<Line> lines, ref int i, int indent) =>
            IsItem(lines[i].Text) ? Sequence(lines, ref i, indent) : Mapping(lines, ref i, indent);

        static object Nested(List<Line> lines, ref int i, int indent) {
            if (i < lines.Count && (lines[i].Indent > indent || (lines[i].Indent == indent && IsItem(lines[i].Text))))
                return Block(lines, ref i, lines[i].Indent);
            return null;
        }

        static JObj Mapping(List<Line> lines, ref int i, int indent) {
            var output = new JObj();
            while (i < lines.Count && lines[i].Indent == indent && !IsItem(lines[i].Text)) {
                var line = lines[i];
                if (!SplitKey(line.Text, line.N, out string key, out string value))
                    throw Error(line.N, $"expected KEY: VALUE, got '{line.Text}'");
                if (output.Has(key)) throw Error(line.N, $"duplicate key '{key}'");
                i++;
                output[key] = value == null ? Nested(lines, ref i, indent) : Value(value, line.N);
            }
            if (i < lines.Count && lines[i].Indent > indent) throw Error(lines[i].N, "unexpected indentation");
            return output;
        }

        static List<object> Sequence(List<Line> lines, ref int i, int indent) {
            var output = new List<object>();
            while (i < lines.Count && lines[i].Indent == indent && IsItem(lines[i].Text)) {
                var line = lines[i];
                string rest = line.Text.Substring(1).Trim();
                i++;
                if (rest.Length == 0) output.Add(Nested(lines, ref i, indent));
                else if (rest[0] != '[' && rest[0] != '{' && SplitKey(rest, line.N, out _, out _)) {
                    // "- key: value" opens a mapping whose further keys sit at the item's text column.
                    int col = indent + line.Text.Length - rest.Length;
                    var sub = new List<Line> { new Line { Indent = col, Text = rest, N = line.N } };
                    sub.AddRange(lines.GetRange(i, lines.Count - i));
                    int j = 0;
                    output.Add(Mapping(sub, ref j, col));
                    i += j - 1;
                }
                else output.Add(Value(rest, line.N));
            }
            return output;
        }

        static object Value(string text, int n) {
            if ("|>&*!".IndexOf(text[0]) >= 0) throw Error(n, $"'{text[0]}' (block scalars, anchors and tags) is outside the subset");
            if (text[0] == '[' || text[0] == '{') {
                int end = 0;
                object v = Flow(text, ref end, n);
                if (text.Substring(end).Trim().Length > 0) throw Error(n, $"text after a flow collection: '{text.Substring(end)}'");
                return v;
            }
            if (text[0] == '\'' || text[0] == '"') {
                int end = QuotedEnd(text, 0, n);
                if (text.Substring(end).Trim().Length > 0) throw Error(n, $"text after a quoted string: '{text.Substring(end)}'");
                return Quoted(text.Substring(0, end), n);
            }
            return Plain(text);
        }

        static int QuotedEnd(string text, int i, int n) {
            char q = text[i];
            for (int j = i + 1; j < text.Length; j++) {
                if (text[j] == q) {
                    if (q == '\'' && j + 1 < text.Length && text[j + 1] == '\'') { j++; continue; }
                    return j + 1;
                }
                if (q == '"' && text[j] == '\\') j++;
            }
            throw Error(n, $"an unclosed {q}");
        }

        static string Quoted(string token, int n) {
            string body = token.Substring(1, token.Length - 2);
            if (token[0] == '\'') return body.Replace("''", "'");
            var sb = new StringBuilder();
            for (int i = 0; i < body.Length; i++) {
                if (body[i] != '\\') { sb.Append(body[i]); continue; }
                if (++i >= body.Length) throw Error(n, $"a bad escape in {token}");
                switch (body[i]) {
                    case 'n': sb.Append('\n'); break;
                    case 't': sb.Append('\t'); break;
                    case '"': case '\\': case '/': sb.Append(body[i]); break;
                    default: throw Error(n, $"a double-quoted escape outside the subset: {token}");
                }
            }
            return sb.ToString();
        }

        static object Plain(string text) {
            if (Null.Contains(text)) return null;
            if (True.Contains(text)) return true;
            if (False.Contains(text)) return false;
            if (IntRe.IsMatch(text) || (FloatRe.IsMatch(text) && text.IndexOf('.') >= 0 && Regex.IsMatch(text, "[0-9]")))
                return double.Parse(text.Replace("_", ""), NumberStyles.Float, CultureInfo.InvariantCulture);
            return text;
        }

        static void Skip(string text, ref int i) { while (i < text.Length && text[i] == ' ') i++; }

        static object Flow(string text, ref int i, int n) {
            Skip(text, ref i);
            char c = i < text.Length ? text[i] : '\0';
            if (c == '[') {
                var output = new List<object>();
                i++; Skip(text, ref i);
                while (i < text.Length && text[i] != ']') {
                    output.Add(Flow(text, ref i, n));
                    Skip(text, ref i);
                    if (i < text.Length && text[i] == ',') { i++; Skip(text, ref i); }
                    else if (i >= text.Length || text[i] != ']') throw Error(n, $"expected , or ] in '{text}'");
                }
                i++;
                return output;
            }
            if (c == '{') {
                var output = new JObj();
                i++; Skip(text, ref i);
                while (i < text.Length && text[i] != '}') {
                    string key = Convert.ToString(FlowScalar(text, ref i, n, true), CultureInfo.InvariantCulture) ?? "";
                    Skip(text, ref i);
                    if (i >= text.Length || text[i] != ':') throw Error(n, $"expected : after '{key}' in '{text}'");
                    i++; Skip(text, ref i);
                    object value = i < text.Length && (text[i] == ',' || text[i] == '}') ? null : Flow(text, ref i, n);
                    if (output.Has(key)) throw Error(n, $"duplicate key '{key}'");
                    output[key] = value;
                    Skip(text, ref i);
                    if (i < text.Length && text[i] == ',') { i++; Skip(text, ref i); }
                    else if (i >= text.Length || text[i] != '}') throw Error(n, $"expected , or }} in '{text}'");
                }
                i++;
                return output;
            }
            return FlowScalar(text, ref i, n, false);
        }

        static object FlowScalar(string text, ref int i, int n, bool key) {
            if (i < text.Length && (text[i] == '"' || text[i] == '\'')) {
                int end = QuotedEnd(text, i, n);
                string s = Quoted(text.Substring(i, end - i), n);
                i = end;
                return s;
            }
            int j = i;
            while (j < text.Length && ",]}".IndexOf(text[j]) < 0) {
                bool colonEnds = text[j] == ':' && (j + 1 >= text.Length || " ,}".IndexOf(text[j + 1]) >= 0);
                if (key && colonEnds) break;
                if (!key && text[j] == ':' && j + 1 < text.Length && text[j + 1] == ' ') break;
                j++;
            }
            object v = Plain(text.Substring(i, j - i).Trim());
            i = j;
            return v;
        }
    }
}
