using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Autodesk.Revit.DB;

namespace CircuitManagerPro
{
    /// <summary>One element that does not have the parameter, or has it empty.</summary>
    internal class PmRow
    {
        public long Id;
        public string Status;                 // "Missing" | "Empty"
        public string Category, Family, Type, Level, Mark, Circuit;
    }

    internal class PmResult
    {
        public string ParamName, Scope;
        public int Checked, Filled;
        public List<PmRow> Missing = new List<PmRow>();
        public List<PmRow> Empty = new List<PmRow>();
        public HashSet<string> MatchedNames = new HashSet<string>();
    }

    /// <summary>
    /// Finds the elements of the chosen categories that do not have a given
    /// parameter (on the element or on its type), or have it empty. Names are
    /// matched ignoring case, spaces, underscores and hyphens.
    /// </summary>
    internal static class ParamCheck
    {
        public const string DefaultName = "JSEL Load Classification";

        public static string Norm(string s)
            => new string((s ?? "").Where(char.IsLetterOrDigit).ToArray()).ToLowerInvariant();

        private static Parameter Find(Element owner, string name, string norm)
        {
            if (owner == null) return null;
            Parameter p = owner.LookupParameter(name);
            if (p != null) return p;
            foreach (Parameter q in owner.Parameters)
                if (q.Definition != null && Norm(q.Definition.Name) == norm) return q;
            return null;
        }

        public static bool IsEmpty(Parameter p)
        {
            if (!p.HasValue) return true;
            switch (p.StorageType)
            {
                case StorageType.String: return string.IsNullOrWhiteSpace(p.AsString());
                case StorageType.ElementId: return p.AsElementId() == ElementId.InvalidElementId;
                default: return false;
            }
        }

        private static string LevelName(Document doc, Element el)
        {
            ElementId id = el.LevelId;
            if (id == null || id == ElementId.InvalidElementId)
                id = el.get_Parameter(BuiltInParameter.INSTANCE_SCHEDULE_ONLY_LEVEL_PARAM)?.AsElementId();
            if (id == null || id == ElementId.InvalidElementId) return "";
            return doc.GetElement(id)?.Name ?? "";
        }

        public static PmResult Run(Document doc, View view, IList<BuiltInCategory> cats, string name)
        {
            var res = new PmResult { ParamName = name, Scope = view == null ? "whole project" : $"view '{view.Name}'" };
            string norm = Norm(name);
            FilteredElementCollector col = view == null
                ? new FilteredElementCollector(doc)
                : new FilteredElementCollector(doc, view.Id);
            var elements = col.WherePasses(new ElementMulticategoryFilter(cats))
                .WhereElementIsNotElementType().OfType<FamilyInstance>().ToList();

            // the parameters a family type has are the same for all its instances
            var nameByType = new Dictionary<long, string>();     // type id -> matched name, null = missing
            foreach (FamilyInstance fi in elements)
            {
                res.Checked++;
                FamilySymbol sym = fi.Symbol;
                long tk = sym != null ? Rvt.Val(sym.Id) : -1;
                Parameter p;
                if (nameByType.TryGetValue(tk, out string known))
                    p = known == null ? null : (fi.LookupParameter(known) ?? sym?.LookupParameter(known));
                else
                {
                    p = Find(fi, name, norm) ?? Find(sym, name, norm);
                    nameByType[tk] = p?.Definition.Name;
                }

                if (p != null) res.MatchedNames.Add(p.Definition.Name);
                if (p != null && !IsEmpty(p))
                {
                    res.Filled++;
                    continue;
                }
                var ps = Rvt.PowerSystems(fi);
                var row = new PmRow
                {
                    Id = Rvt.Val(fi.Id),
                    Status = p == null ? "Missing" : "Empty",
                    Category = fi.Category?.Name ?? "?",
                    Family = (sym?.FamilyName ?? "?") + (fi.SuperComponent != null ? " (nested)" : ""),
                    Type = sym?.Name ?? "?",
                    Level = LevelName(doc, fi),
                    Mark = fi.get_Parameter(BuiltInParameter.ALL_MODEL_MARK)?.AsString() ?? "",
                    Circuit = string.Join(", ", ps.Select(s => (string.IsNullOrEmpty(s.PanelName) ? "<no panel>" : s.PanelName)
                                                              + "/" + (s.CircuitNumber ?? "-"))),
                };
                (p == null ? res.Missing : res.Empty).Add(row);
            }

            Comparison<PmRow> order = (a, b) =>
            {
                int c = string.Compare(a.Category, b.Category, StringComparison.OrdinalIgnoreCase);
                if (c == 0) c = string.Compare(a.Family, b.Family, StringComparison.OrdinalIgnoreCase);
                if (c == 0) c = string.Compare(a.Type, b.Type, StringComparison.OrdinalIgnoreCase);
                if (c == 0) c = string.Compare(a.Level, b.Level, StringComparison.OrdinalIgnoreCase);
                return c != 0 ? c : a.Id.CompareTo(b.Id);
            };
            res.Missing.Sort(order);
            res.Empty.Sort(order);
            return res;
        }

        public static string ToCsv(PmResult res, bool withEmpty)
        {
            string Q(string s) => "\"" + (s ?? "").Replace("\"", "\"\"") + "\"";
            var lines = new List<string> { "Status,Category,Family,Type,Element Id,Level,Mark,Panel / Circuit" };
            foreach (PmRow r in res.Missing.Concat(withEmpty ? res.Empty : Enumerable.Empty<PmRow>()))
                lines.Add(string.Join(",", Q(r.Status == "Missing" ? $"No '{res.ParamName}'" : $"'{res.ParamName}' empty"),
                    Q(r.Category), Q(r.Family), Q(r.Type), r.Id.ToString(), Q(r.Level), Q(r.Mark), Q(r.Circuit)));
            return string.Join("\r\n", lines) + "\r\n";
        }
    }

    /// <summary>Remembers small user choices between sessions (%APPDATA%\CircuitManagerPro\settings.txt).</summary>
    internal static class Settings
    {
        private static readonly string FilePath = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "CircuitManagerPro", "settings.txt");

        public static string Get(string key, string fallback)
        {
            try
            {
                if (!File.Exists(FilePath)) return fallback;
                foreach (string line in File.ReadAllLines(FilePath))
                    if (line.StartsWith(key + "=", StringComparison.Ordinal)) return line.Substring(key.Length + 1);
            }
            catch (Exception) { }
            return fallback;
        }

        public static void Set(string key, string value)
        {
            try
            {
                Directory.CreateDirectory(Path.GetDirectoryName(FilePath));
                var lines = File.Exists(FilePath)
                    ? File.ReadAllLines(FilePath).Where(l => !l.StartsWith(key + "=", StringComparison.Ordinal)).ToList()
                    : new List<string>();
                lines.Add(key + "=" + value);
                File.WriteAllLines(FilePath, lines);
            }
            catch (Exception) { }
        }
    }
}
